from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import ai, health, medicines, members, reports, upload, visits
from app.db import session as database
from app.db.member_scope import CURRENT_MEMBER, MemberScope, self_member_id
from app.db.models import (FamilyMemberORM, HealthProfileORM, MedicalRecordItemORM,
                           MedicalRecordORM, MedicineORM, MedicinePlanORM, UserORM)
from app.db.value_types import date_projection, metric_projection
from app.schemas.models import UserProfile
from app.services.ai import ai_data_tools
from app.services.platform import data_store
from app.services.medicines import medicine_management
from app.services.reports import report_service
from app.services.health import visit_service
from app.services.auth.auth_service import get_current_user


@pytest.fixture
def family(monkeypatch, tmp_path):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    event.listen(engine, 'connect', lambda conn, _: conn.execute('PRAGMA foreign_keys=ON'))
    database.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, 'engine', engine)
    monkeypatch.setattr(database, 'SessionLocal', factory)
    for module in (data_store, medicine_management, report_service, visit_service, ai_data_tools, upload):
        monkeypatch.setattr(module, 'SessionLocal', factory)
    monkeypatch.setattr(upload.settings, 'upload_dir', str(tmp_path))
    with factory() as session:
        session.add_all([UserORM(id='family-owner', openid='fixture-one'),
                         UserORM(id='foreign-owner', openid='fixture-two')])
        session.commit()
    app = FastAPI()
    for router in (members.router, health.router, medicines.router, reports.router, visits.router, upload.router, ai.router):
        app.include_router(router, prefix='/api')
    actor = {'id': 'family-owner'}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id=actor['id'])
    client = TestClient(app)
    own = client.get('/api/members').json()[0]['id']
    child_response = client.post('/api/members', json={'display_name': '孩子', 'relationship': 'child'})
    assert child_response.status_code == 201, child_response.text
    child = child_response.json()['id']
    yield client, actor, factory, own, child
    engine.dispose()


def test_member_scope_is_validated_and_profiles_are_separate(family):
    client, actor, factory, own, child = family
    assert client.get('/api/health/profile', headers={'X-Health-Member': 'unknown'}).status_code == 404
    assert client.post('/api/health/profile', json={'name': '本人', 'age': 35}).status_code == 200
    header = {'X-Health-Member': child}
    assert client.get('/api/health/profile', headers=header).json()['name'] == ''
    response = client.post('/api/health/profile', headers=header, json={'name': '孩子', 'age': 6})
    assert response.status_code == 200, response.text
    assert response.json()['member_id'] == child
    assert client.get('/api/health/profile').json()['name'] == '本人'
    assert client.get('/api/health/profile', headers=header).json()['name'] == '孩子'
    actor['id'] = 'foreign-owner'
    assert client.get('/api/health/profile', headers=header).status_code == 404
    assert client.put('/api/members/' + child, json={'display_name': 'forged'}).status_code == 404


def test_cabinet_reports_visits_attachments_and_ai_are_member_scoped(family):
    client, actor, factory, own, child = family
    own_header, child_header = {'X-Health-Member': own}, {'X-Health-Member': child}
    medicine = client.post('/api/medicines', json={'name': 'Fixture medicine', 'stock': 2}).json()
    created = client.post('/api/reports', json={'name': 'Fixture report', 'confirmed': True,
        'reportTime': '2026-11-01', 'ocr': {'fields': [{'label': '血糖', 'value': '5.10', 'unit': 'mmol/L'}]}})
    assert created.status_code == 201, created.text
    rid = created.json()['id']
    visit = client.post('/api/visits', json={'visitDate': '2026-11-01', 'diagnosis': 'User record'}).json()
    asset = client.post('/api/upload/file', files={'file': ('fixture.txt', b'private fixture', 'text/plain')})
    assert asset.status_code == 200, asset.text
    for path in ('/api/medicines', '/api/reports', '/api/visits'):
        assert client.get(path, headers=child_header).json() == []
    assert client.get('/api/medicines/' + medicine['id'], headers=child_header).status_code == 404
    assert client.delete('/api/reports/' + rid, headers=child_header).status_code == 404
    assert client.get('/api/visits/' + visit['id'], headers=child_header).status_code == 404
    assert client.get(asset.json()['url'], headers=child_header).status_code == 404
    assert client.get(asset.json()['url'], headers=own_header).status_code == 200
    answer = client.post('/api/ai/chat', headers=child_header, json={'message': '我的最新血糖报告'})
    assert answer.status_code == 200, answer.text
    assert '5.10' not in answer.text
    assert client.get('/api/reports/' + rid).status_code == 200


def test_ai_session_cannot_move_between_members(family):
    client, _, _, own, child = family
    first = client.post('/api/ai/chat', json={'message': '我有点感冒'}).json()
    other = client.post('/api/ai/chat', headers={'X-Health-Member': child},
                        json={'message': '继续', 'context': {'session_id': first['session_id']}})
    assert other.json()['status'] == 'unavailable'
    assert client.delete('/api/ai/sessions/' + first['session_id'], headers={'X-Health-Member': child}).status_code == 404
    assert client.delete('/api/ai/sessions/' + first['session_id']).status_code == 204


def test_history_unknown_and_explicit_denial_are_distinct(family):
    client, _, factory, own, child = family
    response = client.post('/api/health/profile', json={'name': 'Fixture', 'allergy': '无', 'allergy_status': 'unknown'})
    assert response.status_code == 200, response.text
    assert response.json()['allergy_status'] == 'unknown'
    answer = client.post('/api/ai/chat', json={'message': '我的过敏史'}).json()
    assert '过敏史：明确否认' not in answer['content'] and '过敏史：未填写' in answer['content']
    response = client.post('/api/health/profile', json={'name': 'Fixture', 'allergy': '无', 'allergy_status': 'none'})
    assert response.json()['allergy_status'] == 'none'
    assert client.post('/api/health/profile', json={'allergy': '青霉素', 'allergy_status': 'none'}).status_code == 422
    assert client.get('/api/health/profile').json()['age_years'] is None


