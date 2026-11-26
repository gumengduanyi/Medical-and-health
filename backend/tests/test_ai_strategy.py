import json

import pytest
from sqlalchemy.exc import OperationalError

from app.schemas.models import RagSource
from app.services.ai import rag_service
from app.services.ai import vector_service


def forbidden(*args, **kwargs):
    raise AssertionError('This data path must not be called')


def db_medicine(maker='Fixture Pharma', strength='10mg', name='Fixture', approval=''):
    return {'name': name, 'specification': strength, 'manufacturer': maker, 'approval_number': approval}


def medicine_source(*rows):
    return RagSource(id='db-med', title='Current cabinet', source_type='medicine',
                     excerpt=json.dumps({'results': list(rows)}),
                     metadata={'tool_name': 'query_my_medicines', 'retrieval': 'database'})


@pytest.fixture
def chat(monkeypatch):
    captured = {}
    monkeypatch.setattr(rag_service.settings, 'local_llm_enabled', True)
    monkeypatch.setattr(rag_service.vector_service, 'upsert_documents', forbidden)
    def generate(message, profile, evidence, history, context=None):
        captured.update(message=message, profile=profile, evidence=evidence, history=history, context=context)
        return 'Fixture database fact [E1]' if evidence else 'Fixture response'
    monkeypatch.setattr(rag_service, '_call_local_chat', generate)
    return captured


def test_private_query_never_builds_corpus_embeds_or_searches_web(chat, monkeypatch):
    monkeypatch.setattr(rag_service, 'build_corpus', forbidden)
    monkeypatch.setattr(rag_service.vector_service, 'search', forbidden)
    monkeypatch.setattr(rag_service.web_search_service, 'search', forbidden)
    calls = []
    def read(tool, owner, query):
        calls.append((tool, owner, query))
        return RagSource(id='query', title='Exact result', source_type='report_metric',
                         excerpt='Fixture latest confirmed value', metadata={'retrieval': 'database'})
    monkeypatch.setattr(rag_service.ai_data_tools, 'execute', read)
    response = rag_service.generate_health_reply('我的最近一次血糖是多少', owner_id='authenticated',
                                                context={'profile_id': 'forged'})
    assert calls == [('query_my_reports', 'authenticated', '我的最近一次血糖是多少')]
    assert chat['evidence'][0]['content'] == 'Fixture latest confirmed value'
    assert 'profile_id' not in chat['context']
    assert response.sources[0].metadata['retrieval'] == 'database'


def test_database_failure_is_not_empty_result_or_old_vector_fallback(chat, monkeypatch):
    monkeypatch.setattr(rag_service.vector_service, 'search', forbidden)
    def unavailable(*args):
        raise OperationalError('fixture', {}, Exception('connection unavailable'))
    monkeypatch.setattr(rag_service.ai_data_tools, 'execute', unavailable)
    response = rag_service.generate_health_reply('我的报告是多少', owner_id='owner')
    assert '数据库当前不可用' in response.content and '未使用旧向量' in response.content
    assert response.sources == [] and chat == {}


def test_public_question_does_not_read_profile_or_embed_history(chat, monkeypatch):
    monkeypatch.setattr(rag_service.ai_data_tools, 'execute', forbidden)
    corpus = [rag_service.RagChunk('public', '高血压管理', 'knowledge', '高血压管理知识', {})]
    monkeypatch.setattr(rag_service, 'build_corpus', lambda: corpus)
    searches = []
    monkeypatch.setattr(rag_service.vector_service, 'search', lambda q, **kw: searches.append(q) or [])
    rag_service.generate_health_reply('高血压管理是什么', owner_id='owner', history=[
        {'role': 'user', 'content': '我的秘密病史和检查结果'},
    ])
    assert searches == ['高血压管理是什么']
    assert '秘密病史' not in chat['profile'].content


def test_vector_outage_uses_current_documents_and_exposes_degradation(chat, monkeypatch):
    corpus = [rag_service.RagChunk('public', '高血压管理', 'knowledge', '高血压管理知识', {})]
    monkeypatch.setattr(rag_service, 'build_corpus', lambda: corpus)
    def unavailable(*a, **k):
        raise RuntimeError('fixture vector failure')
    monkeypatch.setattr(rag_service.vector_service, 'search', unavailable)
    monkeypatch.setattr(rag_service.reranker_service, 'rerank', lambda query, candidates, limit: candidates)
    rag_service.generate_health_reply('高血压管理是什么', owner_id='owner')
    assert any('向量检索不可用' in packet['content'] for packet in chat['evidence'])


