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
from app.services.leaflets import leaflet_service
from app.services.leaflets import leaflet_source_reader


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
    from app.services.leaflets.leaflet_source_reader import _extract_html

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


@pytest.mark.parametrize(
    "source_strength",
    ["110mg", "0.10mg", "10mg/ml", "10 mg / ml", "10mg2", "10\nmg"],
)
def test_source_strength_requires_complete_same_line_match(source_strength):
    from app.services.leaflets.leaflet_identity import compare_identity

    comparison = compare_identity({"规格": "10mg"}, source_strength)
    assert comparison == {"matched": [], "missing": ["规格"], "conflicting": []}


@pytest.mark.parametrize(
    "source_strength", ["10mg", "10 mg", "10MG", "规格10mg", "Fixture 10 mg film-coated tablets"],
)
def test_source_strength_preserves_supported_exact_matches(source_strength):
    from app.services.leaflets.leaflet_identity import compare_identity

    comparison = compare_identity({"规格": "10mg"}, source_strength)
    assert comparison == {"matched": ["规格"], "missing": [], "conflicting": []}


@pytest.mark.parametrize(
    ("source_text", "matched"),
    [
        ("生产企业：Fixture Pharma", True),
        ("生產廠家：Fixture Pharma", True),
        ("製造商：Fixture Pharma", True),
        ("Manufacturer: Fixture Pharma", True),
        ("Manufactured by\nFixture Pharma", True),
        ("上市许可持有人：Fixture Pharma", False),
        ("Marketing authorisation holder: Fixture Pharma", False),
        ("Distributed by: Fixture Pharma", False),
        ("Contact Fixture Pharma for information", False),
    ],
)
def test_source_manufacturer_requires_explicit_manufacturing_evidence(source_text, matched):
    from app.services.leaflets.leaflet_identity import compare_identity

    comparison = compare_identity({"厂家": "Fixture Pharma"}, source_text)
    assert comparison["matched"] == (["厂家"] if matched else [])
    assert comparison["missing"] == ([] if matched else ["厂家"])
    assert comparison["conflicting"] == []


@pytest.mark.parametrize(
    ("text", "expected", "state"),
    [
        ("Fixture 500 mg Capsules", {"通用名": "Fixture"}, "matched"),
        ("OtherFixture 500 mg Capsules", {"通用名": "Fixture"}, "missing"),
        ("The manufacturer is\nFixture Pharma", {"厂家": "Fixture Pharma"}, "matched"),
        ("The manufacturer is Fixture Pharma", {"厂家": "Fixture Pharma"}, "matched"),
        ("Manufacturer\nFixture Pharma International", {"厂家": "Fixture Pharma"}, "conflicting"),
        ("Marketing Authorisation Holder\nFixture Pharma", {"厂家": "Fixture Pharma"}, "missing"),
        ("Manufacturer\nOther Pharma\nContact Fixture Pharma", {"厂家": "Fixture Pharma"}, "conflicting"),
        ("【藥品名稱】測試錠\n【規格】１０ｍｇ\n【製造商】測試製藥",
         {"通用名": "測試錠", "规格": "10mg", "厂家": "測試製藥"}, "matched"),
    ],
)
def test_source_identity_handles_realistic_names_and_manufacturer_sentences(text, expected, state):
    from app.services.leaflets.leaflet_identity import compare_identity

    result = compare_identity(expected, text)
    assert result[state] == list(expected)
    assert sum(map(len, result.values())) == len(expected)


def test_official_linked_pdf_follows_one_explicit_same_host_leaflet(monkeypatch):
    landing = 'https://www.medicines.org.uk/emc/product/123/pil'
    pdf_url = 'https://www.medicines.org.uk/emc/files/pil.123.pdf'
    title = 'Fixture Tablets (previously known as OldFixture)'
    content = (f'<title>{title}</title><p>Product information is supplied in the linked patient leaflet.</p>'
               '<a data-evt="pilDownload" href="/emc/files/pil.123.pdf">Patient leaflet</a>').encode()
    calls = []

    def read(req, **_kwargs):
        calls.append(req.full_url)
        if req.full_url == landing:
            return FakeResponse(content, landing)
        assert req.full_url == pdf_url
        return FakeResponse(b'%PDF-fixture', pdf_url, 'application/pdf')

    monkeypatch.setattr(leaflet_source_reader._SAFE_OPENER, 'open', read)
    monkeypatch.setattr(leaflet_source_reader, '_extract_pdf', lambda _content: (
        'Fixture Tablets\nStrength: 10mg\nManufacturer: Fixture Pharma\n'
        '3. How to take Fixture\nFIXTURE_USAGE_NOT_MEDICAL_ADVICE', 'PDF'))
    source = leaflet_source_reader.read_allowlisted_source(landing)
    assert calls == [landing, pdf_url]
    assert source['url'] == pdf_url
    assert source['content_type'] == 'application/pdf'
    assert source['identity_title'] == title
    assert '用法用量' in leaflet_source_reader.extract_target_sections(source['text'])


