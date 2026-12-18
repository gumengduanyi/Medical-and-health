import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import session as db_session
from app.db.models import ReportORM
from app.schemas.models import MedicalRecord, MedicalRecordItem, RagSource
from app.services.ai import ai_data_tools
from app.services.platform import data_store
from app.services.ai import rag_service


def test_report_database_evidence_is_owner_scoped_and_carries_original_provenance(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'rag-evidence.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(data_store, "SessionLocal", factory)
    monkeypatch.setattr(ai_data_tools, "SessionLocal", factory)
    db_session.init_db()

    record = data_store.create_record(MedicalRecord(
        title="血液检查", date="2026-11-08", status="已确认", items=[
            MedicalRecordItem(
                label="空腹血糖", value="7.0", unit="mmol/L", reference="3.9-6.1", status="warning"
            ),
        ],
    ), owner_id="owner-a")
    data_store.create_record(MedicalRecord(
        title="另一用户报告", date="2026-11-08", status="已确认", items=[
            MedicalRecordItem(label="血糖", value="99", unit="mmol/L", reference="1-2"),
        ],
    ), owner_id="owner-b")
    with factory() as session:
        session.add(ReportORM(
            id="report-a", owner_id="owner-a", name="年度体检报告", category="体检报告",
            entry_time="2026-11-08", report_time="2026-11-07 09:30", remark="",
            images="[]", files="[]", stored_file="", output_dir="", record_id=record.id,
        ))
        session.commit()

    evidence = ai_data_tools.execute('query_my_reports', 'owner-a', '我的空腹血糖报告')
    results = json.loads(evidence.excerpt)['results']
    assert len(results) == 1
    assert evidence.source_type == 'report_metric'
    assert evidence.metadata['retrieval'] == 'database'
    assert results[0]['label'] == '空腹血糖' and results[0]['value'] == '7.0'
    assert results[0]['unit'] == 'mmol/L' and results[0]['reference'] == '3.9-6.1'
    assert results[0]['date'] == '2026-11-07'
    assert results[0]['report_id'] == 'report-a' and results[0]['record_id'] == record.id
    engine.dispose()


def test_only_cited_evidence_is_returned_and_invalid_ids_are_rejected():
    report_chunk = rag_service.RagChunk(
        id="metric-1", title="体检报告 · 空腹血糖", source_type="report_metric",
        content="报告结果 7.0 mmol/L，报告参考范围 3.9-6.1。",
        metadata={"report_id": "report-1", "record_date": "2026-11-07"},
    )
    web_source = RagSource(
        id="web-1", title="官方指南摘要", source_type="web", excerpt="网页摘要内容",
        metadata={"url": "https://example.gov.cn/guide", "trusted_domain": True},
    )
    packets = rag_service._prepare_evidence([report_chunk], {"metric-1": 5.0}, [web_source])

    sources = rag_service._bind_cited_sources("报告结果超出参考范围 [E1]。公开资料说明 [E2]。", packets)
    assert [source.metadata["citation_id"] for source in sources] == ["E1", "E2"]
    assert sources[0].metadata["report_id"] == "report-1"
    assert rag_service._bind_cited_sources("无法验证的结论 [E9]。", packets) is None
    assert rag_service._bind_cited_sources("没有引用的报告结论。", packets) is None


def test_personal_report_answer_returns_only_its_report_citation(monkeypatch):
    profile = rag_service.RagChunk(
        id="profile-a", title="个人档案", source_type="profile", content="姓名：测试",
        metadata={"profile_id": "profile-a"},
    )
    report = rag_service.RagChunk(
        id="record-a:item-1", title="年度体检报告 · 2026-11-07 · 空腹血糖", source_type="report_metric",
        content="已确认归档报告：年度体检报告；原报告日期：2026-11-07；检查指标：空腹血糖；OCR/人工确认结果：7.0mmol/L；报告识别的参考范围：3.9-6.1；OCR状态提示（非医学结论）：warning。",
        metadata={"profile_id": "profile-a", "report_id": "report-a", "record_id": "record-a", "record_date": "2026-11-07"},
    )
    knowledge = rag_service.RagChunk(
        id="public-knowledge", title="血糖一般知识", source_type="knowledge",
        content="血糖检查需要结合报告参考范围。", metadata={"tags": ["血糖"]},
    )
    captured = {}
    database_result = RagSource(
        id="database:query_my_reports", title=report.title, source_type="report_metric",
        excerpt=report.content, metadata={**report.metadata, "tool_name": "query_my_reports", "retrieval": "database"},
    )
    def read_database(tool, owner, query):
        assert tool == "query_my_reports" and owner == "owner-a"
        return database_result
    monkeypatch.setattr(rag_service.ai_data_tools, "execute", read_database)
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Personal question must not write vectors or embed private query")

    monkeypatch.setattr(rag_service, "build_corpus", lambda **_: [profile, report, knowledge])
    monkeypatch.setattr(rag_service.vector_service, "upsert_documents", forbidden)
    monkeypatch.setattr(rag_service.vector_service, "search", forbidden)
    monkeypatch.setattr(rag_service.reranker_service, "rerank", lambda _message, items, limit: items[:limit])
    monkeypatch.setattr(rag_service.web_search_service, "search", lambda _message: [])

    def generate(message, profile_chunk, evidence, history, context=None):
        captured.update(message=message, profile_chunk=profile_chunk, evidence=evidence)
        return "这份已确认报告中的空腹血糖为 7.0 mmol/L，报告参考范围是 3.9-6.1 [E1]。"

    monkeypatch.setattr(rag_service, "_call_local_chat", generate)
    monkeypatch.setattr(rag_service.settings, "local_llm_enabled", True)
    response = rag_service.generate_health_reply("我的空腹血糖报告值是多少？", owner_id="owner-a")

    assert "报告识别的参考范围：3.9-6.1" in captured["evidence"][0]["content"]
    assert response.content.endswith("[E1]。")
    assert len(response.sources) == 1
    assert response.sources[0].metadata["report_id"] == "report-a"
    assert response.sources[0].metadata["citation_id"] == "E1"


def test_uncited_statements_are_removed_while_cited_statements_survive(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            content = {"statements": [
                {"text": "未绑定来源的报告结论。", "evidence_ids": []},
                {"text": "有来源支持的指标事实。第二条同来源陈述。", "evidence_ids": ["E1"]},
            ]}
            return json.dumps({"message": {"content": json.dumps(content, ensure_ascii=False)}}).encode()

    monkeypatch.setattr(rag_service.llm_client.OPENER, "open", lambda *_args, **_kwargs: FakeResponse())
    source = RagSource(id="r1", title="报告来源", source_type="report_metric", excerpt="指标值",
                       metadata={"citation_id": "E1"})
    profile = rag_service.RagChunk(id="p", title="无个人资料", source_type="context", content="", metadata={})
    answer = rag_service._call_local_chat(
        "报告如何", profile, [{"citation_id": "E1", "source": source, "content": "指标值"}], []
    )

    assert answer == "有来源支持的指标事实 [E1]。\n第二条同来源陈述 [E1]。"
    assert "未绑定来源" not in answer
    assert len(rag_service._bind_cited_sources(answer, [{"citation_id": "E1", "source": source}])) == 1


def test_qwen_prompt_contains_history_and_web_search_excerpt(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return json.dumps({"message": {"content": json.dumps({
                "statements": [{"text": "根据摘要。", "evidence_ids": ["E1"]}]
            }, ensure_ascii=False)}}).encode()

    def fake_open(req, timeout):
        captured["payload"] = json.loads(req.data)
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(rag_service.llm_client.OPENER, "open", fake_open)
    source = RagSource(
        id="web-1", title="监管指南", source_type="web", excerpt="网页检索摘要：监测并记录指标。",
        metadata={"citation_id": "E1", "url": "https://example.gov.cn/guide", "trusted_domain": True},
    )
    profile = rag_service.RagChunk(
        id="profile", title="未使用个人档案", source_type="context", content="不提供个人资料。", metadata={}
    )
    result = rag_service._call_local_chat(
        "继续解释", profile, [{"citation_id": "E1", "source": source, "content": source.excerpt}],
        [{"role": "user", "content": "刚才说的指标怎么记录？"}],
    )

    assert result == "根据摘要 [E1]。"
    messages = captured["payload"]["messages"]
    assert messages[1] == {"role": "user", "content": "刚才说的指标怎么记录？"}
    assert "此前对话（按时间顺序）" in messages[2]["content"]
    assert "若最近对象是药品" in messages[2]["content"]
    assert "网页检索摘要：监测并记录指标。" in messages[2]["content"]
    assert "search_local_web" in messages[2]["content"]
    assert "[E1]" in messages[2]["content"]