def test_rag_quality_log_uses_query_fingerprint_not_plaintext(chat, monkeypatch, caplog):
    import logging

    corpus = [rag_service.RagChunk('public', '高血压管理', 'knowledge', '高血压管理知识', {})]
    monkeypatch.setattr(rag_service, 'build_corpus', lambda: corpus)
    monkeypatch.setattr(rag_service.vector_service, 'search', lambda *_args, **_kwargs: [])
    monkeypatch.setattr(rag_service.reranker_service, 'rerank', lambda _query, candidates, limit: candidates[:limit])
    query = '高血压管理是什么 test-user-private-text'
    with caplog.at_level(logging.INFO, logger='app.services.ai.rag_service'):
        rag_service.generate_health_reply(query, owner_id='owner')
    assert 'RAG retrieval query=' in caplog.text
    assert 'test-user-private-text' not in caplog.text


def test_revoked_document_vector_and_payload_cannot_supply_evidence(monkeypatch):
    current = rag_service.RagChunk('current', '高血压管理', 'knowledge', 'Current approved content', {})
    hits = [vector_service.VectorHit('current', 'old', 'knowledge', 'STALE_CONTENT', .99, {}),
            vector_service.VectorHit('revoked', '高血压管理', 'drug_leaflet', 'REVOKED_CONTENT', .99, {})]
    monkeypatch.setattr(rag_service, '_filter_relevant_chunks', lambda q, chunks: chunks)
    results, _ = rag_service._run_read_only_tools(['search_public_knowledge'], '高血压管理', [current], hits)
    assert [item.content for item in results] == ['Current approved content']


def test_missing_maker_never_returns_leaflet_summary(monkeypatch):
    monkeypatch.setattr(rag_service, 'search_source_links', forbidden)
    results, sources = rag_service._run_read_only_tools(
        ['search_medicine_leaflet_sources'], 'Fixture 10mg 说明书', [], [])
    assert results == [] and sources[0].source_type == 'tool_status'
    assert '缺少' in sources[0].excerpt


def test_cabinet_identity_matches_approved_leaflet_before_web(monkeypatch):
    monkeypatch.setattr(rag_service, 'search_source_links', forbidden)
    leaf = rag_service.RagChunk('leaf', 'Fixture 用法', 'drug_leaflet', 'Approved fixture summary',
                               {'drug_name': 'Fixture', 'specification': '10mg',
                                'manufacturer': 'Fixture Pharma', 'review_status': 'approved'})
    results, _ = rag_service._run_read_only_tools(
        ['search_medicine_leaflet_sources'], '我的Fixture说明书', [leaf], [],
        [medicine_source(db_medicine())])
    assert results[0].id == 'leaf'
    assert results[0].metadata['identity_status'] == 'verified'
    assert results[0].content == 'Approved fixture summary'


def test_same_name_different_batch_identity_requires_selection(monkeypatch):
    monkeypatch.setattr(rag_service, 'search_source_links', forbidden)
    results, sources = rag_service._run_read_only_tools(
        ['search_medicine_leaflet_sources'], '我的Fixture说明书', [], [],
        [medicine_source(db_medicine(), db_medicine(strength='20mg'))])
    assert results == []
    assert any('多个同名' in source.excerpt for source in sources)


def test_saved_approval_number_is_also_checked_for_online_source(monkeypatch):
    monkeypatch.setattr(rag_service, 'search_source_links', lambda *args: [('https://www.panadol.com/fixture', 'Fixture')])
    monkeypatch.setattr(rag_service, 'read_allowlisted_source', lambda _: {
        'url': 'https://www.panadol.com/fixture', 'text': chr(10).join([
            '药品名称：Fixture', '规格：10mg', '生产厂家：Fixture Pharma', '批准文号：OTHER']),
    })
    monkeypatch.setattr(rag_service, 'summarize_target_sections', forbidden)
    _, sources = rag_service._run_read_only_tools(
        ['search_medicine_leaflet_sources'], '我的Fixture说明书', [], [],
        [medicine_source(db_medicine(approval='TEST'))])
    assert sources[-1].metadata['identity_status'] == 'conflict'
    assert sources[-1].metadata['conflicting_fields'] == ['批准文号']
    assert all(source.source_type != 'leaflet_summary' for source in sources)


def test_private_question_plans_no_general_web_and_cabinet_only_stays_local():
    calls = rag_service._plan_read_only_tools('我现在的药箱库存', '我现在的药箱库存', True, 'owner')
    assert calls == ['query_my_medicines']
    calls = rag_service._plan_read_only_tools('我的血糖和药箱报告，查官方指南',
                                            '我的血糖和药箱报告，查官方指南', True, 'owner')
    assert 'search_local_web' not in calls


def test_personal_suitability_question_is_not_a_public_web_query():
    question = '阿司匹林我能吃吗，查官方说明书'
    assert rag_service._is_personal_context_query(question, [])
    tools = rag_service._plan_read_only_tools(question, question, True, 'owner')
    assert 'search_local_web' not in tools
    assert not rag_service._is_personal_context_query('帮我解释一般高血压知识', [])