def test_official_linked_pdf_title_alias_requires_explicit_former_name():
    from app.services.leaflets.leaflet_identity import compare_identity

    text = 'Fixture Tablets\n10 mg film-coated tablets\nManufacturer\nFixture Pharma'
    expected = {'通用名': 'OldFixture', '规格': '10mg', '厂家': 'Fixture Pharma'}
    matched = compare_identity(expected, text, 'Fixture Tablets (previously known as OldFixture)')
    assert matched['matched'] == list(expected)
    for title in ('OldFixture search results', 'Fixture Tablets (previously known as OtherOldFixture)'):
        result = compare_identity(expected, text, title)
        assert result['missing'] == ['通用名']
    wrong_pdf = text.replace('Fixture Tablets', 'OtherProduct Tablets')
    assert compare_identity(expected, wrong_pdf,
                            'Fixture Tablets (previously known as OldFixture)')['missing'] == ['通用名']


def test_linked_pdf_keeps_former_brand_but_requires_full_manufacturer_and_strength(monkeypatch):
    source = {
        'url': 'https://www.medicines.org.uk/emc/files/pil.123.pdf',
        'title': 'Fixture 10 mg Tablets (previously known as OldFixture)',
        'identity_title': 'Fixture 10 mg Tablets (previously known as OldFixture)',
        'content_type': 'application/pdf', 'content_hash': 'c' * 64,
        'text': ('Fixture 10 mg Tablets\nManufacturer\nFixture Pharma\n'
                 '3. How to take Fixture\nFIXTURE_USAGE_NOT_MEDICAL_ADVICE\n'
                 '4. Possible side effects\nFIXTURE_WARNING'),
    }
    monkeypatch.setattr(leaflet_service, 'read_allowlisted_source', lambda _url: source)
    monkeypatch.setattr(leaflet_service, 'summarize_target_sections',
                        lambda sections: {'用法用量': 'Fixture summary'} if sections else {})
    for manufacturer, strength, status in [
        ('Fixture Pharma', '10mg', 'partial'),
        ('Other Pharma', '10mg', 'conflict'),
        ('Fixture Pharma', '110mg', 'partial'),
    ]:
        preview = leaflet_service.preview_official_leaflet_source(LeafletSourcePreviewRequest(
            genericName='OldFixture', specification=strength, manufacturer=manufacturer,
            sourceUrl='https://www.medicines.org.uk/emc/product/123/pil',
        ), owner='fixture-owner')
        assert preview.identity_status == status
        assert preview.source_url == source['url']
        if manufacturer == 'Other Pharma':
            assert preview.conflicting_fields == ['厂家']
            assert preview.sections == {}
        elif strength == '110mg':
            assert '规格' in preview.missing_fields
        else:
            assert set(preview.matched_fields) == {'通用名', '规格', '厂家'}


def test_realistic_leaflet_usage_stops_before_side_effects_and_manufacturer():
    text = ('3. How to take Fixture\nFIXTURE_USAGE_NOT_MEDICAL_ADVICE\n'
            '4. Possible side effects\nFIXTURE_SIDE_EFFECT_SECTION\n'
            '5. How to store Fixture\nFIXTURE_STORAGE_SECTION\n'
            '6. Contents of the pack\nManufacturer\nFixture Pharma')
    sections = leaflet_source_reader.extract_target_sections(text)
    assert sections == {'用法用量': 'FIXTURE_USAGE_NOT_MEDICAL_ADVICE'}


def test_leaflet_usage_preserves_patient_group_subheadings():
    text, _ = leaflet_source_reader._extract_html(
        b'<h2>3. How to take Fixture</h2><p>FIXTURE_INTRO</p>'
        b'<h3>Adults</h3><p>FIXTURE_ADULT_INSTRUCTIONS</p>'
        b'<h3>Children</h3><p>FIXTURE_CHILD_INSTRUCTIONS</p>'
        b'<h2>4. Possible side effects</h2><p>FIXTURE_SIDE_EFFECTS</p>',
        'text/html',
    )
    usage = leaflet_source_reader.extract_target_sections(text)['用法用量']
    assert 'FIXTURE_ADULT_INSTRUCTIONS' in usage
    assert 'FIXTURE_CHILD_INSTRUCTIONS' in usage
    assert 'FIXTURE_SIDE_EFFECTS' not in usage


def test_source_reader_keeps_inline_usage_without_following_linked_pdf(monkeypatch):
    landing = 'https://www.medicines.org.uk/emc/product/123/pil'
    content = ('<title>Fixture leaflet</title><h2>3. How to take Fixture</h2>'
               '<p>FIXTURE_USAGE_NOT_MEDICAL_ADVICE and sufficient visible fixture information.</p>'
               '<a data-evt="pilDownload" href="/emc/files/pil.123.pdf">Leaflet</a>').encode()
    calls = []

    def read(req, **_kwargs):
        calls.append(req.full_url)
        return FakeResponse(content, landing)

    monkeypatch.setattr(leaflet_source_reader._SAFE_OPENER, 'open', read)
    source = leaflet_source_reader.read_allowlisted_source(landing)
    assert calls == [landing]
    assert source['url'] == landing
    assert '用法用量' in leaflet_source_reader.extract_target_sections(source['text'])


