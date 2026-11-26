from datetime import date
import json

import pytest
from pydantic import ValidationError

from app.schemas.ai import QueryPlan, QueryArguments, ToolCall
from app.schemas.models import ChatResponse, RagSource
from app.services.ai import ai_data_tools
from app.services.ai import ai_facts
from app.services.ai import ai_orchestrator
from app.services.ai import ai_planner
from app.services.ai import ai_sessions
from app.services.health import symptom_service


def forbidden(*args, **kwargs):
    raise AssertionError('This workflow must not call this data path')


def test_symptom_consult_does_not_need_profile_vectors_or_model(monkeypatch):
    monkeypatch.setattr(ai_data_tools, 'execute', forbidden)
    result = ai_orchestrator.reply('我现在有点感冒，应该怎么办？', owner_id='symptom-owner', document_reply=forbidden)
    assert result.intent == 'symptom_consult'
    assert '休息' in result.content and '不能确定' in result.content
    assert len(result.questions) <= 3
    assert result.session_id and result.sources
    assert all(source.metadata['clinical_review'] == 'not_independently_reviewed' for source in result.sources)
    assert not any(word in result.content for word in ('每天吃', '确诊', '推荐服用'))


@pytest.mark.parametrize('text,state', [
    ('没有胸痛，只是鼻塞', 'denied'),
    ('我以前胸痛，现在鼻塞', 'historical'),
    ('什么是胸痛', 'hypothetical'),
    ('如果胸痛怎么办', 'hypothetical'),
    ('现在胸痛喘不过气', 'present'),
    ('不确定是不是胸痛', 'uncertain'),
    ('我胸痛已经好了', 'resolved'),
    ('不是没有胸痛', 'uncertain'),
])
def test_safety_states_distinguish_denial_history_and_current(text, state):
    assert symptom_service.safety_states(text)['胸痛'] == state


def test_grouped_denials_do_not_become_present_symptoms():
    assert symptom_service.safety_states('没有胸痛和呼吸困难') == {'胸痛': 'denied', '呼吸困难': 'denied'}
    result, _ = symptom_service.respond('没有胸痛，只是鼻塞')
    assert result.status != 'unavailable' and not result.requires_clinician
    assert '立即联系当地急救' not in result.content


def test_red_flags_precede_models_and_queries():
    result = ai_orchestrator.reply('我现在胸痛喘不过气', owner_id='red-flag', document_reply=forbidden)
    assert result.requires_clinician
    assert result.cards[0].kind == 'warning'
    assert '120' in result.content
    assert result.questions == []


def test_short_current_red_flag_is_not_misread_as_hypothetical():
    assert symptom_service.safety_states('胸痛怎么办')['胸痛'] == 'present'
    assert symptom_service.safety_states('没有明显的胸痛')['胸痛'] == 'denied'
    answer = ai_orchestrator.reply('胸痛怎么办', owner_id='short-red-flag', document_reply=forbidden)
    assert answer.requires_clinician and answer.cards[0].kind == 'warning'


def test_symptom_followup_updates_only_session_facts_and_subject_resets():
    first = ai_orchestrator.reply('我感冒了', owner_id='follow-up')
    second = ai_orchestrator.reply('本人30岁，2天，37.5度，目前没有这些症状', owner_id='follow-up',
                                   context={'session_id': first.session_id}, document_reply=forbidden)
    _, state = ai_sessions.load('follow-up', second.session_id)
    assert state['symptom']['age'] == 30 and state['symptom']['temperature'] == '37.5'
    assert state['symptom']['duration'] == '2天'
    assert all(question.id != 'subject_age' for question in second.questions)
    third = ai_orchestrator.reply('换个人，孩子咳嗽', owner_id='follow-up', context={'session_id': first.session_id})
    _, state = ai_sessions.load('follow-up', third.session_id)
    assert 'age' not in state['symptom']
    assert state['symptom']['subject'] == 'child' and third.requires_clinician


