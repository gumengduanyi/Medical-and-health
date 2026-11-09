from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any
from urllib import error, parse, request

from app.schemas.models import ChatResponse, RagSource
from app.core.config import settings
from app.services import data_store
from app.services.knowledge_base import get_knowledge_documents
from app.services import leaflet_service, reranker_service, vector_service, web_search_service
from app.services.leaflet_identity import compare_identity
from app.services.leaflet_search import search_source_links
from app.services.leaflet_source_reader import extract_target_sections, read_allowlisted_source, summarize_target_sections


@dataclass(frozen=True)
class RagChunk:
    id: str
    title: str
    source_type: str
    content: str
    metadata: dict[str, Any]


_TERM_PATTERN = re.compile(r"[0-9a-zA-Z]+|[\u4e00-\u9fff]+")
_URGENT_KEYWORDS = ("胸痛", "呼吸困难", "晕厥", "意识模糊", "大出血", "呕血", "黑便", "急诊")
_GREETING_MESSAGES = ("你好", "您好", "嗨", "哈喽", "在吗", "早上好", "中午好", "下午好", "晚上好")
_THANKS_MESSAGES = ("谢谢", "感谢", "辛苦了", "多谢")
_IDENTITY_MESSAGES = ("你是谁", "你能做什么", "你能干什么", "你可以做什么", "介绍一下自己")
_PROFILE_QUERY_TERMS = ("健康档案", "个人资料", "我的资料", "我的档案", "个人信息")
_GENERIC_QUERY_TERMS = {
    "最近",
    "怎么",
    "怎么办",
    "为什么",
    "我的",
    "会不会",
    "是否",
    "影响",
    "情况",
    "问题",
    "介绍",
    "告诉",
}
_WEB_SEARCH_TERMS = (
    "最新",
    "近期",
    "指南",
    "官方",
    "说明书",
    "政策",
    "现在",
    "目前",
    "联网",
    "网上",
    "搜索",
)
_PERSONAL_QUERY_TERMS = ("我的", "我最近", "我现在", "我这次", "我之前", "我服用", "我吃", "本人", "这份报告", "这份体检报告", "这份检查", "这张报告", "这张化验单", "这个报告", "报告里的", "这项指标", "这些指标", "我的结果", "最近一次报告", "最近的报告")
_FOLLOW_UP_TERMS = ("它", "他", "这个", "那个", "该药", "此药", "其", "上述", "刚才", "刚刚", "接着", "继续", "还有呢", "然后呢", "那呢")
_CITATION_PATTERN = re.compile(r"\[(E\d+)\]")
_OLLAMA_TIMEOUT_SECONDS = 120
_LOCAL_HTTP_OPENER = request.build_opener(request.ProxyHandler({}))
_SYSTEM_PROMPT = f"""你是{settings.assistant_name}，{settings.assistant_role}。
你的服务范围包括：{settings.assistant_scope}，也包括一般性的健康知识交流。
请像正常的中文助手一样理解上下文、自然回答，不要机械复述“检索证据”或固定模板。
你必须遵守以下边界：
1. 一般健康知识可以根据你的通用知识解释；涉及用户个人健康档案、检查结果、药品记录时，只能使用给定资料中的事实，不能猜测或补全。
2. 如果项目资料不足，直接说明“项目资料中没有找到相关信息”，然后可以补充一般健康常识，并明确这不是对用户个人情况的判断。
3. 不得虚构药品名称、剂量、禁忌、检查结果、指南、来源、日期或网页内容。
4. 不做确定性诊断，不开处方，不建议用户自行停药、换药或调整剂量。
5. 涉及胸痛、呼吸困难、晕厥、意识模糊、大出血、呕血、黑便等急症信号时，必须建议及时线下就医或急诊。
6. 回答要自然、简洁、中文、面向普通用户；涉及医学判断时必须明确“以医生意见为准”。
7. 不要声称自己查阅了互联网、实时资料或医生意见，除非这些内容确实出现在给定证据中。
8. 只能使用当前档案中明确填写的姓名和病史；缺失时不得猜测用户姓名、称谓或疾病。
9. 连续对话时结合此前用户和助手消息理解指代；历史回答只是对话上下文，不是证据，事实结论应以本轮提供的资料为准，也不得复用历史轮次引用编号。
10. 输出必须符合 JSON 格式：{{"statements":[{{"text":"单条陈述","evidence_ids":["E1"]}}]}}。每项只写一个完整陈述；使用本轮检索证据支持的事实时填写真实来源编号，不得伪造。
11. 允许基于通用知识作答，但必须在陈述开头明确标为“一般健康知识”，其 evidence_ids 为空；不能伪装成用户报告结论。简单问候也应自然结合上下文回应，不要擅自引入疾病。"""


class CitationValidationError(Exception):
    pass


