from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker
from sqlalchemy import create_engine

from app.api import health
from app.db import session as db_session
from app.db.models import HealthProfileORM, MedicalRecordORM
from app.services.platform import data_store
from app.services.auth.auth_service import get_current_user
from app.schemas.models import MedicalRecord, MedicalRecordItem, UserProfile


@pytest.fixture
def clients(monkeypatch):
    path = Path(__file__).parent / f"health-owner-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{path}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(data_store, "SessionLocal", factory)
    db_session.init_db()
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO health_profiles (id, owner_id, name, sex, age, height, weight, allergy, disease, family_history) VALUES ('legacy', '', '旧档案', '男', 61, 170, 70, '未知', '旧病史', '')"))
        conn.execute(text("INSERT INTO medical_records (id, owner_id, title, date, status, content) VALUES ('legacy-record', '', '旧记录', '2026-01-01', '已确认', '旧内容')"))
    app = FastAPI()
    app.include_router(health.router, prefix="/api")
    owner = {"id": "owner-a"}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id=owner["id"])
    with TestClient(app) as client:
        yield client, owner, factory
    engine.dispose()
    path.unlink(missing_ok=True)


def test_profiles_and_records_are_user_owned_and_legacy_unowned_is_hidden(clients):
    client, owner, factory = clients
    response = client.get('/api/health/profile')
    assert response.status_code == 200
    assert response.json()['name'] == ''
    assert response.json()['id'] != 'legacy'
    assert client.get('/api/health/records').json() == []
    saved = client.post('/api/health/profile', json={
        'name':'用户甲','sex':'女','age':38,'height':165,'weight':60,
        'allergy':'青霉素','disease':'无','familyHistory':'无'
    })
    assert saved.status_code == 200 and saved.json()['name'] == '用户甲'
    owner['id'] = 'owner-b'
    assert client.get('/api/health/profile').json()['name'] == ''
    assert client.get('/api/health/records').json() == []
    assert client.post('/api/health/profile', json={
        'id': saved.json()['id'], 'name':'越权','sex':'女','age':38,'height':165,'weight':60
    }).status_code == 403
    owner['id'] = 'owner-a'
    assert client.get('/api/health/profile').json()['name'] == '用户甲'
    with factory() as session:
        legacy = session.get(HealthProfileORM, 'legacy')
        record = session.get(MedicalRecordORM, 'legacy-record')
        assert legacy.owner_id == '' and legacy.name == '旧档案'
        assert record.owner_id == '' and record.content == '旧内容'


def test_health_profile_and_metrics_require_authentication():
    app = FastAPI()
    app.include_router(health.router, prefix='/api')
    client = TestClient(app)
    assert client.get('/api/health/profile').status_code == 401
    assert client.post('/api/health/profile', json={'name':'x'}).status_code == 401
    assert client.get('/api/health/records').status_code == 401
    assert client.get('/api/health/metrics').status_code == 401
    assert client.get('/api/health/score').status_code == 401


def test_reference_range_score_uses_latest_confirmed_owner_records(clients):
    client, owner, _ = clients
    data_store.create_record(MedicalRecord(
        title='旧报告', date='2025-01-01', status='已确认', items=[
            MedicalRecordItem(label='空腹血糖', value='5.0', unit='mmol/L', reference='3.9-6.1'),
        ],
    ), owner_id=owner['id'])
    data_store.create_record(MedicalRecord(
        title='新报告', date='2026-01-01', status='已确认', items=[
            MedicalRecordItem(label='空腹血糖', value='7.0', unit='mmol/L', reference='3.9-6.1', status='normal'),
            MedicalRecordItem(label='总胆固醇', value='4.5', unit='mmol/L', reference='0-5.2'),
            MedicalRecordItem(label='未评分项目', value='2', unit='', reference='0-3'),
        ],
    ), owner_id=owner['id'])
    data_store.create_record(MedicalRecord(
        title='待确认报告', date='2026-02-01', status='待确认', items=[
            MedicalRecordItem(label='待确认指标', value='1', unit='mmol/L', reference='0-3'),
        ],
    ), owner_id=owner['id'])

    result = client.get('/api/health/score').json()
    assert result['score'] == 50
    assert result['scored_count'] == 2
    assert result['in_range_count'] == 1
    assert result['out_of_range_count'] == 1
    assert result['latest_count'] == 3
    assert result['unscored_count'] == 1
    glucose = next(item for item in result['items'] if item['label'] == '空腹血糖')
    assert glucose['value'] == '7.0' and not glucose['within_range']

    owner['id'] = 'another-owner'
    other_owner_result = client.get('/api/health/score').json()
    assert other_owner_result['score'] is None
    assert other_owner_result['scored_count'] == 0
