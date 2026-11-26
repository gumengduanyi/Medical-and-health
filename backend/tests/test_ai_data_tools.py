from datetime import date
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import session as db_session
from app.db.models import MedicalRecordORM, MedicalRecordItemORM, ReportORM, VisitRecordORM
from app.schemas.models import HealthProfile, Medicine
from app.services.ai import ai_data_tools
from app.services.platform import data_store
from app.services.medicines import medicine_management


@pytest.fixture
def database(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ai-tools.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, 'engine', engine)
    db_session.init_db()
    monkeypatch.setattr(db_session, 'SessionLocal', factory)
    monkeypatch.setattr(ai_data_tools, 'SessionLocal', factory)
    monkeypatch.setattr(data_store, 'SessionLocal', factory)
    monkeypatch.setattr(medicine_management, 'SessionLocal', factory)
    monkeypatch.setattr(medicine_management, 'cabinet_today', lambda: date(2026, 11, 13))
    yield factory
    engine.dispose()


def add_result(factory, rid, owner, when, value, label='空腹血糖', unit='mmol/L', status='已确认', report_date=None):
    with factory() as session:
        session.add(MedicalRecordORM(id=rid, owner_id=owner, title='Fixture report', date=when, status=status, content=''))
        session.flush()
        session.add(MedicalRecordItemORM(id=rid + '-metric', record_id=rid, label=label, value=value, unit=unit, reference='3.9-6.1', status='normal'))
        if report_date:
            session.add(ReportORM(id='report-' + rid, owner_id=owner, record_id=rid, name='Original report',
                                  report_time=report_date, entry_time=when, images='[]', files='[]'))
        session.commit()


def run(tool, query):
    source = ai_data_tools.execute(tool, 'owner-a', query)
    assert source.metadata['retrieval'] == 'database'
    assert source.metadata['owner_scoped'] is True
    return json.loads(source.excerpt)


def test_profile_only_returns_requested_fields_and_current_owner(database):
    data_store.save_profile(HealthProfile(name='Owner A', allergy='Fixture allergy', age=40), 'owner-a')
    data_store.save_profile(HealthProfile(name='Owner B', allergy='Other allergy', age=50), 'owner-b')
    result = run('get_my_profile', '我的过敏史是什么')
    assert result['fields'] == {'allergy': 'Fixture allergy'}
    assert 'Owner A' not in json.dumps(result) and 'Other allergy' not in json.dumps(result)


def test_latest_metric_uses_original_date_not_insertion_or_vector_score(database):
    add_result(database, 'old', 'owner-a', '2026-11-13', '4.0', report_date='2026-09-01 09:00')
    add_result(database, 'new', 'owner-a', '2026-11-01', '5.0', report_date='2026-11-02 09:00')
    add_result(database, 'unconfirmed', 'owner-a', '2026-11-13', '99', status='待确认')
    add_result(database, 'other-owner', 'owner-b', '2026-11-13', '100')
    result = run('query_my_reports', '我的最近一次空腹血糖是多少')
    assert [row['value'] for row in result['results']] == ['5.0']
    assert result['results'][0]['date'] == '2026-11-02'
    assert result['results'][0]['report_id'] == 'report-new'


def test_metric_selection_does_not_substitute_an_unrelated_metric(database):
    add_result(database, 'glucose', 'owner-a', '2026-11-01', '5.0')
    result = run('query_my_reports', '我的肌酐报告是多少')
    assert result['status'] == 'empty'
    assert result['results'] == []


def test_multiple_named_metrics_are_all_selected(database):
    add_result(database, 'glucose', 'owner-a', '2026-11-01', '5.0')
    add_result(database, 'creatinine', 'owner-a', '2026-11-01', '70', label='肌酐', unit='umol/L')
    result = run('query_my_reports', '我的空腹血糖和肌酐报告')
    assert {row['label'] for row in result['results']} == {'空腹血糖', '肌酐'}


def test_same_day_values_preserved_and_do_not_create_a_false_trend(database):
    add_result(database, 'same1', 'owner-a', '2026-11-01', '5')
    add_result(database, 'same2', 'owner-a', '2026-11-01', '6')
    assert len(run('query_my_reports', '我的空腹血糖最近一次')['results']) == 2
    trend = run('analyze_my_metric_trend', '我的空腹血糖趋势')['trends'][0]
    assert len(trend['points']) == 2 and trend['delta'] is None