def _build_chinese_ngrams(fragment: str) -> list[str]:
    grams: list[str] = []
    length = len(fragment)
    max_size = min(4, length)
    for size in range(2, max_size + 1):
        for start in range(0, length - size + 1):
            grams.append(fragment[start : start + size])
    if length <= 4:
        grams.append(fragment)
    return grams


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for match in _TERM_PATTERN.finditer(text.lower()):
        term = match.group(0)
        if re.fullmatch(r"[0-9a-zA-Z]+", term):
            if len(term) >= 2:
                tokens.append(term)
            continue
        tokens.extend(_build_chinese_ngrams(term))
    return tokens


def _score(query: str, content: str) -> float:
    query_tokens = Counter(_tokenize(query))
    if not query_tokens:
        return 0.0

    content_tokens = Counter(_tokenize(content))
    overlap = sum(min(count, content_tokens.get(token, 0)) for token, count in query_tokens.items())
    exact_bonus = sum(1.5 for token in query_tokens if len(token) >= 2 and token in content)
    return float(overlap + exact_bonus)


def _is_profile_query(message: str) -> bool:
    return any(term in message for term in _PROFILE_QUERY_TERMS)


def _is_personal_context_query(message: str, history: list[dict[str, str]]) -> bool:
    user_text = " ".join(
        [str(item.get("content", "")) for item in history if item.get("role") == "user"]
        + [message]
    )
    terms = (*_PERSONAL_QUERY_TERMS, *_PROFILE_QUERY_TERMS, "我有", "我是不是", "我是否")
    return any(term in user_text for term in terms)


def _is_report_evidence_query(message: str) -> bool:
    return any(term in message for term in ("报告", "体检", "检验", "化验", "指标", "检查结果"))


def _sanitize_history(history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    clean_history = []
    for item in (history or [])[-12:]:
        role = item.get("role")
        content = _CITATION_PATTERN.sub("", str(item.get("content", ""))).strip()[:1600]
        if role in {"user", "assistant"} and content:
            clean_history.append({"role": role, "content": content})
    return clean_history


def _is_follow_up(message: str, history: list[dict[str, str]]) -> bool:
    return bool(history) and any(term in message for term in _FOLLOW_UP_TERMS)


def _conversation_context(history: list[dict[str, str]], message: str) -> str:
    if not history:
        return "本轮没有此前对话。"
    turns = "\n".join(
        f"{'用户' if item['role'] == 'user' else '助手'}：{item['content']}"
        for item in history[-6:]
    )
    if _is_follow_up(message, history):
        return (
            f"此前对话（按时间顺序）：\n{turns}\n"
            f"当前问题含有指代词。请优先将它解析为最近明确讨论的对象；若最近对象是药品，"
            f"就围绕同一药品回答，并在第一句明确点出药名。不要把用户输入中的无关单字、英文字符或错别字误当成新主题，"
            f"也不要在已有明确指代对象时反问用户对象是什么。若用户问该药用法用量，而证据没有说明书剂量，"
            f"明确说当前资料未提供经核实的用法用量，不得自行编造剂量。"
        )
    return f"此前对话（按时间顺序，仅用于理解本轮语境）：\n{turns}"


def _has_meaningful_overlap(message: str, chunk: RagChunk) -> bool:
    if _is_profile_query(message):
        return chunk.source_type == "profile"

    query_terms = {
        token
        for token in _tokenize(message)
        if len(token) >= 2 and token not in _GENERIC_QUERY_TERMS
    }
    if not query_terms:
        return False

    content_terms = set(_tokenize(f"{chunk.title} {chunk.content}"))
    overlap = query_terms & content_terms
    if len(overlap) >= 2:
        return True

    # A single exact medicine or named topic is sufficient; generic terms such
    # as "血压" alone must not expose unrelated personal or knowledge records.
    named_terms = {
        token
        for token in overlap
        if token in chunk.title or token in chunk.metadata.get("tags", [])
    }
    return len(named_terms) >= 1 and any(len(token) >= 3 for token in named_terms)


def _chunk_score(message: str, chunk: RagChunk) -> float:
    return _score(message, f"{chunk.title}；{chunk.content}")


def _filter_relevant_chunks(message: str, chunks: list[RagChunk]) -> list[RagChunk]:
    return [
        chunk
        for chunk in chunks
        if _chunk_score(message, chunk) >= settings.rag_min_score
        and _has_meaningful_overlap(message, chunk)
    ]


def _truncate(text: str, limit: int = 140) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1] + "…"


def _build_profile_chunk(owner_id: str | None) -> RagChunk:
    if not owner_id:
        return RagChunk(id="public_context", title="未选择健康档案", source_type="context",
                        content="当前请求未绑定具体健康档案。", metadata={})
    profile = data_store.get_profile(owner_id)
    details = [
        f"姓名：{profile.name}" if profile.name else "",
        f"性别：{profile.sex}" if profile.sex else "",
        f"年龄：{profile.age}" if profile.age else "",
        f"身高：{profile.height}cm" if profile.height else "",
        f"体重：{profile.weight}kg" if profile.weight else "",
        f"药物过敏史：{profile.allergy}" if profile.allergy else "",
        f"既往病史：{profile.disease}" if profile.disease else "",
        f"家族史：{profile.family_history}" if profile.family_history else "",
    ]
    content = "；".join(value for value in details if value) or "当前健康档案尚未填写。"
    return RagChunk(id=profile.id, title="个人健康档案", source_type="profile", content=content,
                    metadata={"profile_id": profile.id})


