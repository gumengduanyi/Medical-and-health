from app.schemas.models import LeafletDiscoverRequest
from app.services.leaflets.leaflet_service import (
    BaikeBrowser,
    BaikeReadResult,
    _match_baike_identity,
    _split_sections,
    _baike_candidate,
)


class FakeResponse:
    def __init__(self, status=200):
        self.status = status


class FakeLocator:
    def __init__(self, text):
        self.text = text

    def inner_text(self, timeout=0):
        return self.text


class FakePage:
    url = "https://baike.baidu.com/item/example"

    def __init__(self, text, title=""):
        self.text = text
        self.title_text = title
        self.closed = False

    def title(self):
        return self.title_text

    def locator(self, _selector):
        return FakeLocator(self.text)

    def content(self):
        return "<html></html>"

    def wait_for_timeout(self, _timeout):
        return None

    def close(self):
        self.closed = True


def test_split_sections_normalizes_target_headings():
    sections = _split_sections("一、作用与功效\n缓解症状\n用法用量：每日一次\n禁忌\n过敏者禁用")

    assert sections == [
        ("作用功效", "缓解症状"),
        ("用法用量", "每日一次"),
        ("禁忌", "过敏者禁用"),
    ]


def test_split_sections_maps_common_english_leaflet_headings():
    sections = _split_sections(
        "What this medicine is used for\nSymptom relief summary\n"
        "How to take\nFollow the approved label\n"
        "Do not take\nIf allergic to an ingredient"
    )

    assert sections == [
        ("作用功效", "Symptom relief summary"),
        ("用法用量", "Follow the approved label"),
        ("禁忌", "If allergic to an ingredient"),
    ]


def test_match_identity_reports_matches_and_mismatches():
    payload = LeafletDiscoverRequest(
        generic_name="阿托伐他汀钙片",
        manufacturer="甲制药厂",
        specification="20mg",
        approval_number="国药准字H123",
    )
    result = BaikeReadResult(
        text="阿托伐他汀钙片\n规格20mg",
        final_url="https://baike.baidu.com/item/test",
        status="ok",
        title="阿托伐他汀钙片_百度百科",
    )

    score, matched, mismatched = _match_baike_identity(payload, result)

    assert score == 0.5
    assert matched == ["通用名", "规格"]
    assert mismatched == ["厂家", "批准文号"]


def test_discover_preserves_browser_failure_status(monkeypatch):
    monkeypatch.setattr(
        "app.services.leaflets.leaflet_service._read_baike_page",
        lambda _: BaikeReadResult(
            text="",
            final_url="https://baike.baidu.com/item/example",
            status="not_found",
            reason="没有找到对应词条",
        ),
    )

    candidate = _baike_candidate(LeafletDiscoverRequest(generic_name="测试药品"))

    assert candidate.status == "not_found"
    assert candidate.reason == "没有找到对应词条"


def test_browser_read_stops_on_verification_without_retry(monkeypatch):
    browser = BaikeBrowser()
    page = FakePage("百度安全验证", "百度安全验证")

    result = browser._read_page(page, FakeResponse(403), 1, 0)

    assert result.status == "human_verification_required"
    assert result.http_status == 403

def test_search_filters_untrusted_urls_and_ranks_exact_name(monkeypatch):
    import io
    import json
    from app.services.leaflets import leaflet_search

    class SearchResponse(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            self.close()

    results = [
        {'title': '测试药胶囊_百度百科', 'url': 'https://baike.baidu.com/item/test-capsule/1'},
        {'title': '测试药_百度百科', 'url': 'https://baike.baidu.com/item/test/2'},
        {'title': '测试药_百度百科', 'url': 'https://baike.baidu.com.evil.test/item/test'},
        {'title': '测试药_百度百科', 'url': 'http://127.0.0.1/item/test'},
        {'title': '别的药_百度百科', 'url': 'https://baike.baidu.com/item/other/3'},
    ]
    monkeypatch.setattr(leaflet_search._LOCAL_OPENER, 'open', lambda *_args, **_kwargs: SearchResponse(json.dumps({'results': results}).encode()))
    assert leaflet_search.search_baike_items('测试药') == [
        ('https://baike.baidu.com/item/test/2', '测试药'),
        ('https://baike.baidu.com/item/test-capsule/1', '测试药胶囊'),
    ]
    assert not leaflet_search.baike_item_url('https://baike.baidu.com@evil.test/item/test')
    assert not leaflet_search.baike_item_url('https://baike.baidu.com:443/item/test')
    assert not leaflet_search.baike_item_url('https://baike.baidu.com/item/test?next=evil')


def test_discover_returns_no_candidate_when_allowlisted_source_links_are_missing(monkeypatch):
    from app.services.leaflets import leaflet_service

    monkeypatch.setattr(leaflet_service, 'search_source_links', lambda *_args: [])
    monkeypatch.setattr(
        leaflet_service,
        '_baike_candidate',
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError('百科回退已关闭')),
    )
    response = leaflet_service.discover_leaflet_candidates(
        LeafletDiscoverRequest(generic_name='测试药'), owner='owner'
    )

    assert response.candidates == []
    assert response.source_links == []


