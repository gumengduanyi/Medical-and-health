from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib import parse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app.core.config import settings
from app.db.models import DrugLeafletORM, DrugLeafletSectionORM
from app.db import session as database
from app.schemas.models import (
    LeafletCandidate,
    LeafletDiscoverRequest,
    LeafletDiscoverResponse,
    LeafletDraftRequest,
    LeafletImportRequest,
    LeafletImportResponse,
    LeafletSection,
    LeafletSourceConfirmRequest,
    LeafletSourcePreviewRequest,
    LeafletSourcePreviewResponse,
)
from app.services.ai import vector_service
from app.services.leaflets.leaflet_candidates import candidate_store
from app.services.leaflets.leaflet_source_previews import source_preview_store
from app.services.leaflets.leaflet_source_reader import extract_target_sections, read_allowlisted_source, summarize_target_sections
from app.services.leaflets.leaflet_search import baike_item_url, search_source_links


from app.services.leaflets.leaflet_parser import (TARGET_LEAFLET_SECTIONS, _normalise_text, _split_sections, _filter_target_sections)
from app.services.leaflets.leaflet_identity import compare_identity


from app.services.leaflets.leaflet_browser import (BaikeBrowser, BaikeReadResult, DownloadedLeaflet, LeafletChunk, _BAIKE_BROWSER)


def _baike_page_url(generic_name: str) -> str:
    return f"https://baike.baidu.com/item/{parse.quote(generic_name.strip(), safe='')}"


def _read_baike_page(generic_name: str) -> BaikeReadResult:
    page_url = _baike_page_url(generic_name)
    try:
        return _BAIKE_BROWSER.read(page_url)
    except PlaywrightTimeoutError as exc:
        raise ValueError("百度百科页面加载超时") from exc
    except Exception as exc:
        if "Executable doesn't exist" in str(exc):
            raise ValueError("未安装 Playwright Chromium，请执行 python -m playwright install chromium") from exc
        raise ValueError(f"百度百科浏览器读取失败：{exc}") from exc


def _leaflet_response(leaflet: DrugLeafletORM, sections: list[DrugLeafletSectionORM]) -> LeafletImportResponse:
    return LeafletImportResponse(
        id=leaflet.id,
        generic_name=leaflet.generic_name,
        brand_name=leaflet.brand_name,
        dosage_form=leaflet.dosage_form,
        specification=leaflet.specification,
        manufacturer=leaflet.manufacturer,
        approval_number=leaflet.approval_number,
        source_url=leaflet.source_url,
        source_type=leaflet.source_type,
        raw_file_path=leaflet.raw_file_path,
        content_type=leaflet.content_type,
        content_hash=leaflet.content_hash,
        status=leaflet.status,
        confirmed_by=leaflet.confirmed_by,
        confirmed_at=leaflet.confirmed_at.isoformat() if leaflet.confirmed_at else None,
        index_status=leaflet.index_status,
        reviewedBy=leaflet.reviewed_by,
        reviewedAt=leaflet.reviewed_at.isoformat() if leaflet.reviewed_at else None,
        reviewNote=leaflet.review_note,
        sections=[
            LeafletSection(id=item.id, section_name=item.section_name, section_order=item.section_order, content=item.content)
            for item in sections
        ],
    )