def test_topic_change_does_not_reuse_symptom_state():
    first = ai_orchestrator.reply('我感冒了', owner_id='topic-owner')
    result = ai_orchestrator.reply('什么是健康知识', owner_id='topic-owner',
                                   context={'session_id': first.session_id},
                                   document_reply=lambda *a, **k: ChatResponse(content='Public fixture'))
    assert result.content == 'Public fixture' and result.intent == 'public_knowledge'
    _, state = ai_sessions.load('topic-owner', result.session_id)
    assert state == {}


def test_non_respiratory_questions_do_not_get_cold_care():
    result = ai_orchestrator.reply('我现在肚子痛', owner_id='other-symptoms', document_reply=forbidden)
    assert '首版只覆盖' in result.content
    assert '生理盐水' not in result.content and result.questions


def test_session_owner_ttl_and_clear(monkeypatch, member_api_db):
    from sqlalchemy.orm import sessionmaker
    from app.db import session as db_session
    monkeypatch.setattr(db_session, 'SessionLocal', sessionmaker(bind=member_api_db, expire_on_commit=False))
    from datetime import datetime, timedelta
    clock = [datetime(2026, 1, 1)]
    monkeypatch.setattr(ai_sessions, '_now', lambda: clock[0])
    sid, _ = ai_sessions.load('owner-a')
    ai_sessions.save('owner-a', sid, {'intent': 'symptom_consult', 'symptom': {'age': 30}})
    with pytest.raises(PermissionError):
        ai_sessions.load('owner-b', sid)
    with pytest.raises(PermissionError):
        ai_sessions.delete('owner-b', sid)
    clock[0] += timedelta(seconds=ai_sessions.TTL_SECONDS + 1)
    new, state = ai_sessions.load('owner-a', sid)
    assert new != sid and state == {}
    ai_sessions.delete('owner-a', new)
    assert ai_sessions.load('owner-a', new)[0] != new


def test_session_state_is_shared_across_processes_and_scopes(tmp_path, monkeypatch):
    import json
    import os
    import subprocess
    import sys
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import session as db_session
    from app.db import models

    url = 'sqlite:///' + str(tmp_path / 'sessions.db')
    engine = create_engine(url)
    db_session.Base.metadata.create_all(engine)
    monkeypatch.setattr(db_session, 'SessionLocal', sessionmaker(bind=engine, expire_on_commit=False))
    sid, _ = ai_sessions.load('owner:member-a')
    ai_sessions.save('owner:member-a', sid, {'intent': 'symptom_consult', 'symptom': {'age': 30}})
    code = (
        "import json,sys; from app.services.ai import ai_sessions; "
        "sid,state=ai_sessions.load('owner:member-a',sys.argv[1]); "
        "state['symptom']['age']=31; ai_sessions.save('owner:member-a',sid,state); "
        "print(json.dumps(state))"
    )
    env = {**os.environ, 'DATABASE_URL': url}
    result = subprocess.run([sys.executable, '-c', code, sid], env=env, check=True, capture_output=True, text=True)
    assert json.loads(result.stdout)['symptom']['age'] == 31
    assert ai_sessions.load('owner:member-a', sid)[1]['symptom']['age'] == 31
    with pytest.raises(PermissionError):
        ai_sessions.load('owner:member-b', sid)
    engine.dispose()


def test_schema_rejects_free_sql_ownership_and_tool_injection():
    for value in ({'owner_id': 'other'}, {'sql': 'SELECT * FROM users'}, {'url': 'http://127.0.0.1'}):
        with pytest.raises(ValidationError):
            QueryArguments.model_validate(value)
    with pytest.raises(ValidationError):
        ToolCall(name='execute_sql')
    with pytest.raises(ValidationError):
        QueryArguments(date_from='2026-11-12', date_to='2026-11-01')