def _build_record_chunks(owner_id: str | None) -> list[RagChunk]:
    if not owner_id:
        return []

    from sqlalchemy import select
    from app.db.models import ReportORM
    from app.db.session import SessionLocal

    records = [
        record for record in data_store.list_records(owner_id)
        if record.get("status") in {"已确认", "confirmed"}
    ]
    record_ids = [record["id"] for record in records]
    report_by_record = {}
    if record_ids:
        with SessionLocal() as session:
            reports = session.scalars(select(ReportORM).where(
                ReportORM.owner_id == owner_id,
                ReportORM.record_id.in_(record_ids),
            )).all()
        report_by_record = {report.record_id: report for report in reports}

    profile = data_store.get_profile(owner_id)
    chunks: list[RagChunk] = []
    for record in records:
        report = report_by_record.get(record["id"])
        source_title = report.name if report and report.name else record["title"]
        source_date = (report.report_time if report and report.report_time else record["date"])[:10]
        metadata = {
            "profile_id": profile.id,
            "record_id": record["id"],
            "record_date": source_date,
            "report_date": source_date,
            "report_name": source_title,
        }
        if report:
            metadata["report_id"] = report.id
        items = record.get("items", [])
        if not items:
            chunks.append(RagChunk(
                id=record["id"], title=f"{source_title} · {source_date}", source_type="record",
                content=f"已确认归档记录：{source_title}；原报告日期：{source_date}；{record.get('content', '')}",
                metadata=metadata,
            ))
            continue

        for position, item in enumerate(items):
            label = str(item.get("label", "")).strip()
            value = str(item.get("value", "")).strip()
            unit = str(item.get("unit", "")).strip()
            reference = str(item.get("reference", "")).strip()
            status = str(item.get("status", "")).strip()
            item_content = (
                f"已确认归档报告：{source_title}；原报告日期：{source_date}；"
                f"检查指标：{label}；OCR/人工确认结果：{value}{unit or '（单位未识别）'}；"
                f"报告识别的参考范围：{reference or '未识别'}；"
                f"OCR状态提示（非医学结论）：{status or '未提供'}。"
            )
            chunks.append(RagChunk(
                id=f"{record['id']}:item:{item.get('id') or position}",
                title=f"{source_title} · {source_date} · {label or '检查指标'}",
                source_type="report_metric",
                content=item_content,
                metadata={
                    **metadata,
                    "metric_label": label,
                    "metric_value": value,
                    "metric_unit": unit,
                    "metric_reference": reference,
                    "metric_status": status,
                },
            ))
    return chunks


def _build_medicine_chunks(owner_id: str | None) -> list[RagChunk]:
    if not owner_id:
        return []
    chunks: list[RagChunk] = []
    profile = data_store.get_profile(owner_id)
    for item in data_store.list_medicines(owner_id):
        chunks.append(
            RagChunk(
                id=item.id or item.name,
                title=item.name,
                source_type="medicine",
                content=f"药品名称：{item.name}；用法用量：{item.dose}；库存：{item.stock}；有效期：{item.expire}；风险提示：{item.risk}。",
                metadata={"profile_id": profile.id, "medicine_id": item.id, "expire": item.expire},
            )
        )
    return chunks


def _build_knowledge_chunks() -> list[RagChunk]:
    chunks: list[RagChunk] = []
    for doc in get_knowledge_documents():
        chunks.append(
            RagChunk(
                id=doc.id,
                title=doc.title,
                source_type=doc.source_type,
                content=f"{doc.title}；关键词：{'、'.join(doc.tags)}；{doc.content}",
                metadata={"tags": list(doc.tags), "knowledge_id": doc.id},
            )
        )
    return chunks


def _build_leaflet_chunks() -> list[RagChunk]:
    return [
        RagChunk(
            id=chunk.id,
            title=chunk.title,
            source_type=chunk.source_type,
            content=chunk.content,
            metadata=chunk.metadata,
        )
        for chunk in leaflet_service.approved_chunks()
    ]


