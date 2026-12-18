from app.schemas.models import RagSource
from app.services.ai import rag_service


def test_tool_plan_routes_medicine_follow_up_to_approved_leaflets_only():
    calls = rag_service._plan_read_only_tools(
        "它的使用说明是什么？",
        "阿司匹林有什么禁忌？它的使用说明是什么？",
        personal_context=False,
        owner_id="owner-a",
    )

    assert calls == ["search_public_knowledge", "search_medicine_leaflet_sources"]
    assert all(call in rag_service._READ_ONLY_TOOL_SOURCES or call == "search_local_web" for call in calls)
    assert len(calls) <= rag_service._READ_ONLY_TOOL_LIMIT


def test_medicine_lookup_reads_allowlisted_source_and_returns_brief_summary(monkeypatch):
    searched = {}
    monkeypatch.setattr(rag_service, "search_source_links", lambda name, specification="", manufacturer="": (
        searched.update(name=name, specification=specification, manufacturer=manufacturer)
        or [("https://www.nmpa.gov.cn/aspirin", "阿司匹林产品说明书来源")]
    ))
    monkeypatch.setattr(rag_service, "read_allowlisted_source", lambda _url: {
        "url": "https://www.nmpa.gov.cn/aspirin", "content_type": "application/pdf",
        "title": "说明书", "content_hash": "a" * 64,
        "text": "药品名称：阿司匹林\n规格：500mg\n生产厂家：Fixture Pharma\n用法用量\nTEST_SOURCE_TEXT_DO_NOT_RETURN 使用时遵循包装说明。",
    })
    monkeypatch.setattr(rag_service, "extract_target_sections", lambda _text: {
        "用法用量": "TEST_SOURCE_TEXT_DO_NOT_RETURN 阿司匹林用法用量。",
    })
    monkeypatch.setattr(rag_service, "summarize_target_sections", lambda _sections: {
        "用法用量": "按已核对的包装说明或医生指导使用。",
    })
    corpus = [rag_service.RagChunk(
        id="aspirin-kb", title="阿司匹林用药提醒", source_type="knowledge",
        content="阿司匹林用药提醒。", metadata={"tags": ["阿司匹林"]},
    )]

    _, sources = rag_service._run_read_only_tools(
        ["search_medicine_leaflet_sources"], "阿司匹林500mg有什么禁忌？厂家：Fixture Pharma", corpus, []
    )

    assert searched["name"] == "阿司匹林"
    assert searched["manufacturer"] == "Fixture Pharma"
    assert len(sources) == 1
    assert sources[0].source_type == "leaflet_summary"
    assert sources[0].metadata["tool_name"] == "search_medicine_leaflet_sources"
    assert sources[0].metadata["content_verified"] is True
    assert sources[0].metadata["summary_only"] is True
    assert "TEST_SOURCE_TEXT_DO_NOT_RETURN" not in sources[0].excerpt
    assert "按已核对的包装说明" in sources[0].excerpt


def test_medicine_lookup_falls_back_to_link_only_when_source_cannot_be_read(monkeypatch):
    monkeypatch.setattr(rag_service, "search_source_links", lambda *_args: [
        ("https://www.nmpa.gov.cn/aspirin", "阿司匹林说明书来源")
    ])
    monkeypatch.setattr(rag_service, "read_allowlisted_source", lambda _url: (_ for _ in ()).throw(ValueError("timeout")))
    corpus = [rag_service.RagChunk(
        id="aspirin-kb", title="阿司匹林用药提醒", source_type="knowledge",
        content="阿司匹林用药提醒。", metadata={"tags": ["阿司匹林"]},
    )]

    _, sources = rag_service._run_read_only_tools(
        ["search_medicine_leaflet_sources"], "阿司匹林500mg有什么禁忌？厂家：Fixture Pharma", corpus, []
    )

    assert len(sources) == 1
    assert sources[0].source_type == "leaflet_link"
    assert sources[0].metadata["content_verified"] is False
    assert sources[0].metadata['read_status'] == 'failed'


def test_medicine_use_dose_query_triggers_leaflet_source_tool():
    tools = rag_service._plan_read_only_tools(
        "Panadol 500mg 的用法用量是什么？",
        "Panadol 500mg 的用法用量是什么？",
        personal_context=False,
        owner_id="owner-a",
    )

    assert "search_medicine_leaflet_sources" in tools


def test_leaflet_tool_extracts_brand_and_specification_from_plain_question():
    name, specification = rag_service._extract_medicine_name(
        "Panadol 500mg 的说明书在哪里？", []
    )

    assert name == "Panadol"
    assert specification == "500mg"


def test_personal_search_is_only_planned_for_authenticated_personal_questions():
    no_owner = rag_service._plan_read_only_tools(
        "我的报告怎么样？", "我的报告怎么样？", personal_context=True, owner_id=None
    )
    authenticated = rag_service._plan_read_only_tools(
        "我的报告怎么样？", "我的报告怎么样？", personal_context=True, owner_id="owner-a"
    )

    assert "query_my_reports" not in no_owner
    assert "query_my_reports" in authenticated


def test_read_only_tool_dispatch_filters_private_chunks_from_public_search():
    corpus = [
        rag_service.RagChunk(
            id="knowledge-1", title="阿司匹林知识", source_type="knowledge",
            content="阿司匹林属于抗血小板药物。", metadata={"tags": ["阿司匹林"]},
        ),
        rag_service.RagChunk(
            id="report-1", title="个人阿司匹林报告", source_type="report_metric",
            content="个人报告包含阿司匹林记录。", metadata={"profile_id": "owner-a"},
        ),
        rag_service.RagChunk(
            id="leaflet-1", title="阿司匹林 - 用法用量", source_type="drug_leaflet",
            content="已审核说明书：请遵医嘱使用。", metadata={"review_status": "approved"},
        ),
    ]

    public_hits, web_sources = rag_service._run_read_only_tools(
        ["search_public_knowledge", "unknown_tool"], "阿司匹林", corpus, []
    )

    assert [item.id for item in public_hits] == ["knowledge-1"]
    assert public_hits[0].metadata["tool_name"] == "search_public_knowledge"
    assert web_sources == []


def test_local_web_tool_is_called_only_when_planned(monkeypatch):
    calls = []
    source = RagSource(id="web-1", title="网页来源", source_type="web", excerpt="摘要")
    monkeypatch.setattr(rag_service.web_search_service, "search", lambda query: calls.append(query) or [source])

    _, web_sources = rag_service._run_read_only_tools(
        ["search_local_web"], "阿司匹林 最新 官方说明书", [rag_service.RagChunk(
            id='aspirin-topic', title='Public medicine knowledge', source_type='knowledge',
            content='Public fixture', metadata={'tags': ['阿司匹林']})], []
    )
    _, no_web_sources = rag_service._run_read_only_tools(
        ["search_public_knowledge"], "阿司匹林", [], []
    )

    assert calls == ["阿司匹林 最新 官方说明书"]
    assert len(web_sources) == 1
    assert web_sources[0].metadata["tool_name"] == "search_local_web"
    assert no_web_sources == []