def test_plan_rejects_unrequested_fields_and_fabricated_dates():
    for plan in [
        QueryPlan(intent='personal_query', calls=[ToolCall(name='get_my_profile')]),
        QueryPlan(intent='personal_query', calls=[ToolCall(name='get_my_profile', arguments=QueryArguments(fields=['allergy']))]),
        QueryPlan(intent='personal_query', calls=[ToolCall(name='query_my_reports', arguments=QueryArguments(metric='NOT_REQUESTED'))]),
        QueryPlan(intent='personal_query', calls=[ToolCall(name='search_local_web')]),
        QueryPlan(intent='personal_query', calls=[ToolCall(name='query_my_reports', arguments=QueryArguments(date_from=date(2026, 1, 1)))]),
    ]:
        with pytest.raises(ValueError):
            ai_planner.validate_personal_plan(plan, '我的年龄')


def test_budget_enforces_tool_and_round_limits():
    budget = ai_planner.Budget()
    for _ in range(6):
        budget.consume()
    with pytest.raises(ValueError):
        budget.consume()
    budget.rounds = 2
    with pytest.raises(ValueError):
        ai_planner.parse_plan('query', budget)
    budget.deadline = 0
    with pytest.raises(TimeoutError):
        budget.remaining()


def test_parallel_reads_preserve_member_budget_and_plan_order(monkeypatch):
    from threading import Barrier
    from app.db.member_scope import CURRENT_MEMBER, MemberScope

    barrier = Barrier(2)
    budget = ai_planner.Budget()
    scope = MemberScope('owner', 'child')
    def execute(call, owner):
        assert owner == 'owner'
        assert CURRENT_MEMBER.get() == scope
        assert ai_planner.CURRENT_BUDGET.get() is budget
        barrier.wait(timeout=5)
        return call.name
    monkeypatch.setattr(ai_data_tools, 'execute_call', execute)
    member_token = CURRENT_MEMBER.set(scope)
    budget_token = ai_planner.CURRENT_BUDGET.set(budget)
    try:
        result = ai_orchestrator._execute_calls([
            ToolCall(name='get_my_profile'), ToolCall(name='query_my_medicines')
        ], 'owner')
        assert result == ['get_my_profile', 'query_my_medicines']
    finally:
        ai_planner.CURRENT_BUDGET.reset(budget_token)
        CURRENT_MEMBER.reset(member_token)


def test_parallel_read_failure_does_not_return_success_shaped_partial_data(monkeypatch):
    def execute(call, owner):
        if call.name == 'get_my_profile':
            raise PermissionError('unavailable member')
        return 'other result'
    monkeypatch.setattr(ai_data_tools, 'execute_call', execute)
    with pytest.raises(PermissionError, match='unavailable member'):
        ai_orchestrator._execute_calls([
            ToolCall(name='get_my_profile'), ToolCall(name='query_my_medicines')
        ], 'owner')


def test_exact_query_works_without_model_and_preserves_facts(monkeypatch):
    monkeypatch.setattr(ai_planner, 'parse_plan', forbidden)
    calls = []
    def execute(call, owner):
        calls.append((call, owner))
        return RagSource(id='fixture', title='Original report', source_type='report_metric',
                         excerpt=json.dumps({'status': 'ready', 'results': [
                             {'label': '空腹血糖', 'value': '5.1', 'unit': 'mmol/L', 'reference': '3.9-6.1',
                              'date': '2026-11-01', 'record_id': 'fixture'}]}), metadata={'retrieval': 'database'})
    monkeypatch.setattr(ai_data_tools, 'execute_call', execute)
    result = ai_orchestrator.reply('我的最新空腹血糖是多少', owner_id='owner', document_reply=forbidden)
    assert calls[0][1] == 'owner' and calls[0][0].arguments.metric == '空腹血糖'
    assert '5.1 mmol/L' in result.content and '2026-11-01' in result.content
    assert result.cards[0].kind == 'fact'
    follow = ai_orchestrator.reply('历史呢', owner_id='owner', context={'session_id': result.session_id})
    assert calls[-1][0].arguments.selection == 'history'
    assert follow.status == 'ready'