def test_trends_keep_units_separate_and_use_program_computed_delta(database):
    add_result(database, 'a', 'owner-a', '2026-10-01', '4.1')
    add_result(database, 'b', 'owner-a', '2026-11-01', '5.3')
    add_result(database, 'c', 'owner-a', '2026-11-02', '95', unit='mg/dL')
    add_result(database, 'd', 'owner-a', '2026-11-03', '<5', unit='mmol/L')
    result = run('analyze_my_metric_trend', '我的空腹血糖趋势')
    groups = {item['unit']: item for item in result['trends']}
    assert groups['mmol/L']['delta'] == '1.2'
    assert groups['mg/dL']['delta'] is None
    assert len(result['excluded']) == 1
    assert result['excluded'][0]['record_id'] == 'd'
    assert [point['record_id'] for point in groups['mmol/L']['points']] == ['a', 'b']


def test_relative_time_filters_and_invalid_dates_are_not_silently_ignored(database):
    add_result(database, 'old', 'owner-a', '2026-10-01', '4.1')
    add_result(database, 'new', 'owner-a', '2026-11-12', '5.3')
    result = run('query_my_reports', '我的最近7天空腹血糖')
    assert [row['record_id'] for row in result['results']] == ['new']
    with pytest.raises(ValueError):
        run('query_my_reports', '我的2026-02-30报告')
    with pytest.raises(ValueError):
        run('query_my_reports', '我的2026-11-13至2026-10-01报告')


def test_cabinet_queries_reuse_verified_stock_and_expiry_rules(database):
    data_store.create_medicine(Medicine(name='Expired fixture', stock=0, stock_unit='片', stock_verified=True,
                                       expire='2026-11-12'), owner_id='owner-a')
    data_store.create_medicine(Medicine(name='Unverified fixture', stock=80, stock_verified=False,
                                       expire='2026-12-01'), owner_id='owner-a')
    data_store.create_medicine(Medicine(name='Other owner fixture', expire='2026-11-01'), owner_id='owner-b')
    result = run('query_my_medicines', '我的哪些药过期了')
    assert [row['name'] for row in result['results']] == ['Expired fixture']
    result = run('query_my_medicines', '我的药箱库存')
    assert len(result['results']) == 2
    unknown = next(row for row in result['results'] if row['name'] == 'Unverified fixture')
    assert unknown['stock'] is None
    assert all('personal_dose' not in row for row in result['results'])


def test_visits_are_current_owner_and_date_scoped(database):
    with database() as session:
        for rid, owner, when in [('a', 'owner-a', '2026-11-12'), ('b', 'owner-a', '2026-10-01'), ('c', 'owner-b', '2026-11-13')]:
            session.add(VisitRecordORM(id=rid, owner_id=owner, visit_date=when, diagnosis='Fixture recorded diagnosis'))
        session.commit()
    result = run('query_my_visits', '我的最近7天就诊记录')
    assert [row['visit_id'] for row in result['results']] == ['a']


def test_tools_reject_unknown_names_and_missing_owners():
    with pytest.raises(ValueError):
        ai_data_tools.execute('execute_sql', 'owner-a', 'DROP TABLE medicines')
    with pytest.raises(PermissionError):
        ai_data_tools.execute('query_my_reports', None, '报告')
    assert ai_data_tools.plan_tools('我的报告', personal=True, owner_id=None) == []
    assert ai_data_tools.plan_tools('解释血糖', personal=False, owner_id='owner-a') == []
    assert ai_data_tools.plan_tools('我的血糖趋势', personal=True, owner_id='owner-a') == ['analyze_my_metric_trend']