def search_approved_leaflets(query: str) -> dict[str, Any]:
    query = query.strip()
    if not query:
        return {"status": "empty", "results": [], "message": "请输入药品名称或关键词"}
    try:
        chunks = [chunk for chunk in _build_leaflet_chunks()
                  if chunk.metadata.get("review_status") == "approved"]
        relevant = _filter_relevant_chunks(query, chunks)
        relevant.sort(key=lambda chunk: (-_chunk_score(query, chunk), chunk.id))
        results = [
            {"id": chunk.id, "name": chunk.metadata.get("drug_name", chunk.title),
             "content": chunk.content, "source_url": chunk.metadata.get("source_url", ""),
             "status": "approved", "section_name": chunk.metadata.get("section", "")}
            for chunk in relevant[:settings.rag_top_k]
        ]
    except Exception:
        return {"status": "unavailable", "results": [], "message": "说明书检索暂不可用，请稍后重试"}
    return {"status": "ready" if results else "empty", "results": results,
            "message": "以下为相关已审核知识，不代表已确认药品身份" if results else "未找到相关已审核说明书"}


def build_corpus(owner_id: str | None = None) -> list[RagChunk]:
    return [
        _build_profile_chunk(owner_id),
        *_build_record_chunks(owner_id),
        *_build_medicine_chunks(owner_id),
        *_build_knowledge_chunks(),
        *_build_leaflet_chunks(),
    ]


def _is_urgent(message: str) -> bool:
    return any(keyword in message for keyword in _URGENT_KEYWORDS)


def _should_web_search(message: str) -> bool:
    if _is_profile_query(message) or _is_urgent(message):
        return False
    return any(term in message for term in _WEB_SEARCH_TERMS)


def _matches_social_message(message: str, candidates: tuple[str, ...]) -> bool:
    clean_message = re.sub(r"[，。！？、,.!?\s]", "", message).lower()
    return clean_message in candidates


def _is_social_message(message: str) -> bool:
    return any(_matches_social_message(message, candidates) for candidates in (
        _GREETING_MESSAGES, _THANKS_MESSAGES, _IDENTITY_MESSAGES,
    ))


def _format_sources(chunks: list[RagChunk], scores: dict[str, float]) -> list[RagSource]:
    sources: list[RagSource] = []
    for chunk in chunks:
        sources.append(
            RagSource(
                id=chunk.id,
                title=chunk.title,
                source_type=chunk.source_type,
                excerpt=_truncate(chunk.content),
                score=round(scores.get(chunk.id, 0.0), 3),
                metadata=chunk.metadata,
            )
        )
    return sources


def _prepare_evidence(hits: list[RagChunk], scores: dict[str, float], web_sources: list[RagSource]) -> list[dict[str, Any]]:
    packets: list[dict[str, Any]] = []
    for chunk in hits:
        source = _format_sources([chunk], scores)[0]
        packets.append({"citation_id": f"E{len(packets) + 1}", "source": source, "content": chunk.content})
    for source in web_sources:
        packets.append({"citation_id": f"E{len(packets) + 1}", "source": source, "content": source.excerpt})

    bound_packets = []
    for packet in packets:
        citation_id = packet["citation_id"]
        source = packet["source"]
        source_metadata = {**source.metadata, "citation_id": citation_id}
        bound_source = source.model_copy(update={"metadata": source_metadata})
        bound_packets.append({**packet, "source": bound_source})
    return bound_packets


def _bind_cited_sources(answer: str, evidence: list[dict[str, Any]]) -> list[RagSource] | None:
    evidence_by_id = {packet["citation_id"]: packet["source"] for packet in evidence}
    cited_ids = list(dict.fromkeys(_CITATION_PATTERN.findall(answer)))
    if any(citation_id not in evidence_by_id for citation_id in cited_ids):
        return None
    if evidence:
        normalized = re.sub(r"([。！？；])\s*(\[E\d+\])", r" \2\1", answer)
        statements = [part.strip() for part in re.split(r"[。！？；\n]+", normalized) if part.strip()]
        for statement in statements:
            if _CITATION_PATTERN.search(statement):
                continue
            if statement.startswith(("一般健康知识：", "一般健康知识:")):
                continue
            return None
    return [evidence_by_id[citation_id] for citation_id in cited_ids]


def _vector_hits_to_chunks(hits: list[vector_service.VectorHit]) -> list[RagChunk]:
    return [
        RagChunk(
            id=hit.id,
            title=hit.title,
            source_type=hit.source_type,
            content=hit.content,
            metadata={**hit.metadata, "retrieval": "qdrant", "vector_score": hit.score},
        )
        for hit in hits
    ]


def retrieve_relevant_chunks(message: str, corpus: list[RagChunk], limit: int | None = None) -> list[RagChunk]:
    result_limit = limit or settings.rag_top_k
    ranked = sorted(corpus, key=lambda chunk: (_chunk_score(message, chunk), len(chunk.content)), reverse=True)
    filtered = _filter_relevant_chunks(message, ranked)
    return filtered[:result_limit]


_READ_ONLY_TOOL_SOURCES = {
    "search_public_knowledge": {"knowledge", "public"},
    "search_my_health_data": {"profile", "record", "report_metric", "medicine"},
    "search_medicine_leaflet_sources": {"drug_leaflet"},
}
_READ_ONLY_TOOL_LIMIT = 4
_MEDICINE_QUERY_TERMS = ("药", "阿司匹林", "布洛芬", "对乙酰氨基酚", "用药", "服用", "用法", "用量", "剂量", "禁忌", "说明书", "使用说明", "副作用", "不良反应")


