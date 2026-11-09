import io
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import session as db_session
from app.db.models import DrugLeafletORM, DrugLeafletSectionORM
from app.schemas.models import LeafletSourceConfirmRequest, LeafletSourcePreviewRequest
from app.services import leaflet_service, leaflet_source_reader


def test_source_preview_request_accepts_frontend_camel_case_fields():
    from app.schemas.models import LeafletSourcePreviewRequest

    payload = LeafletSourcePreviewRequest.model_validate({
        "genericName": "Panadol", "sourceUrl": "https://www.panadol.com/pil",
        "brandName": "Panadol", "dosageForm": "tablet", "specification": "500mg",
        "manufacturer": "Example Labs", "approvalNumber": "A123",
    })
    assert payload.generic_name == "Panadol"
    assert payload.source_url == "https://www.panadol.com/pil"
    assert payload.brand_name == "Panadol"
    assert payload.approval_number == "A123"


def test_preview_and_confirm_source_endpoints_require_authentication():
    from app.api import leaflets

    app = FastAPI()
    app.include_router(leaflets.router, prefix="/api")
    client = TestClient(app)
    payload = {
        "genericName": "Panadol",
        "sourceUrl": "https://www.panadol.com/product/leaflet",
        "specification": "500mg",
    }
    assert client.post("/api/leaflets/source-preview", json=payload).status_code == 401
    assert client.post("/api/leaflets/source-confirm", json={
        "previewId": "preview", "contentHash": "hash", "confirmed": True,
        "genericName": "Panadol", "sections": {"用法用量": "摘要"},
    }).status_code == 401


class FakeHeaders:
    def __init__(self, content_type="text/html; charset=utf-8", length=None):
        self.content_type = content_type
        self.length = length

    def get_content_type(self):
        return self.content_type.split(";", 1)[0]

    def get(self, key, default=None):
        if key.lower() == "content-type":
            return self.content_type
        if key.lower() == "content-length":
            return self.length or default
        return default


class FakeResponse:
    def __init__(self, content, url, content_type="text/html; charset=utf-8"):
        self.content = content
        self.url = url
        self.headers = FakeHeaders(content_type, str(len(content)))

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def geturl(self):
        return self.url

    def read(self, _limit=-1):
        return self.content


HTML = """<html><head><title>Panadol 500mg</title><script>SHOULD_NOT_APPEAR</script></head>
<body><h1>药品名称</h1><p>Panadol</p><h2>规格</h2><p>500mg</p>
<h2>用法用量</h2><p>TEST_SOURCE_TEXT_DO_NOT_PERSIST 使用时遵循包装和医生指导。</p>
<h2>禁忌</h2><p>TEST_SOURCE_WARNING_DO_NOT_PERSIST 过敏者避免使用。</p></body></html>""".encode()


def test_source_fetch_enforces_allowlisted_https_and_extracts_visible_sections(monkeypatch):
    assert leaflet_source_reader.is_allowlisted_source_url("https://www.panadol.com/product/leaflet")
    for bad_url in (
        "http://www.panadol.com/product/leaflet",
        "https://panadol.com.evil.test/product/leaflet",
        "https://user@www.panadol.com/product/leaflet",
        "https://www.panadol.com:8443/product/leaflet",
    ):
        assert not leaflet_source_reader.is_allowlisted_source_url(bad_url)

    monkeypatch.setattr(
        leaflet_source_reader._SAFE_OPENER,
        "open",
        lambda *_args, **_kwargs: FakeResponse(HTML, "https://www.panadol.com/product/leaflet"),
    )
    source = leaflet_source_reader.read_allowlisted_source("https://www.panadol.com/product/leaflet")
    sections = leaflet_source_reader.extract_target_sections(source["text"])

    assert source["content_type"] == "text/html"
    assert "SHOULD_NOT_APPEAR" not in source["text"]
    assert "用法用量" in sections and "禁忌" in sections


def test_html_heading_tags_disambiguate_english_dosage_and_contraindication_sections():
    from app.services.leaflet_source_reader import _extract_html

    html = b"""<h2>3. How to take Panadol 500mg</h2><p>Follow the package directions.</p>
    <p>Do not take more frequently than every four hours.</p>
    <h2>Do not take Panadol 500mg</h2><p>Avoid use if allergic to an ingredient.</p>"""
    text, _ = _extract_html(html, "text/html")
    sections = leaflet_source_reader.extract_target_sections(text)

    assert set(sections) == {"用法用量", "禁忌"}
    assert "Follow the package directions" in sections["用法用量"]
    assert "Do not take more frequently" in sections["用法用量"]
    assert "Avoid use if allergic" in sections["禁忌"]