def test_metric_aliases_do_not_merge_fasting_and_unspecified_glucose(database):
    add_result(database, 'fasting', 'owner-a', '2026-11-01', '5.1', label='FBG')
    add_result(database, 'other', 'owner-a', '2026-11-02', '6.2', label='Glucose')
    result = run('query_my_reports', '我的空腹血糖是多少')
    assert [(row['label'], row['value']) for row in result['results']] == [('FBG', '5.1')]
    assert run('query_my_reports', '我的 fasting glucose 是多少')['results'][0]['label'] == 'FBG'
    with pytest.raises(ValueError, match='明确'):
        ai_data_tools._select_metrics([{'label': 'ALT'}], 'salt report')


def test_latest_multiple_metrics_keep_each_metrics_own_date(database):
    add_result(database, 'g', 'owner-a', '2026-10-01', '5.1')
    add_result(database, 'c', 'owner-a', '2026-11-01', '70', label='肌酐', unit='umol/L')
    result = run('query_my_reports', '我的最新空腹血糖和肌酐报告')
    assert {row['record_id'] for row in result['results']} == {'g', 'c'}
    assert {row['date'] for row in result['results']} == {'2026-10-01', '2026-11-01'}


def test_unknown_metric_never_returns_the_rest_of_the_report(database):
    add_result(database, 'g', 'owner-a', '2026-11-01', '5.1')
    result = run('query_my_reports', '我的胰岛素报告是多少')
    assert result['status'] == 'empty' and result['results'] == []


def test_unsupported_time_and_invalid_record_dates_surface_errors(database):
    with pytest.raises(ValueError, match='时间范围'):
        run('query_my_reports', '我的最近三个月报告')
    add_result(database, 'invalid', 'owner-a', 'bad-date', '5.1')
    with pytest.raises(ValueError, match='日期无效'):
        run('query_my_reports', '我的最新报告')


def test_trend_point_limit_does_not_silently_compute_from_a_subset(database, monkeypatch):
    for index in range(3):
        add_result(database, str(index), 'owner-a', f'2026-11-{index + 1:02}', str(index + 4))
    monkeypatch.setattr(ai_data_tools, 'MAX_ROWS', 2)
    with pytest.raises(ValueError, match='趋势点超过'):
        run('analyze_my_metric_trend', '我的空腹血糖趋势')


def test_medicine_batch_filters_and_unrequested_personal_dose(database):
    first = data_store.create_medicine(Medicine(name='Fixture', specification='10mg', manufacturer='Fixture Pharma',
                                               dose='User directions', stock=3, stock_unit='片', stock_verified=True), owner_id='owner-a')
    data_store.create_medicine(Medicine(name='Fixture', specification='20mg', manufacturer='Fixture Pharma',
                                        dose='Other directions'), owner_id='owner-a')
    result = run('query_my_medicines', '我的Fixture 10mg库存')
    assert [row['medicine_id'] for row in result['results']] == [first.id]
    assert 'personal_dose' not in result['results'][0]
    result = run('query_my_medicines', f'我的个人用法；批次ID：{first.id}')
    assert result['results'][0]['personal_dose'] == 'User directions'
    source = ai_data_tools.execute('query_my_medicines', 'owner-a', f'库存；批次ID：{first.id}')
    assert source.metadata['medicine_id'] == first.id


def test_requested_profile_changes_are_read_fresh_and_never_reused(database):
    data_store.save_profile(HealthProfile(age=30), 'owner-a')
    assert run('get_my_profile', '我的年龄')['fields'] == {'age': 30}
    data_store.save_profile(HealthProfile(age=31), 'owner-a')
    assert run('get_my_profile', '我的年龄')['fields'] == {'age': 31}


def test_report_and_cabinet_overview_prompts_are_supported(database):
    add_result(database, 'overview', 'owner-a', '2026-11-01', '5.1')
    assert run('query_my_reports', '这份体检报告要注意什么？')['results'][0]['record_id'] == 'overview'
    data_store.create_medicine(Medicine(name='Fixture medicine'), owner_id='owner-a')
    assert run('query_my_medicines', '我的药箱里有什么药？')['results'][0]['name'] == 'Fixture medicine'


def test_inventory_changes_do_not_trigger_unrelated_report_queries():
    assert ai_data_tools.plan_tools('我的药箱库存变化', personal=True, owner_id='owner') == ['query_my_medicines']
    assert ai_data_tools.plan_tools('我的空腹血糖变化', personal=True, owner_id='owner') == ['analyze_my_metric_trend']