@pytest.mark.parametrize('href', [
    'https://evil.test/emc/files/pil.123.pdf',
    '//evil.test/emc/files/pil.123.pdf',
    '/emc/files/pil.123.pdf?redirect=evil',
])
def test_source_reader_does_not_follow_untrusted_leaflet_links(monkeypatch, href):
    landing = 'https://www.medicines.org.uk/emc/product/123/pil'
    content = (f'<p>{"Fixture product information " * 5}</p>'
               f'<a data-evt="pilDownload" href="{href}">Leaflet</a>').encode()
    calls = []

    def read(req, **_kwargs):
        calls.append(req.full_url)
        return FakeResponse(content, landing)

    monkeypatch.setattr(leaflet_source_reader._SAFE_OPENER, 'open', read)
    source = leaflet_source_reader.read_allowlisted_source(landing)
    assert calls == [landing]
    assert source['content_type'] == 'text/html'


@pytest.mark.parametrize(
    ("identity_text", "expected_status", "expected_matched", "expected_conflicting"),
    [
        ("药品名称：Fixture Tablets\n规格：10mg\n生产企业：Fixture Pharma",
         "partial", ["通用名", "厂家", "规格"], []),
        ("药品名称：Fixture Tablets\n规格：20mg\n生产企业：Fixture Pharma",
         "conflict", ["通用名", "厂家"], ["规格"]),
        ("药品名称：Fixture Tablets\n规格：10mg\n生产企业：Other Pharma",
         "conflict", ["通用名", "规格"], ["厂家"]),
        ("药品名称：Fixture Tablets\n规格：10mg\n上市许可持有人：Fixture Pharma",
         "partial", ["通用名", "规格"], []),
        ("Fixture Tablets\n110mg\n生产企业：Fixture Pharma",
         "partial", ["通用名", "厂家"], []),
    ],
)
def test_automatic_usage_api_checks_source_identity(
    monkeypatch, identity_text, expected_status, expected_matched, expected_conflicting
):
    from app.api import leaflets
    from app.schemas.models import UserProfile
    from app.services.auth.auth_service import get_current_user

    source_url = "https://www.panadol.com/fixture/leaflet"
    source_html = (
        "<html><head><title>Fixture source</title></head><body>"
        + "".join(f"<p>{line}</p>" for line in identity_text.splitlines())
        + "<h2>用法用量</h2><p>FIXTURE_SOURCE_USAGE</p></body></html>"
    ).encode()
    searches = []
    summaries = []

    def search(name, specification, manufacturer):
        searches.append((name, specification, manufacturer))
        return [(source_url, "Fixture source")]

    def summarize(sections):
        summaries.append(sections)
        assert "FIXTURE_SOURCE_USAGE" in sections["用法用量"]
        return {"用法用量": "Fixture summary, not medical instructions"}

    def unexpected_write(*_args, **_kwargs):
        pytest.fail("Automatic discovery and preview must not write a medicine or leaflet draft")

    monkeypatch.setattr(leaflet_service, "search_source_links", search)
    monkeypatch.setattr(leaflet_source_reader._SAFE_OPENER, "open",
                        lambda *_args, **_kwargs: FakeResponse(source_html, source_url))
    monkeypatch.setattr(leaflet_service, "summarize_target_sections", summarize)
    monkeypatch.setattr(leaflet_service, "SessionLocal", unexpected_write)
    app = FastAPI()
    app.include_router(leaflets.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id="usage-test-owner")
    with TestClient(app) as client:
        discovery = client.post("/api/leaflets/auto-discover", json={
            "generic_name": "Fixture Tablets", "specification": "10mg",
            "manufacturer": "Fixture Pharma",
        })
        assert discovery.status_code == 200
        assert searches == [("Fixture Tablets", "10mg", "Fixture Pharma")]
        assert discovery.json()["source_links"][0]["url"] == source_url
        preview = client.post("/api/leaflets/source-preview", json={
            "genericName": "Fixture Tablets", "specification": "10mg",
            "manufacturer": "Fixture Pharma", "sourceUrl": source_url,
        })
    assert preview.status_code == 200
    result = preview.json()
    assert result["identityStatus"] == expected_status
    assert result["matchedFields"] == expected_matched
    assert result["conflictingFields"] == expected_conflicting
    assert result["genericName"] == "Fixture Tablets"
    assert result["sourceUrl"] == source_url
    if expected_status == "conflict":
        assert result["sections"] == {}
        assert summaries == []
    else:
        assert result["sections"]["用法用量"] == "Fixture summary, not medical instructions"
        for field in ("厂家", "规格"):
            if field not in expected_matched:
                assert field in result["missingFields"]