def test_discover_rejects_redirected_page(monkeypatch):
    import pytest
    from app.services.leaflets import leaflet_service
    monkeypatch.setattr(leaflet_service._BAIKE_BROWSER, 'read', lambda _: BaikeReadResult('测试药\n作用功效\n文本', 'https://evil.test/page', 'ok', b'html'))
    with pytest.raises(ValueError, match='非百度百科'):
        leaflet_service._baike_candidate(LeafletDiscoverRequest(generic_name='测试药'), page_url='https://baike.baidu.com/item/test/1')


def test_official_source_links_are_filtered_and_never_importable(monkeypatch):
    import io
    import json
    from app.services.leaflets import leaflet_search
    from app.services.leaflets import leaflet_service

    class SearchResponse(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            self.close()

    results = [
        {'title': 'Panadol 500 mg Soft Capsule', 'url': 'https://www.medicines.org.uk/emc/product/100367/pil'},
        {'title': 'Panadol 500mg Tablets', 'url': 'https://www.panadol.com/en-ie/adult-products/panadol-500-mg-film-coated-tablets/'},
        {'title': 'Panadol 500mg', 'url': 'https://www.panadol.com.evil.test/panadol-500mg'},
        {'title': 'Panadol Migraine', 'url': 'https://www.panadol.com/en-ie/panadol-migraine/'},
    ]
    monkeypatch.setattr(leaflet_search._LOCAL_OPENER, 'open', lambda *_a, **_k: SearchResponse(json.dumps({'results': results}).encode()))
    links = leaflet_search.search_source_links('Panadol', '500mg')
    assert len(links) == 2
    assert all('migraine' not in url.lower() and 'evil.test' not in url for url, _ in links)
    monkeypatch.setattr(
        leaflet_service,
        '_baike_candidate',
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError('百科回退已关闭')),
    )
    response = leaflet_service.discover_leaflet_candidates(LeafletDiscoverRequest(generic_name='Panadol', specification='500mg'))
    assert len(response.source_links) == 2
    assert response.candidates == []


def test_source_search_uses_manufacturer_with_name_and_strength(monkeypatch):
    import io
    import json
    from urllib.parse import parse_qs, urlsplit
    from app.services.leaflets import leaflet_search
    from app.services.leaflets import leaflet_service

    requests = []

    def search(request, **kwargs):
        requests.append(request.full_url)
        return io.BytesIO(json.dumps({'results': [{
            'title': 'Example Tablets 10mg',
            'url': 'https://www.medicines.org.uk/example/10mg/pil',
        }]}).encode())

    monkeypatch.setattr(leaflet_search._LOCAL_OPENER, 'open', search)
    response = leaflet_service.discover_leaflet_candidates(LeafletDiscoverRequest(
        generic_name='Example Tablets', specification='10mg', manufacturer='Example Pharma'), owner='owner')
    query = parse_qs(urlsplit(requests[0]).query)['q'][0]
    assert query == 'Example Tablets 10mg Example Pharma patient information leaflet'
    assert len(response.source_links) == 1
    assert response.candidates == []
    # Manufacturer keywords guide discovery; the page itself still needs identity verification.
    assert leaflet_search.search_source_links('Example Tablets', '10mg')
    assert parse_qs(urlsplit(requests[1]).query)['q'][0] == 'Example Tablets 10mg patient information leaflet'


def test_source_search_retries_official_site_when_full_identity_finds_nothing(monkeypatch):
    import io
    import json
    from urllib.parse import parse_qs, urlsplit
    from app.services.leaflets import leaflet_search

    queries = []

    def search(req, **_kwargs):
        query = parse_qs(urlsplit(req.full_url).query)['q'][0]
        queries.append(query)
        results = [] if len(queries) == 1 else [
            {'title': 'Fixture Patient Information Leaflet',
             'url': 'https://www.medicines.org.uk/emc/medicine/12345'},
            {'title': 'Fixture search', 'url': 'https://www.medicines.org.uk/emc/search?q=Fixture'},
            {'title': 'Fixture Patient Information Leaflet', 'url': 'https://evil.test/fixture/pil'},
        ]
        return io.BytesIO(json.dumps({'results': results}).encode())

    monkeypatch.setattr(leaflet_search._LOCAL_OPENER, 'open', search)
    links = leaflet_search.search_source_links('Fixture', '10mg', 'Fixture Pharma')
    assert links == [('https://www.medicines.org.uk/emc/medicine/12345', 'Fixture Patient Information Leaflet')]
    assert len(queries) == 2
    assert 'Fixture Pharma' in queries[0]
    assert 'site:medicines.org.uk' in queries[1]
    assert 'Fixture Pharma' not in queries[1]


def test_source_search_uses_chinese_official_fallback_and_bounds_failures(monkeypatch):
    import io
    import json
    from urllib.parse import parse_qs, urlsplit
    from app.services.leaflets import leaflet_search

    queries = []

    def search(req, **_kwargs):
        queries.append(parse_qs(urlsplit(req.full_url).query)['q'][0])
        if len(queries) == 1:
            raise TimeoutError('search timed out')
        return io.BytesIO(json.dumps({'results': []}).encode())

    monkeypatch.setattr(leaflet_search._LOCAL_OPENER, 'open', search)
    assert leaflet_search.search_source_links('测试片', '10mg', '测试厂') == []
    assert len(queries) == 2
    assert 'site:nmpa.gov.cn' in queries[1]