def test_pdf_source_is_parsed_but_original_text_is_not_in_summary(monkeypatch):
    import pypdf

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    pdf = io.BytesIO()
    writer.write(pdf)
    monkeypatch.setattr(
        leaflet_source_reader._SAFE_OPENER,
        "open",
        lambda *_args, **_kwargs: FakeResponse(pdf.getvalue(), "https://www.panadol.com/leaflet.pdf", "application/pdf"),
    )

    with pytest.raises(ValueError, match="可读说明书内容"):
        leaflet_source_reader.read_allowlisted_source("https://www.panadol.com/leaflet.pdf")


def test_source_preview_and_confirmation_save_only_user_confirmed_summary(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / (uuid4().hex + '.db')}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(leaflet_service, "SessionLocal", factory)
    monkeypatch.setattr(leaflet_service.settings, "leaflet_output_dir", str(tmp_path / "leaflets"))
    db_session.init_db()

    monkeypatch.setattr(leaflet_service, "read_allowlisted_source", lambda _url: {
        "url": "https://www.panadol.com/product/leaflet",
        "content_type": "text/html",
        "title": "Panadol 500mg Patient Leaflet",
        "content_hash": "a" * 64,
        "text": "药品名称：Panadol\n规格：500mg\n生产企业：Example Labs\n批准文号：A123\n用法用量\nTEST_SOURCE_TEXT_DO_NOT_PERSIST 使用时遵循包装和医生指导。\n禁忌\nTEST_SOURCE_WARNING_DO_NOT_PERSIST 过敏者避免使用。",
    })
    monkeypatch.setattr(leaflet_service, "extract_target_sections", lambda text: {
        "用法用量": "TEST_SOURCE_TEXT_DO_NOT_PERSIST 使用时遵循包装和医生指导。",
        "禁忌": "TEST_SOURCE_WARNING_DO_NOT_PERSIST 过敏者避免使用。",
    })
    monkeypatch.setattr(leaflet_service, "summarize_target_sections", lambda _sections: {
        "用法用量": "核对包装说明或遵从医生指导。",
        "禁忌": "对该药过敏者不应使用。",
    })
    request = LeafletSourcePreviewRequest(
        generic_name="Panadol", specification="500mg", manufacturer="Example Labs",
        approval_number="A123", source_url="https://www.panadol.com/product/leaflet"
    )
    preview = leaflet_service.preview_official_leaflet_source(request, owner="owner-a")
    assert preview.identity_status == "verified"
    assert "TEST_SOURCE_TEXT_DO_NOT_PERSIST" not in json.dumps(preview.sections)
    with pytest.raises(ValueError, match="明确确认"):
        leaflet_service.confirm_official_leaflet_source(LeafletSourceConfirmRequest(
            previewId=preview.preview_id, contentHash=preview.content_hash, confirmed=False,
            genericName="Panadol", specification="500mg", manufacturer="Example Labs",
            approvalNumber="A123", sections=preview.sections,
        ), owner="owner-a")

    saved = leaflet_service.confirm_official_leaflet_source(LeafletSourceConfirmRequest(
        previewId=preview.preview_id, contentHash=preview.content_hash, confirmed=True,
        genericName="Panadol", specification="500mg", manufacturer="Example Labs",
        approvalNumber="A123", sections=preview.sections,
    ), owner="owner-a")
    assert saved.status == "pending_review"
    assert saved.source_type == "official_source_ai_summary"
    assert saved.source_url == "https://www.panadol.com/product/leaflet"
    assert all("TEST_SOURCE" not in section.content for section in saved.sections)
    with factory() as session:
        row = session.scalar(select(DrugLeafletORM).where(DrugLeafletORM.id == saved.id))
        sections = session.scalars(select(DrugLeafletSectionORM).where(DrugLeafletSectionORM.leaflet_id == saved.id)).all()
    assert row.status == "pending_review"
    assert row.source_url == "https://www.panadol.com/product/leaflet"
    assert all("TEST_SOURCE" not in section.content for section in sections)
    assert b"TEST_SOURCE" not in Path(row.raw_file_path).read_bytes()
    engine.dispose()


def test_source_preview_is_owner_bound_and_rejects_identity_conflicts(monkeypatch):
    monkeypatch.setattr(leaflet_service, "read_allowlisted_source", lambda _url: {
        "url": "https://www.panadol.com/product/leaflet", "content_type": "text/html",
        "title": "Different medicine", "content_hash": "b" * 64,
        "text": "药品名称：OtherDrug\n规格：500mg\n用法用量\n内容",
    })
    monkeypatch.setattr(leaflet_service, "extract_target_sections", lambda _text: {"用法用量": "内容"})
    preview = leaflet_service.preview_official_leaflet_source(
        LeafletSourcePreviewRequest(generic_name="Panadol", source_url="https://www.panadol.com/product/leaflet"),
        owner="owner-a",
    )
    assert preview.identity_status == "conflict"
    with pytest.raises(ValueError, match="不属于当前账号"):
        leaflet_service.confirm_official_leaflet_source(LeafletSourceConfirmRequest(
            previewId=preview.preview_id, contentHash=preview.content_hash, confirmed=True,
            genericName="Panadol", sections={"用法用量": "文本"},
        ), owner="owner-b")