def _store_leaflet(
    payload: LeafletImportRequest,
    downloaded: DownloadedLeaflet,
    text: str,
    content_type: str,
    source_url: str,
    source_type: str,
    owner: str = "",
    section_overrides: dict[str, str] | None = None,
) -> LeafletImportResponse:
    section_map = dict(_filter_target_sections(_split_sections(text)))
    if section_overrides is not None:
        for section_name, content in section_overrides.items():
            if section_name not in TARGET_LEAFLET_SECTIONS:
                raise ValueError(f"不支持的说明书章节：{section_name}")
            if len(content) > 20000:
                raise ValueError("单个说明书章节不能超过 20000 个字符")
            if content.strip():
                section_map[section_name] = content.strip()
            else:
                section_map.pop(section_name, None)
    selected_sections = [(name, section_map[name]) for name in TARGET_LEAFLET_SECTIONS if name in section_map]
    if not selected_sections:
        raise ValueError("请至少填写作用功效、用法用量或禁忌中的一项")

    raw_hash = hashlib.sha256(downloaded.content).hexdigest()
    content_hash = raw_hash
    if section_overrides is not None:
        digest_input = json.dumps(
            {
                "raw_hash": raw_hash,
                "identity": {
                    key: getattr(payload, key).strip()
                    for key in ("generic_name", "brand_name", "dosage_form", "specification", "manufacturer", "approval_number")
                },
                "sections": selected_sections,
                "owner": owner,
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        content_hash = hashlib.sha256(digest_input).hexdigest()
    output_dir = Path(settings.leaflet_output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".pdf" if content_type == "application/pdf" else ".json" if content_type == "application/json" else ".html"
    raw_path = output_dir / f"{raw_hash}{suffix}"
    if not raw_path.exists():
        raw_path.write_bytes(downloaded.content)

    with database.SessionLocal() as session:
        existing = session.query(DrugLeafletORM).filter_by(content_hash=content_hash).first()
        if existing:
            sections = session.query(DrugLeafletSectionORM).filter_by(leaflet_id=existing.id).order_by(DrugLeafletSectionORM.section_order).all()
            return _leaflet_response(existing, sections)

        leaflet = DrugLeafletORM(
            id=f"leaflet_{uuid.uuid4().hex}",
            generic_name=payload.generic_name.strip(),
            brand_name=payload.brand_name.strip(),
            dosage_form=payload.dosage_form.strip(),
            specification=payload.specification.strip(),
            manufacturer=payload.manufacturer.strip(),
            approval_number=payload.approval_number.strip(),
            source_url=source_url or downloaded.final_url,
            source_type=source_type,
            raw_file_path=str(raw_path),
            content_type=content_type,
            content_hash=content_hash,
            published_at=payload.published_at.strip(),
            status="pending_review",
            confirmed_by=owner,
            confirmed_at=datetime.now(timezone.utc),
        )
        session.add(leaflet)
        sections: list[DrugLeafletSectionORM] = []
        for order, (section_name, section_content) in enumerate(selected_sections):
            section = DrugLeafletSectionORM(
                id=f"{leaflet.id}_{order}",
                leaflet_id=leaflet.id,
                section_name=section_name,
                section_order=order,
                content=section_content,
                content_hash=hashlib.sha256(section_content.encode("utf-8")).hexdigest(),
            )
            session.add(section)
            sections.append(section)
        session.commit()
        return _leaflet_response(leaflet, sections)


def import_baike_leaflet(payload: LeafletImportRequest, owner: str = "") -> LeafletImportResponse:
    generic_name = payload.generic_name.strip()
    if not generic_name:
        raise ValueError("百度百科导入需要药品通用名")
    if not owner or not payload.confirmed:
        raise ValueError("请确认采集内容后再导入")
    identity = {key: getattr(payload, key) for key in ("generic_name", "manufacturer", "approval_number", "specification")}
    read_result = candidate_store.resolve(payload.candidate_id, owner, identity, payload.content_hash)
    if read_result.status == "human_verification_required":
        raise ValueError("百度百科要求完成安全验证，智能体已停止读取，请人工打开页面完成验证后再导入")
    if read_result.status != "ok":
        raise ValueError("百度百科页面没有返回可读取内容")
    downloaded = DownloadedLeaflet(
        content=read_result.html,
        content_type="text/html",
        final_url=read_result.final_url,
    )
    return _store_leaflet(
        payload,
        downloaded,
        read_result.text,
        "text/html",
        read_result.final_url,
        "baike_browser_agent",
        owner=owner,
        section_overrides=payload.sections or None,
    )


def create_leaflet_draft(payload: LeafletDraftRequest, owner: str = "") -> LeafletImportResponse:
    generic_name = payload.generic_name.strip()
    if not generic_name:
        raise ValueError("说明书草稿需要药品通用名")
    if not owner:
        raise ValueError("保存说明书草稿需要已登录用户")
    sections = {
        name: content.strip()
        for name, content in payload.sections.items()
        if content.strip()
    }
    if not sections:
        raise ValueError("请至少填写一个说明书章节")
    content = json.dumps(sections, ensure_ascii=False, sort_keys=True).encode("utf-8")
    import_payload = LeafletImportRequest(
        generic_name=generic_name,
        brand_name=payload.brand_name,
        dosage_form=payload.dosage_form,
        specification=payload.specification,
        manufacturer=payload.manufacturer,
        approval_number=payload.approval_number,
        confirmed=True,
    )
    return _store_leaflet(
        import_payload,
        DownloadedLeaflet(content=content, content_type="application/json", final_url=""),
        text="",
        content_type="application/json",
        source_url="",
        source_type="user_submitted",
        owner=owner,
        section_overrides=sections,
    )


def _section_map(sections: list[tuple[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for section_name, content in sections:
        result[section_name] = f"{result[section_name]}\n{content}".strip() if section_name in result else content
    return result


def _match_baike_identity(payload: LeafletDiscoverRequest, read_result: BaikeReadResult) -> tuple[float, list[str], list[str]]:
    searchable_text = f"{read_result.title}\n{read_result.text}"
    fields = (
        ("通用名", payload.generic_name),
        ("厂家", payload.manufacturer),
        ("规格", payload.specification),
        ("批准文号", payload.approval_number),
    )
    provided = [(label, value.strip()) for label, value in fields if value and value.strip()]
    if not provided:
        return 0.2, [], []
    matched = [label for label, value in provided if value in searchable_text]
    mismatched = [label for label, value in provided if value not in searchable_text]
    return round(len(matched) / len(provided), 2), matched, mismatched


def _baike_candidate(payload: LeafletDiscoverRequest, owner: str = "", page_url: str = "") -> LeafletCandidate:
    generic_name = payload.generic_name.strip()
    if page_url and not baike_item_url(page_url):
        raise ValueError("只允许读取百度百科药品词条")
    read_result = _BAIKE_BROWSER.read(page_url) if page_url else _read_baike_page(generic_name)
    if read_result.status == "ok" and not baike_item_url(read_result.final_url):
        raise ValueError("候选词条跳转到非百度百科页面，已停止读取")
    if read_result.status == "human_verification_required":
        return LeafletCandidate(
            source_type="baike_browser_agent",
            source_url=read_result.final_url,
            title=generic_name,
            confidence=0.0,
            status="human_verification_required",
            httpStatus=read_result.http_status,
            attempts=read_result.attempts,
            elapsedMs=read_result.elapsed_ms,
            reason="百度百科要求完成安全验证，智能体已停止读取，不会绕过验证。",
        )
    if read_result.status != "ok":
        return LeafletCandidate(
            source_type="baike_browser_agent",
            source_url=read_result.final_url,
            title=generic_name,
            confidence=0.0,
            status=read_result.status,
            httpStatus=read_result.http_status,
            attempts=read_result.attempts,
            elapsedMs=read_result.elapsed_ms,
            reason=read_result.reason or "百度百科页面没有返回可读取内容。",
        )
    selected_sections = _filter_target_sections(_split_sections(read_result.text))
    section_map = _section_map(selected_sections)
    sections_found = list(section_map)
    missing_sections = [name for name in ("作用功效", "用法用量", "禁忌") if name not in section_map]
    identity = compare_identity({"通用名": payload.generic_name, "厂家": payload.manufacturer, "规格": payload.specification, "批准文号": payload.approval_number}, f"{read_result.title}\n{read_result.text}")
    matched_fields = identity["matched"]
    mismatched_fields = identity["conflicting"]
    provided_count = sum(len(items) for items in identity.values())
    identity_score = len(matched_fields) / max(1, provided_count)
    section_score = len(sections_found) / len(TARGET_LEAFLET_SECTIONS)
    title = read_result.title.removesuffix("_百度百科").removesuffix(" - 百度百科").strip()
    identity_verified = ("通用名" in matched_fields and not identity["missing"]
                         and not identity["conflicting"]
                         and (not page_url or title.casefold() == generic_name.casefold()))
    candidate_id, digest = candidate_store.remember(owner, payload.model_dump(), read_result) if owner and identity_verified and sections_found else ("", "")
    return LeafletCandidate(
        source_type="baike_browser_agent",
        source_url=read_result.final_url,
        title=read_result.title or generic_name,
        status="candidate" if identity_verified and sections_found else "identity_unverified",
        confidence=min(0.49, round(identity_score * 0.7 + section_score * 0.3, 2)),
        candidate_id=candidate_id,
        content_hash=digest,
        missing_identity_fields=identity["missing"],
        conflicting_fields=identity["conflicting"],
        sections_found=sections_found,
        sections=section_map,
        missing_sections=missing_sections,
        httpStatus=read_result.http_status,
        attempts=read_result.attempts,
        elapsedMs=read_result.elapsed_ms,
        matched_fields=matched_fields,
        mismatched_fields=mismatched_fields,
        reason=(
            "词条身份和内容需人工核对；百度百科不是正式说明书，导入前必须审核。"
            if identity_verified and sections_found
            else "未能确认词条与药品一致，或缺少目标章节；不会提供可导入的候选，请更换准确药名或手动填写。"
        ),
    )


def discover_leaflet_candidates(payload: LeafletDiscoverRequest, owner: str = "") -> LeafletDiscoverResponse:
    generic_name = payload.generic_name.strip()
    if not generic_name:
        raise ValueError("自动发现说明书需要药品名称")

    source_links = [dict(url=url, title=title) for url, title in
                    search_source_links(generic_name, payload.specification, payload.manufacturer)]
    return LeafletDiscoverResponse(generic_name=generic_name, source_links=source_links)


def _source_preview_identity(payload) -> dict[str, str]:
    return {
        key: str(getattr(payload, key, "")).strip()
        for key in ("generic_name", "brand_name", "dosage_form", "specification", "manufacturer", "approval_number")
    }


def preview_official_leaflet_source(
    payload: LeafletSourcePreviewRequest,
    owner: str,
) -> LeafletSourcePreviewResponse:
    if not owner:
        raise ValueError("读取说明书来源需要已登录用户")
    identity = _source_preview_identity(payload)
    source = read_allowlisted_source(payload.source_url)
    expected = {
        "通用名": identity["generic_name"],
        "厂家": identity["manufacturer"],
        "规格": identity["specification"],
        "批准文号": identity["approval_number"],
    }
    comparison = compare_identity(expected, source["text"], source.get("identity_title", ""))
    name_matched = "通用名" in comparison["matched"]
    conflicting = comparison["conflicting"]
    missing_fields = list(comparison["missing"])
    for key, label in (("specification", "规格"), ("manufacturer", "厂家"), ("approval_number", "批准文号")):
        if not identity[key] and label not in missing_fields:
            missing_fields.append(label)
    if conflicting:
        identity_status = "conflict"
        summaries = {}
    elif not name_matched:
        identity_status = "unverified"
        summaries = {}
    else:
        identity_status = "verified" if not missing_fields else "partial"
        summaries = summarize_target_sections(extract_target_sections(source["text"]))

    preview = source_preview_store.remember(
        owner_id=owner,
        identity=identity,
        source_url=source["url"],
        source_title=source["title"],
        content_type=source["content_type"],
        content_hash=source["content_hash"],
        identity_status=identity_status,
        matched_fields=comparison["matched"],
        missing_fields=missing_fields,
        conflicting_fields=conflicting,
        sections=summaries,
    )
    if identity_status == "conflict":
        message = "来源页面中的药品身份信息与输入不一致；不能把该页面内容用于此药品。"
    elif identity_status == "unverified":
        message = "页面未能确认通用名与当前药品一致；请勿据此保存为该药品说明书。"
    elif not summaries:
        message = "已读取并核对药品名称，但未提取到可展示的目标章节摘要；请打开原文核对。"
    else:
        message = "已读取来源并生成简要转述；摘要不是原文，保存后仅进入待审核队列。"

    return LeafletSourcePreviewResponse(
        previewId=preview.preview_id,
        contentHash=preview.content_hash,
        genericName=identity["generic_name"],
        sourceUrl=preview.source_url,
        sourceTitle=preview.source_title,
        contentType=preview.content_type,
        identityStatus=preview.identity_status,
        matchedFields=preview.matched_fields,
        missingFields=preview.missing_fields,
        conflictingFields=preview.conflicting_fields,
        sections=preview.sections,
        message=message,
    )


def confirm_official_leaflet_source(
    payload: LeafletSourceConfirmRequest,
    owner: str,
) -> LeafletImportResponse:
    if not owner or not payload.confirmed:
        raise ValueError("请先核对说明书摘要并明确确认保存")
    identity = _source_preview_identity(payload)
    preview = source_preview_store.resolve(payload.preview_id, owner, identity, payload.content_hash)
    if preview.identity_status in {"conflict", "unverified"} or "通用名" not in preview.matched_fields:
        raise ValueError("药品身份尚未确认或存在冲突，不能保存此说明书草稿")
    if not payload.sections:
        raise ValueError("没有可保存的说明书摘要章节")
    if any(name not in TARGET_LEAFLET_SECTIONS for name in payload.sections):
        raise ValueError("说明书摘要包含不支持的章节")
    if any(len(str(content)) > 2000 for content in payload.sections.values()):
        raise ValueError("摘要章节不能超过 2000 个字符")

    summary_sections = {
        name: str(content).strip()
        for name, content in payload.sections.items()
        if str(content).strip()
    }
    if not summary_sections:
        raise ValueError("请保留至少一个经核对的摘要章节")
    import_payload = LeafletImportRequest(
        generic_name=identity["generic_name"],
        brand_name=identity["brand_name"],
        dosage_form=identity["dosage_form"],
        specification=identity["specification"],
        manufacturer=identity["manufacturer"],
        approval_number=identity["approval_number"],
        confirmed=True,
    )
    summary_json = json.dumps(summary_sections, ensure_ascii=False, sort_keys=True).encode("utf-8")
    result = _store_leaflet(
        import_payload,
        DownloadedLeaflet(content=summary_json, content_type="application/json", final_url=preview.source_url),
        text="",
        content_type="application/json",
        source_url=preview.source_url,
        source_type="official_source_ai_summary",
        owner=owner,
        section_overrides=summary_sections,
    )
    source_preview_store.remove(preview.preview_id)
    return result


def list_leaflets(status: str = "approved") -> list[LeafletImportResponse]:
    with database.SessionLocal() as session:
        leaflets = session.query(DrugLeafletORM).filter_by(status=status).order_by(DrugLeafletORM.fetched_at.desc()).all()
        result: list[LeafletImportResponse] = []
        for leaflet in leaflets:
            sections = session.query(DrugLeafletSectionORM).filter_by(leaflet_id=leaflet.id).order_by(DrugLeafletSectionORM.section_order).all()
            result.append(_leaflet_response(leaflet, sections))
        return result


def list_review_queue() -> list[LeafletImportResponse]:
    return list_leaflets("pending_review")


def approved_chunks() -> list[LeafletChunk]:
    chunks: list[LeafletChunk] = []
    with database.SessionLocal() as session:
        leaflets = session.query(DrugLeafletORM).filter_by(status="approved").all()
        for leaflet in leaflets:
            sections = (
                session.query(DrugLeafletSectionORM)
                .filter_by(leaflet_id=leaflet.id)
                .order_by(DrugLeafletSectionORM.section_order)
                .all()
            )
            for section in sections:
                chunks.append(
                    LeafletChunk(
                        id=section.id,
                        title=f"{leaflet.generic_name} - {section.section_name}",
                        source_type="drug_leaflet",
                        content=section.content,
                        metadata={
                            "drug_name": leaflet.generic_name,
                            "brand_name": leaflet.brand_name,
                            "manufacturer": leaflet.manufacturer,
                            "specification": leaflet.specification,
                            "approval_number": leaflet.approval_number,
                            "section": section.section_name,
                            "source_url": leaflet.source_url,
                            "version_date": leaflet.published_at,
                            "review_status": leaflet.status,
                            "document_source_type": leaflet.source_type,
                        },
                    )
                )
    return chunks


def approve_leaflet(leaflet_id: str, reviewer_id: str, review_note: str = "") -> LeafletImportResponse | None:
    with database.SessionLocal() as session:
        leaflet = session.get(DrugLeafletORM, leaflet_id)
        if leaflet is None:
            return None
        if leaflet.status != "pending_review":
            raise ValueError(f"当前状态 {leaflet.status} 不可审核")
        sections = session.query(DrugLeafletSectionORM).filter_by(leaflet_id=leaflet.id).order_by(DrugLeafletSectionORM.section_order).all()
        if not leaflet.confirmed_by or leaflet.confirmed_at is None:
            raise ValueError("该内容尚未完成用户确认，请重新发现并确认")
        leaflet.status = "approved"
        leaflet.index_status = "pending"
        leaflet.reviewed_by = reviewer_id
        leaflet.reviewed_at = datetime.now(timezone.utc)
        leaflet.review_note = review_note.strip()
        session.commit()

        chunks = [
            LeafletChunk(
                id=section.id,
                title=f"{leaflet.generic_name} - {section.section_name}",
                source_type="drug_leaflet",
                content=section.content,
                metadata={
                    "drug_name": leaflet.generic_name,
                    "brand_name": leaflet.brand_name,
                    "manufacturer": leaflet.manufacturer,
                    "specification": leaflet.specification,
                    "approval_number": leaflet.approval_number,
                    "section": section.section_name,
                    "source_url": leaflet.source_url,
                    "version_date": leaflet.published_at,
                    "review_status": leaflet.status,
                    "document_source_type": leaflet.source_type,
                },
            )
            for section in sections
        ]
        try:
            vector_service.upsert_documents(chunks)
            leaflet.index_status = "synced" if settings.vector_db_url.strip() else "disabled"
        except Exception as exc:
            leaflet.index_status = "failed"
            logging.getLogger(__name__).error('Approved leaflet index synchronization failed (%s)', type(exc).__name__)
        session.commit()
        return _leaflet_response(leaflet, sections)