def test_numeric_validation_does_not_accept_wrong_unit_or_uncited_numbers():
    evidence = [{'citation_id': 'E1', 'content': '2026-11-01 glucose 5.1 mmol/L'}]
    assert ai_facts.numeric_claims_supported('5.1 mmol/L [E1]', evidence)
    assert not ai_facts.numeric_claims_supported('51 mmol/L [E1]', evidence)
    assert not ai_facts.numeric_claims_supported('5.1 mg/dL [E1]', evidence)
    assert not ai_facts.numeric_claims_supported('5.1 mmol/L', evidence)
    assert ai_facts.numeric_claims_supported('5.1 mmol/L，参考范围 3.9-6.1 [E1]',
                                            [{'citation_id': 'E1', 'content': '5.1mmol/L; reference 3.9-6.1'}])
    assert not ai_facts.numeric_claims_supported('-5.1 mmol/L [E1]', evidence)
    assert not ai_facts.numeric_claims_supported('2026-01-11 [E1]', evidence)


def test_semantic_plan_cannot_change_authenticated_account(monkeypatch):
    plan = QueryPlan(intent='personal_query', calls=[ToolCall(name='get_my_profile', arguments=QueryArguments(fields=['age']))])
    monkeypatch.setattr(ai_data_tools, 'plan_tools', lambda *a, **k: [])
    monkeypatch.setattr(ai_planner, 'parse_plan', lambda *a: plan)
    owners = []
    def read(call, owner):
        owners.append(owner)
        return RagSource(id='p', title='Age', source_type='profile', excerpt='{"fields":{"age":30}}')
    monkeypatch.setattr(ai_data_tools, 'execute_call', read)
    result = ai_orchestrator.reply('我的年龄', owner_id='authenticated', context={'profile_id': 'forged'})
    assert owners == ['authenticated'] and '30' in result.content


def test_general_medicine_knowledge_does_not_require_maker():
    captured = {}
    def document(message, **kwargs):
        captured.update(kwargs)
        return ChatResponse(content='General fixture knowledge')
    result = ai_orchestrator.reply('阿司匹林有什么作用', owner_id='owner', document_reply=document)
    assert result.content == 'General fixture knowledge'
    assert captured['context']['_general_medicine_knowledge'] is True


def test_no_personal_drug_recommendations():
    result = ai_orchestrator.reply('推荐一种药', owner_id='owner', document_reply=forbidden)
    assert result.status == 'needs_clarification'
    assert '不自动推荐' in result.content


def test_uncertain_red_flag_without_cold_does_not_wait_for_questionnaire():
    result = ai_orchestrator.reply('不确定是不是呼吸困难', owner_id='uncertain', document_reply=forbidden)
    assert result.requires_clinician
    assert '立即联系急救' in result.content


def test_denied_chest_pain_does_not_negate_separate_breathing_difficulty():
    flags = symptom_service.safety_states('没有胸痛现在呼吸困难')
    assert flags['胸痛'] == 'denied'
    assert flags['呼吸困难'] == 'present'


def test_known_child_is_not_treated_as_adult_on_self_reference():
    result, facts = symptom_service.respond('我10岁，感冒了')
    assert facts['subject'] == 'child' and result.requires_clinician


def test_structured_parser_uses_json_schema_and_bounded_timeout(monkeypatch):
    seen = {}
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self):
            return json.dumps({'message': {'content': json.dumps({
                'intent': 'personal_query', 'calls': [{'name': 'get_my_profile', 'arguments': {'fields': ['age']}}]})}}).encode()
    def open_request(req, timeout):
        seen.update(payload=json.loads(req.data), timeout=timeout)
        return Response()
    monkeypatch.setattr(ai_planner.llm_client.OPENER, 'open', open_request)
    budget = ai_planner.Budget()
    plan = ai_planner.parse_plan('我的年龄', budget)
    assert plan.calls[0].arguments.fields == ['age']
    assert seen['payload']['format']['additionalProperties'] is False
    assert 0 < seen['timeout'] <= 20 and budget.rounds == 1