def test_authenticated_chat_api_reads_database_not_client_identity_or_vectors(database, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import ai
    from app.schemas.models import UserProfile
    from app.services.ai import rag_service
    from app.services.auth.auth_service import get_current_user

    add_result(database, 'mine-api', 'owner-a', '2026-11-01', '5.1')
    add_result(database, 'other-api', 'owner-b', '2026-11-12', '99.9')
    monkeypatch.setattr(rag_service.settings, 'local_llm_enabled', True)
    def forbidden(*args, **kwargs):
        raise AssertionError('Exact personal query must not use vector or web tools')
    monkeypatch.setattr(rag_service.vector_service, 'search', forbidden)
    monkeypatch.setattr(rag_service.vector_service, 'upsert_documents', forbidden)
    monkeypatch.setattr(rag_service.web_search_service, 'search', forbidden)
    monkeypatch.setattr(rag_service, 'build_corpus', forbidden)
    def respond(message, profile, evidence, history, context=None):
        results = json.loads(evidence[0]['content'])['results']
        assert [row['record_id'] for row in results] == ['mine-api']
        assert 'profile_id' not in context
        return 'Fixture confirmed value 5.1 [E1]'
    monkeypatch.setattr(rag_service, '_call_local_chat', respond)
    app = FastAPI()
    app.include_router(ai.router, prefix='/api')
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id='owner-a')
    with TestClient(app) as client:
        response = client.post('/api/ai/chat', json={
            'message': '我的最近一次空腹血糖是多少', 'context': {'profile_id': 'owner-b'},
        })
    assert response.status_code == 200
    result = response.json()
    assert '5.1' in result['content'] and '99.9' not in result['content']
    assert result['sources'][0]['metadata']['record_id'] == 'mine-api'
    assert result['sources'][0]['metadata']['retrieval'] == 'database'


def test_typed_report_reference_is_owner_checked_before_returning_values(database):
    from app.schemas.ai import ToolCall, QueryArguments
    add_result(database, 'typed-own', 'owner-a', '2026-11-01', '5.1', report_date='2026-11-01')
    add_result(database, 'typed-other', 'owner-b', '2026-11-02', '99.9', report_date='2026-11-02')
    call = ToolCall(name='query_my_reports', arguments=QueryArguments(report_id='report-typed-other'))
    with pytest.raises(PermissionError):
        ai_data_tools.execute_call(call, 'owner-a')
    call.arguments.report_id = 'report-typed-own'
    result = json.loads(ai_data_tools.execute_call(call, 'owner-a').excerpt)
    assert [row['value'] for row in result['results']] == ['5.1']


def test_typed_recent_two_trend_uses_only_two_distinct_measurement_dates(database):
    from app.schemas.ai import ToolCall, QueryArguments
    add_result(database, 'trend-one', 'owner-a', '2026-09-01', '4.1')
    add_result(database, 'trend-two', 'owner-a', '2026-10-01', '4.7')
    add_result(database, 'trend-three', 'owner-a', '2026-11-01', '5.1')
    call = ToolCall(name='analyze_my_metric_trend', arguments=QueryArguments(metric='空腹血糖', last_n=2, selection='history'))
    data = json.loads(ai_data_tools.execute_call(call, 'owner-a').excerpt)
    trend = data['trends'][0]
    assert [point['date'] for point in trend['points']] == ['2026-10-01', '2026-11-01']
    assert trend['delta'] == '0.4'


def test_typed_personal_directions_are_not_returned_for_inventory(database):
    from app.schemas.ai import ToolCall, QueryArguments
    medicine = data_store.create_medicine(Medicine(name='Fixture directions', dose='Recorded by user'), owner_id='owner-a')
    call = ToolCall(name='query_my_medicines', arguments=QueryArguments(medicine_id=medicine.id))
    assert 'personal_dose' not in json.loads(ai_data_tools.execute_call(call, 'owner-a').excerpt)['results'][0]
    call.arguments.include_personal_dose = True
    assert json.loads(ai_data_tools.execute_call(call, 'owner-a').excerpt)['results'][0]['personal_dose'] == 'Recorded by user'