def test_database_rejects_cross_member_parent_and_preserves_original_metric(family):
    client, _, factory, own, child = family
    medicine = client.post('/api/medicines', json={'name': 'Fixture', 'stock': 0}).json()
    with factory() as session:
        session.add(MedicinePlanORM(id='cross-member-plan', owner_id='family-owner', member_id=child,
            medicine_id=medicine['id'], times='[]', quantity=1, start_date='2026-11-01', end_date=''))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
    with factory() as session:
        session.add(MedicalRecordORM(id='metric-parent', owner_id='family-owner', member_id=own,
                                     title='Fixture', date='2026-11-01'))
        session.flush()
        session.add(MedicalRecordItemORM(id='metric-one', record_id='metric-parent', label='Fixture', value='<5.10', unit='x'))
        session.commit()
        item = session.get(MedicalRecordItemORM, 'metric-one')
        assert item.value == '<5.10' and item.numeric_value == Decimal('5.10')
        assert item.value_comparator == '<' and item.value_kind == 'qualified'


@pytest.mark.parametrize('raw,kind,value', [('1.20', 'exact', Decimal('1.20')), ('<5.0', 'qualified', Decimal('5.0')),
    ('阳性', 'text', None), ('', 'unknown', None), ('1e100', 'precision_exceeded', None)])
def test_metric_projection_never_changes_original_meaning(raw, kind, value):
    number, _, state = metric_projection(raw)
    assert state == kind and number == value


def test_date_projection_requires_real_iso_dates():
    assert date_projection('2026-11-01 12:00') == (date(2026, 11, 1), 'valid')
    assert date_projection('2026-02-30') == (None, 'invalid')
    assert date_projection('') == (None, 'unknown')


def test_legacy_profile_edit_does_not_keep_stale_echoed_projection(family):
    client, _, _, _, _ = family
    saved = client.post('/api/health/profile', json={'name': 'Fixture', 'age': 30, 'height': 170}).json()
    saved['age'] = 31
    saved['height'] = 171
    changed = client.post('/api/health/profile', json=saved)
    assert changed.status_code == 200, changed.text
    assert changed.json()['age_years'] == 31 and changed.json()['height_cm'] == 171


def test_newborn_and_fractional_measurements_are_not_unknown(family):
    client, _, _, _, child = family
    header = {'X-Health-Member': child}
    saved = client.post('/api/health/profile', headers=header, json={
        'name': 'Fixture child', 'age_years': 0, 'height_cm': 52.25, 'weight_kg': 3.45})
    assert saved.status_code == 200, saved.text
    assert saved.json()['age_years'] == 0
    assert saved.json()['height_cm'] == 52.25 and saved.json()['weight_kg'] == 3.45
    reply = client.post('/api/ai/chat', headers=header, json={'message': '我的年龄'})
    assert reply.status_code == 200 and '年龄：0' in reply.json()['content']


def test_archive_retains_data_but_prevents_member_access(family):
    client, _, factory, own, child = family
    header = {'X-Health-Member': child}
    medicine = client.post('/api/medicines', headers=header, json={'name': 'Retained fixture'}).json()
    assert client.delete('/api/members/' + own).status_code == 409
    assert client.delete('/api/members/' + child).status_code == 204
    assert client.get('/api/medicines', headers=header).status_code == 404
    assert child not in {member['id'] for member in client.get('/api/members').json()}
    with factory() as session:
        assert session.get(MedicineORM, medicine['id']) is not None


def test_raw_metric_orm_access_is_also_member_scoped(family):
    client, _, factory, own, child = family
    response = client.post('/api/reports', json={'name': 'Fixture', 'confirmed': True,
        'reportTime': '2026-11-01', 'ocr': {'fields': [{'label': '血糖', 'value': '5.1', 'unit': 'mmol/L'}]}})
    assert response.status_code == 201
    token = CURRENT_MEMBER.set(MemberScope('family-owner', child))
    try:
        with factory() as session:
            assert session.scalars(select(MedicalRecordItemORM)).all() == []
    finally:
        CURRENT_MEMBER.reset(token)


def test_same_request_id_can_be_used_by_distinct_members(family):
    client, _, _, own, child = family
    for member_id in (own, child):
        header = {'X-Health-Member': member_id}
        medicine = client.post('/api/medicines', headers=header, json={
            'name': 'Fixture', 'stock': 0, 'stock_unit': '片', 'stock_verified': True}).json()
        response = client.post('/api/medicines/' + medicine['id'] + '/movements', headers=header,
                               json={'kind': 'restock', 'quantity': 1, 'request_id': 'member-local-fixture'})
        assert response.status_code == 200, response.text


def test_loaded_foreign_metric_cannot_be_deleted_after_member_switch(family):
    client, _, factory, own, child = family
    response = client.post('/api/reports', json={'name': 'Fixture', 'confirmed': True,
        'reportTime': '2026-11-01', 'ocr': {'fields': [{'label': '血糖', 'value': '5.1', 'unit': 'mmol/L'}]}})
    assert response.status_code == 201
    with factory() as session:
        metric = session.scalar(select(MedicalRecordItemORM))
        token = CURRENT_MEMBER.set(MemberScope('family-owner', child))
        try:
            session.delete(metric)
            with pytest.raises(PermissionError, match='selected member'):
                session.commit()
            session.rollback()
        finally:
            CURRENT_MEMBER.reset(token)