def test_session_delete_endpoint_is_authenticated_and_owner_bound(member_api_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker
    from app.db import session as db_session
    from app.api import ai
    from app.schemas.models import UserProfile
    from app.services.auth.auth_service import get_current_user
    monkeypatch.setattr(db_session, 'SessionLocal', sessionmaker(bind=member_api_db, expire_on_commit=False))
    app = FastAPI()
    app.include_router(ai.router, prefix='/api')
    from app.db.member_scope import self_member_id
    sid, _ = ai_sessions.load('session-owner:' + self_member_id('session-owner'))
    client = TestClient(app)
    assert client.delete('/api/ai/sessions/' + sid).status_code == 401
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id='other-owner')
    assert client.delete('/api/ai/sessions/' + sid).status_code == 404
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id='session-owner')
    assert client.delete('/api/ai/sessions/' + sid).status_code == 204
    assert ai_sessions.load('session-owner:' + self_member_id('session-owner'), sid)[0] != sid


def test_switching_to_child_discards_adult_age_and_denials():
    first = ai_orchestrator.reply('我30岁，鼻塞2天，37度，没有胸痛和呼吸困难', owner_id='subject-switch')
    second = ai_orchestrator.reply('孩子也咳嗽了', owner_id='subject-switch', context={'session_id': first.session_id})
    _, state = ai_sessions.load('subject-switch', second.session_id)
    assert state['symptom']['subject'] == 'child'
    assert 'age' not in state['symptom']
    assert not state['symptom']['flags']
    assert any(question.id == 'subject_age' for question in second.questions)


def test_general_cold_medicine_knowledge_is_not_an_acute_consult():
    answer = ai_orchestrator.reply('感冒药有什么作用', owner_id='knowledge-only',
        document_reply=lambda *args, **kwargs: ChatResponse(content='General knowledge fixture'))
    assert answer.content == 'General knowledge fixture'
    assert answer.intent == 'medicine_knowledge'


def test_two_measurement_followup_uses_the_selected_metric(monkeypatch):
    seen = []
    def execute(call, owner):
        seen.append(call.model_copy(deep=True))
        return RagSource(id='metric', title='Fixture metric', source_type='report_metric',
                         excerpt='{"status":"empty","results":[]}')
    monkeypatch.setattr(ai_data_tools, 'execute_call', execute)
    first = ai_orchestrator.reply('我的最近一次空腹血糖是多少', owner_id='compare-owner')
    ai_orchestrator.reply('这两次指标变化多少', owner_id='compare-owner', context={'session_id': first.session_id})
    assert seen[-1].name == 'analyze_my_metric_trend'
    assert seen[-1].arguments.last_n == 2
    assert seen[-1].arguments.metric == '空腹血糖'


def test_numeric_evidence_rejects_swapped_metric_values():
    payload = {'results': [
        {'label': '空腹血糖', 'value': '5.1', 'unit': 'mmol/L', 'date': '2026-11-01'},
        {'label': '总胆固醇', 'value': '4.2', 'unit': 'mmol/L', 'date': '2026-11-02'},
    ]}
    evidence = [{'citation_id': 'E1', 'content': json.dumps(payload, ensure_ascii=False)}]
    assert ai_facts.numeric_claims_supported('空腹血糖 5.1 mmol/L [E1]', evidence)
    assert not ai_facts.numeric_claims_supported('空腹血糖 4.2 mmol/L [E1]', evidence)
    assert not ai_facts.numeric_claims_supported('2026-11-02 空腹血糖 5.1 mmol/L [E1]', evidence)


def test_unavailable_explanation_preserves_original_database_card(monkeypatch):
    from app.services.ai import rag_service
    def execute(call, owner):
        return RagSource(id='data', title='Original report', source_type='report_metric',
                         excerpt=json.dumps({'status': 'ready', 'results': [
                             {'label': '空腹血糖', 'value': '5.1', 'unit': 'mmol/L',
                              'reference': '3.9-6.1', 'date': '2026-11-01'}]}))
    monkeypatch.setattr(ai_data_tools, 'execute_call', execute)
    monkeypatch.setattr(rag_service, '_call_local_chat', lambda *a, **k: '空腹血糖是 51 mg/dL [E1]')
    result = ai_orchestrator.reply('解释我的最新空腹血糖', owner_id='explanation-owner')
    assert result.status == 'limited'
    assert '5.1 mmol/L' in result.cards[0].text
    assert '51 mg/dL' not in result.content
    assert result.cards[-1].kind == 'status'