def _plan_read_only_tools(
    message: str,
    retrieval_query: str,
    personal_context: bool,
    owner_id: str | None,
) -> list[str]:
    calls = ["search_public_knowledge"]
    if personal_context and owner_id:
        calls.append("search_my_health_data")
    if any(term in retrieval_query for term in _MEDICINE_QUERY_TERMS):
        calls.append("search_medicine_leaflet_sources")
    if _should_web_search(message) or _should_web_search(retrieval_query):
        calls.append("search_local_web")
    return calls[:_READ_ONLY_TOOL_LIMIT]


def _extract_medicine_name(query: str, corpus: list[RagChunk]) -> tuple[str, str]:
    candidates: dict[str, tuple[str, str]] = {}
    for chunk in corpus:
        if chunk.source_type not in {"medicine", "drug_leaflet", "knowledge"}:
            continue
        metadata = chunk.metadata
        values = [metadata.get("drug_name", ""), metadata.get("brand_name", "")]
        if chunk.source_type == "medicine":
            values.append(chunk.title)
        if chunk.source_type == "knowledge":
            values.extend(metadata.get("tags", []))
        for value in values:
            name = str(value).strip()
            if len(name) >= 2 and name.casefold() in query.casefold():
                candidates[name.casefold()] = (name, str(metadata.get("specification", "")))
    query_strength = re.search(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?\s*(?:mg|mcg|μg|µg|g|ml)(?![A-Za-z])", query, re.IGNORECASE)
    parsed_strength = re.sub(r"\s+", "", query_strength.group(0)) if query_strength else ""
    if candidates:
        name, stored_specification = max(candidates.values(), key=lambda item: len(item[0]))
        return name, stored_specification or parsed_strength

    markers = ("说明书", "使用说明", "用法用量", "怎么用", "如何使用", "怎么吃", "有什么禁忌", "有哪些禁忌", "副作用", "不良反应", "能不能吃", "可以吃吗")
    query_lower = query.casefold()
    marker_index = min(
        (query_lower.find(marker.casefold()), marker)
        for marker in markers if query_lower.find(marker.casefold()) >= 0
    ) if any(query_lower.find(marker.casefold()) >= 0 for marker in markers) else (-1, "")
    latin_medicine = re.search(
        r"\b([A-Za-z][A-Za-z0-9-]{2,})(?:\s+(\d+(?:[.,]\d+)?\s*(?:mg|mcg|μg|µg|g|ml)))?\b",
        query,
        re.IGNORECASE,
    )
    if latin_medicine:
        return latin_medicine.group(1), re.sub(r"\s+", "", latin_medicine.group(2) or "")
    if marker_index[0] < 0:
        return "", ""

    prefix = query[:marker_index[0]].strip(" ，。！？、:：")
    prefix = re.sub(r"(?:的|有什么|有哪些|的用法|怎么用|用法用量)+$", "", prefix).strip()
    prefix = re.sub(
        r"^(?:请问|请帮我查一下|帮我查一下|帮我查|查一下|搜索|介绍一下|我想知道|我想问|帮我|请|关于)+",
        "",
        prefix,
    ).strip(" ，。！？、:：")
    prefix = re.sub(r"^(?:它的|他的|她的|这个药的|该药的|此药的|它|他|她)+", "", prefix).strip()
    if 2 <= len(prefix) <= 80:
        return prefix, ""
    return "", ""


def _run_read_only_tools(
    tool_calls: list[str],
    retrieval_query: str,
    corpus: list[RagChunk],
    vector_hits: list[vector_service.VectorHit],
) -> tuple[list[RagChunk], list[RagSource]]:
    corpus_by_id = {chunk.id: chunk for chunk in corpus}
    vector_chunks = [chunk for chunk in _vector_hits_to_chunks(vector_hits) if chunk.id in corpus_by_id]
    retrieved: dict[str, RagChunk] = {}
    web_sources: list[RagSource] = []

    for tool_name in tool_calls[:_READ_ONLY_TOOL_LIMIT]:
        if tool_name == "search_local_web":
            web_sources.extend(
                source.model_copy(update={
                    "metadata": {**source.metadata, "tool_name": "search_local_web"}
                })
                for source in web_search_service.search(retrieval_query)
            )
            continue
        if tool_name == "search_medicine_leaflet_sources":
            medicine_name, specification = _extract_medicine_name(retrieval_query, corpus)
            if medicine_name:
                for url, title in search_source_links(medicine_name, specification)[:1]:
                    domain = parse.urlparse(url).hostname or ""
                    source_type = "leaflet_link"
                    excerpt = "域名筛选通过的说明书来源候选；页面内容未读取，请打开链接核对。"
                    metadata = {
                        "url": url,
                        "domain": domain,
                        "trusted_domain": True,
                        "content_verified": False,
                        "tool_name": tool_name,
                        "drug_name": medicine_name,
                        "specification": specification,
                    }
                    identity_expected = {"通用名": medicine_name}
                    if specification:
                        identity_expected["规格"] = specification
                    try:
                        source = read_allowlisted_source(url)
                        identity = compare_identity(identity_expected, source["text"])
                        identity_status = "conflict" if identity["conflicting"] else (
                            "verified" if "通用名" in identity["matched"] and specification and "规格" in identity["matched"]
                            else "partial"
                        )
                        metadata["identity_status"] = identity_status
                        if identity_status == "verified":
                            summaries = summarize_target_sections(extract_target_sections(source["text"]))
                            if summaries:
                                source_type = "leaflet_summary"
                                excerpt = "；".join(f"{name}摘要：{content}" for name, content in summaries.items())
                                metadata.update({
                                    "content_verified": True,
                                    "summary_only": True,
                                    "source_content_hash": source["content_hash"],
                                })
                    except (OSError, ValueError, TimeoutError):
                        pass
                    web_sources.append(RagSource(
                        id=f"leaflet_source_{len(web_sources) + 1}",
                        title=title or f"{medicine_name} 说明书来源候选",
                        source_type=source_type,
                        excerpt=excerpt,
                        score=0.9 if source_type == "leaflet_summary" else 0.8,
                        metadata=metadata,
                    ))
            allowed_sources = _READ_ONLY_TOOL_SOURCES[tool_name]
        else:
            allowed_sources = _READ_ONLY_TOOL_SOURCES.get(tool_name)
        if not allowed_sources:
            continue
        tool_corpus = [chunk for chunk in corpus if chunk.source_type in allowed_sources]
        allowed_ids = {chunk.id for chunk in tool_corpus}
        candidates_by_id = {
            chunk.id: chunk for chunk in vector_chunks if chunk.id in allowed_ids
        }
        for chunk in retrieve_relevant_chunks(retrieval_query, tool_corpus, settings.rag_candidate_k):
            candidates_by_id[chunk.id] = chunk
        for chunk in _filter_relevant_chunks(retrieval_query, list(candidates_by_id.values())):
            retrieved[chunk.id] = RagChunk(
                id=chunk.id,
                title=chunk.title,
                source_type=chunk.source_type,
                content=chunk.content,
                metadata={**chunk.metadata, "tool_name": tool_name},
            )

    return list(retrieved.values()), web_sources


def _filter_corpus_for_profile(corpus: list[RagChunk], profile_id: str | None) -> list[RagChunk]:
    filtered: list[RagChunk] = []
    for chunk in corpus:
        chunk_profile_id = chunk.metadata.get("profile_id")
        if not chunk_profile_id or chunk_profile_id == profile_id:
            filtered.append(chunk)
    return filtered


def _profile_context_chunk(corpus: list[RagChunk], profile_id: str | None) -> RagChunk:
    profile_chunk = corpus[0]
    if profile_id and profile_id == profile_chunk.metadata.get("profile_id"):
        return profile_chunk
    return RagChunk(
        id="public_context",
        title="未选择健康档案",
        source_type="context",
        content="当前请求未绑定具体健康档案。",
        metadata={},
    )


def _urgent_response() -> str:
    return (
        "你描述的情况可能需要立即处理。请现在停止在线咨询，尽快拨打 120 或前往最近的急诊；"
        "如果身边有人，请让对方陪同，不要独自驾车。"
    )


def _select_llm_model(context: dict[str, Any] | None = None) -> str:
    if context and isinstance(context, dict):
        if context.get("fast_mode") or context.get("mode") == "fast":
            return settings.fast_llm_model
        model = context.get("model")
        if isinstance(model, str) and model.strip():
            return model.strip()
    return settings.local_llm_model


def _strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def _call_ollama_chat(
    message: str,
    profile_chunk: RagChunk,
    evidence: list[dict[str, Any]],
    history: list[dict[str, str]],
    context: dict[str, Any] | None = None,
) -> str:
    evidence_text = "\n\n".join(
        f"[{item['citation_id']}] {item['source'].title}（{item['source'].source_type}；只读工具：{item['source'].metadata.get('tool_name', 'search_local_web' if item['source'].source_type == 'web' else 'search_public_knowledge')}）\n"
        f"来源日期：{item['source'].metadata.get('record_date') or item['source'].metadata.get('published_at') or '未提供'}\n"
        f"来源内容：{item['content']}\n"
        f"页面状态：{'候选链接，未读取' if item['source'].source_type == 'leaflet_link' else '已读取并生成简要转述（非原文）' if item['source'].source_type == 'leaflet_summary' else '搜索摘要/检索片段'}\n"
        f"来源链接：{item['source'].metadata.get('url', '')}\n"
        f"可信域名筛选：{item['source'].metadata.get('trusted_domain', '不适用')}"
        for item in evidence
    )
    conversation_context = _conversation_context(history, message)
    user_prompt = (
        f"{conversation_context}\n\n"
        f"本轮用户问题：{message}\n\n"
        f"可使用的个人档案资料：{profile_chunk.content}\n\n"
        f"本轮检索证据：\n{evidence_text or '没有找到可引用的相关资料'}\n\n"
        "请结合此前对话自然作答，不要用固定简短话术。每个独立陈述单独作为一个 JSON statements 项；"
        "text 写陈述，evidence_ids 写支持该陈述的本轮来源编号。使用报告或搜索证据时必须给出一个或多个有效编号；"
        "来源编号只能来自上面的证据列表。搜索摘要不是原文全文；对非可信域名只可说明为待核实线索。"
        "若来源是说明书候选链接且页面未读取，只能告知找到了链接，不能声称知道其说明书内容或剂量。"
        "说明书摘要是简要转述，不是原文；不得补足摘要未提供的剂量或章节细节。"
        "如果只能基于通用知识回答，text 必须以“一般健康知识：”开头且 evidence_ids 为空，不能说成用户报告结论。"
        "没有个人资料时不得推测姓名、病史或诊断；只输出 JSON，不要加 Markdown 代码围栏。"
    )
    messages = [{"role": "system", "content": _SYSTEM_PROMPT}, *history]
    messages.append({"role": "user", "content": user_prompt})
    output_schema = {
        "type": "object",
        "properties": {
            "statements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["text", "evidence_ids"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["statements"],
        "additionalProperties": False,
    }
    payload = {
        "model": _select_llm_model(context),
        "stream": False,
        "format": output_schema,
        "options": {"temperature": 0.0, "top_p": 0.6},
        "messages": messages,
    }
    data = json.dumps(payload).encode("utf-8")
    url = f"{settings.local_llm_base_url.rstrip('/')}/api/chat"
    req = request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with _LOCAL_HTTP_OPENER.open(req, timeout=_OLLAMA_TIMEOUT_SECONDS) as response:
        result = json.loads(response.read().decode("utf-8"))
    content = result.get("message", {}).get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Ollama did not return assistant content")
    try:
        structured = json.loads(_strip_thinking(content))
    except json.JSONDecodeError as exc:
        raise CitationValidationError("Ollama returned invalid citation JSON") from exc
    statements = structured.get("statements") if isinstance(structured, dict) else None
    if not isinstance(statements, list):
        raise CitationValidationError("Ollama returned no structured statements")

    available_ids = {item["citation_id"] for item in evidence}
    rendered = []
    for statement in statements:
        if not isinstance(statement, dict):
            raise CitationValidationError("Ollama returned an invalid statement")
        text = str(statement.get("text", "")).strip()
        evidence_ids = statement.get("evidence_ids")
        if not text or not isinstance(evidence_ids, list) or any(not isinstance(item, str) for item in evidence_ids):
            raise CitationValidationError("Ollama returned an invalid citation list")
        if _CITATION_PATTERN.search(text) or any(item not in available_ids for item in evidence_ids):
            continue
        if evidence and not evidence_ids and not text.startswith(("一般健康知识：", "一般健康知识:")):
            continue
        if not evidence and evidence_ids:
            continue
        markers = " ".join(f"[{item}]" for item in dict.fromkeys(evidence_ids))
        fragments = [part.strip() for part in re.split(r"(?<=[。！？；])|\n+", text) if part.strip()]
        rendered.extend(f"{part} {markers}".strip() for part in fragments)
    if not rendered:
        raise CitationValidationError("Ollama returned no statements with valid evidence")
    return "\n".join(rendered)


def generate_health_reply(
    message: str,
    context: dict[str, Any] | None = None,
    owner_id: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> ChatResponse:
    message = message.strip()
    clean_history = _sanitize_history(history)
    recent_user_text = " ".join(
        [item["content"] for item in clean_history if item["role"] == "user"][-4:] + [message]
    )[-1200:]
    prior_user_messages = [item["content"] for item in clean_history if item["role"] == "user"][-2:]
    urgent_context = " ".join(prior_user_messages + [message])
    if _is_urgent(urgent_context):
        return ChatResponse(content=_urgent_response(), sources=[], requires_clinician=True)

    personal_context = _is_personal_context_query(message, clean_history)
    social_message = _is_social_message(message)
    safe_context = dict(context) if isinstance(context, dict) else {}
    safe_context.pop("profile_id", None)

    hits: list[RagChunk] = []
    web_sources: list[RagSource] = []
    if social_message:
        profile_chunk = RagChunk(
            id="no_personal_context", title="未提供个人档案", source_type="context",
            content="本轮是一般对话，不提供用户个人档案或检查资料。", metadata={},
        )
    else:
        corpus = build_corpus(owner_id=owner_id)
        profile_id = corpus[0].metadata.get("profile_id")
        searchable_corpus = _filter_corpus_for_profile(corpus, profile_id)
        if not personal_context:
            searchable_corpus = [
                chunk for chunk in searchable_corpus
                if chunk.source_type not in {"profile", "record", "report_metric", "medicine"}
            ]
            profile_chunk = RagChunk(
                id="no_personal_context", title="未使用个人档案", source_type="context",
                content="本轮问题未要求结合个人健康资料。", metadata={},
            )
        else:
            profile_chunk = _profile_context_chunk(corpus, profile_id)

        safe_context["profile_id"] = profile_id
        tool_calls = _plan_read_only_tools(
            message, recent_user_text, personal_context=personal_context, owner_id=owner_id
        )
        try:
            vector_service.upsert_documents(searchable_corpus)
            vector_hits = vector_service.search(recent_user_text, profile_id=profile_id, limit=settings.rag_candidate_k)
        except Exception:
            vector_hits = []

        candidates, web_sources = _run_read_only_tools(
            tool_calls, recent_user_text, searchable_corpus, vector_hits
        )
        if personal_context and _is_report_evidence_query(recent_user_text):
            candidates.sort(key=lambda chunk: (
                chunk.source_type not in {"report_metric", "record"},
                -_chunk_score(recent_user_text, chunk),
            ))
        hits = reranker_service.rerank(recent_user_text, candidates, settings.rag_top_k)

    score_map = {chunk.id: _chunk_score(recent_user_text, chunk) for chunk in hits}
    evidence = _prepare_evidence(hits, score_map, web_sources)
    if not settings.local_llm_enabled:
        return ChatResponse(content="本地 AI 模型当前未启用，暂时无法生成回答。", sources=[])

    try:
        response_text = _call_ollama_chat(
            message, profile_chunk, evidence, clean_history, context=safe_context
        )
    except CitationValidationError:
        return ChatResponse(content="本轮回答未能通过来源编号校验，因此没有返回未绑定来源的结论。请换个方式提问后重试。", sources=[])
    except (error.URLError, TimeoutError, OSError, json.JSONDecodeError, RuntimeError, KeyError, TypeError, ValueError):
        return ChatResponse(content="AI 服务暂不可用，本轮未生成回答。请稍后重试。", sources=[])

    sources = _bind_cited_sources(response_text, evidence)
    if sources is None:
        return ChatResponse(
            content="我无法把本轮回答中的引用编号与检索资料对应起来，因此没有展示未经核验的来源。请换个方式提问后重试。",
            sources=[],
        )

    return ChatResponse(content=response_text, sources=sources)

def match_medicine_leaflets(medicine):
    """Only a complete, nonconflicting approved identity is authoritative."""
    from sqlalchemy import select
    from app.db.models import DrugLeafletORM, DrugLeafletSectionORM
    from app.db.session import SessionLocal
    fields = ("name", "manufacturer", "specification", "approval_number")
    results = []
    with SessionLocal() as session:
        for row in session.scalars(select(DrugLeafletORM).where(DrugLeafletORM.status == "approved")):
            values = {"name": row.generic_name, "manufacturer": row.manufacturer,
                      "specification": row.specification, "approval_number": row.approval_number}
            related = (medicine.name.strip() in {row.generic_name.strip(), row.brand_name.strip()}
                       or bool(medicine.approval_number.strip()) and medicine.approval_number.strip() == row.approval_number.strip())
            if not related:
                continue
            missing = [key for key in fields if not getattr(medicine, key).strip() or not values[key].strip()]
            conflicts = [key for key in fields if getattr(medicine, key).strip() and values[key].strip() and getattr(medicine, key).strip() != values[key].strip()]
            status = "conflict" if conflicts else "partial" if missing else "exact"
            sections = list(session.scalars(select(DrugLeafletSectionORM).where(DrugLeafletSectionORM.leaflet_id == row.id).order_by(DrugLeafletSectionORM.section_order)))
            results.append({"id":row.id,"name":row.generic_name,"manufacturer":row.manufacturer,"specification":row.specification,"approval_number":row.approval_number,"status":status,"authoritative":status == "exact","missing_fields":missing,"conflicting_fields":conflicts,"source_url":row.source_url,"sections":[{"section_name":s.section_name,"content":s.content} for s in sections]})
    status = next((value for value in ("exact", "partial", "conflict") if any(row["status"] == value for row in results)), "missing")
    flattened = []
    for candidate in results:
        for section in candidate["sections"] or [{"content":"", "section_name":""}]:
            flattened.append({**candidate, **section, "status":"approved", "match_status":candidate["status"], "match_reasons":candidate["conflicting_fields"] + candidate["missing_fields"]})
    return {"status":status,"authoritative":status == "exact","results":flattened,"message":"仅完整身份一致且已审核的说明书可作为该药品资料；相关候选不构成用药建议。"}