def test_personal_unsupported_filters_never_execute_database_tools(monkeypatch):
    monkeypatch.setattr(ai_data_tools, 'execute_call', forbidden)
    monkeypatch.setattr(ai_data_tools, 'execute', forbidden)
    result = ai_orchestrator.reply('查询我的血糖大于7的报告', owner_id='filter-owner')
    assert result.status == 'needs_clarification'
    assert '不会忽略' in result.content


def test_infant_fever_routes_to_immediate_professional_evaluation():
    result = ai_orchestrator.reply('宝宝2个月大，发热38度', owner_id='infant-owner', document_reply=forbidden)
    assert result.requires_clinician
    assert result.cards[0].kind == 'warning'
    assert result.sources[0].metadata['citation_id'] == 'E3'
    assert '自行配药' in result.content


def test_expired_or_foreign_query_session_never_restores_old_objects(monkeypatch):
    first = ai_orchestrator.reply('我现在感冒了', owner_id='owner-a-session')
    foreign = ai_orchestrator.reply('我30岁', owner_id='owner-b-session',
        context={'session_id': first.session_id}, document_reply=forbidden)
    assert foreign.status == 'unavailable'
    assert '不属于' in foreign.content


def test_current_special_risk_answer_stays_in_symptom_intake():
    first = ai_orchestrator.reply('我30岁感冒了，2天，没有胸痛和呼吸困难，尚未测量', owner_id='risk-followup')
    second = ai_orchestrator.reply('我有糖尿病', owner_id='risk-followup', context={'session_id': first.session_id}, document_reply=forbidden)
    assert second.intent == 'symptom_consult' and second.requires_clinician
    assert '尽早联系医务人员' in second.content


def test_public_topic_is_not_mislabelled_as_medicine_knowledge():
    answer = ai_orchestrator.reply('高血压是什么', owner_id='public-topic',
        document_reply=lambda *args, **kwargs: ChatResponse(content='Public fixture'))
    assert answer.intent == 'public_knowledge'


def test_source_search_only_receives_sanitized_public_topic(monkeypatch):
    from app.services.ai import rag_service
    queries = []
    monkeypatch.setattr(rag_service.web_search_service, 'search', lambda q: queries.append(q) or [])
    _, sources = rag_service._run_read_only_tools(['search_local_web'],
        '姓名：某某，电话：123456789，高血压最新指南', [], [])
    assert queries == ['高血压 最新 官方指南']
    assert sources[-1].source_type == 'tool_status'


def test_planner_rejects_omitted_date_and_dropped_metric():
    missing_date = QueryPlan(intent='personal_query', calls=[ToolCall(name='query_my_reports', arguments=QueryArguments(metric='血糖'))])
    with pytest.raises(ValueError, match='date window'):
        ai_planner.validate_personal_plan(missing_date, '我的2026-11-01血糖报告')
    missing_metric = QueryPlan(intent='personal_query', calls=[ToolCall(name='query_my_reports')])
    with pytest.raises(ValueError, match='metric'):
        ai_planner.validate_personal_plan(missing_metric, '我的空腹血糖报告')


def test_invalid_model_output_fails_without_tools(monkeypatch):
    def invalid(*args):
        raise ValueError('Fixture invalid structured plan')
    monkeypatch.setattr(ai_planner, 'parse_plan', invalid)
    monkeypatch.setattr(ai_data_tools, 'execute_call', forbidden)
    answer = ai_orchestrator.reply('帮我看看我记录里的那一项', owner_id='bad-plan')
    assert answer.status == 'needs_clarification' and answer.sources == []


def test_personal_dose_is_only_rendered_when_present_in_tool_result():
    row = {'medicine_id': 'm', 'name': 'Fixture', 'specification': '10mg', 'manufacturer': 'Fixture Pharma',
           'stock': 1, 'stock_unit': '片', 'expire': '', 'personal_dose': 'User-recorded directions'}
    source = RagSource(id='medicine', title='Fixture', source_type='medicine',
                       excerpt=json.dumps({'results': [row]}))
    assert 'User-recorded directions' in ai_facts.render([source]).content
    assert '非 AI 新处方' in ai_facts.render([source]).content
    del row['personal_dose']
    source.excerpt = json.dumps({'results': [row]})
    assert '个人用法' not in ai_facts.render([source]).content


def test_typed_personal_dose_requires_explicit_request():
    call = ToolCall(name='query_my_medicines', arguments=QueryArguments(
        medicine_id='med-fixture', include_personal_dose=True))
    with pytest.raises(ValueError, match='directions were not requested'):
        ai_planner.validate_personal_plan(QueryPlan(intent='personal_query', calls=[call]),
                                          '我的药箱库存；批次ID：med-fixture')
    plan = ai_planner.deterministic_plan('我的个人用法；批次ID：med-fixture', ['query_my_medicines'])
    assert plan.calls[0].arguments.include_personal_dose is True
    ai_planner.validate_personal_plan(plan, '我的个人用法；批次ID：med-fixture')


def test_symptom_updates_do_not_keep_denied_cough_as_current():
    first, facts = symptom_service.respond('我鼻塞，咳嗽')
    second, facts = symptom_service.respond('已经不咳嗽了，胸痛没有', facts, active=True)
    assert '咳嗽' not in facts['symptoms']
    assert facts['flags']['胸痛'] == 'denied'


@pytest.mark.parametrize('message', ['我30岁，咳嗽已经2个月', '孩子咳嗽持续2个月'])
def test_symptom_month_duration_is_not_infant_age(message):
    answer, facts = symptom_service.respond(message)
    assert 'age_months' not in facts
    assert facts['duration'] == '2个月'
    assert answer.requires_clinician
    assert all(source.id != 'care-infant-fever' for source in answer.sources)


def test_infant_age_followup_preserves_previously_measured_temperature():
    _, facts = symptom_service.respond('发烧38度')
    answer, facts = symptom_service.respond('2个月', facts, active=True)
    assert facts['age_months'] == 2
    assert 'duration' not in facts
    assert answer.requires_clinician and answer.sources[0].id == 'care-infant-fever'


@pytest.mark.parametrize('message,call', [
    ('我的血糖报告；报告ID：report-a', ToolCall(name='query_my_reports', arguments=QueryArguments(metric='血糖'))),
    ('我的药箱；批次ID：medicine-a', ToolCall(name='query_my_medicines')),
    ('我的药箱；规格：10mg', ToolCall(name='query_my_medicines')),
    ('我的药箱；厂家：Fixture Pharma', ToolCall(name='query_my_medicines')),
    ('我的药箱；批准文号：Fixture123', ToolCall(name='query_my_medicines')),
    ('我的过期药箱', ToolCall(name='query_my_medicines')),
    ('我的个人用法；批次ID：medicine-a', ToolCall(name='query_my_medicines', arguments=QueryArguments(medicine_id='medicine-a'))),
])
def test_planner_rejects_dropped_explicit_query_constraints(message, call):
    with pytest.raises(ValueError, match='dropped'):
        ai_planner.validate_personal_plan(QueryPlan(intent='personal_query', calls=[call]), message)


def test_deterministic_expiring_cabinet_preserves_filter():
    message = '我的药箱有哪些快到期的药'
    plan = ai_planner.deterministic_plan(message, ['query_my_medicines'])
    assert plan.calls[0].arguments.cabinet_filter == 'expiring'
    ai_planner.validate_personal_plan(plan, message)


def test_metric_alias_does_not_match_inside_unrelated_english_word():
    message = '我的 salt 报告'
    assert not ai_data_tools._mentions_metric(message, 'ALT')
    assert ai_planner.deterministic_plan(message, ['query_my_reports']) is None
