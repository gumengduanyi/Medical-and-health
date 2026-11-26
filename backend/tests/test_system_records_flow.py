import io
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import health, reports, upload, visits
from app.db import session as db_session
from app.schemas.models import UserProfile
from app.services.platform import data_store
from app.services.reports import report_service
from app.services.health import visit_service
from app.services.auth.auth_service import get_current_user


def test_authenticated_profile_upload_report_visit_flow_and_owner_isolation(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / (uuid4().hex + '.db')}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, 'engine', engine)
    monkeypatch.setattr(db_session, 'SessionLocal', factory)
    monkeypatch.setattr(data_store, 'SessionLocal', factory)
    monkeypatch.setattr(report_service, 'SessionLocal', factory)
    monkeypatch.setattr(visit_service, 'SessionLocal', factory)
    monkeypatch.setattr(upload, 'SessionLocal', factory)
    monkeypatch.setattr(upload.settings, 'upload_dir', str(tmp_path / 'private-files'))
    db_session.init_db()

    app = FastAPI()
    app.include_router(health.router, prefix='/api')
    app.include_router(reports.router, prefix='/api')
    app.include_router(visits.router, prefix='/api')
    app.include_router(upload.router, prefix='/api')
    active_owner = {'id': 'flow-owner-a'}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id=active_owner['id'])

    with TestClient(app) as client:
        profile = client.get('/api/health/profile')
        assert profile.status_code == 200 and profile.json()['name'] == ''
        saved_profile = client.post('/api/health/profile', json={
            'name': '合成演示用户', 'sex': '未填写', 'age': 30, 'height': 170, 'weight': 65,
            'allergy': '待确认', 'disease': '测试资料', 'familyHistory': '未填写',
        })
        assert saved_profile.status_code == 200

        png = b'\x89PNG\r\n\x1a\n'
        uploaded = client.post('/api/upload/photo', files={'file': ('demo.png', png, 'image/png')})
        assert uploaded.status_code == 200
        asset_url = uploaded.json()['url']
        assert client.get(asset_url).content == png

        report = client.post('/api/reports', json={
            'confirmed': True, 'name': '合成流程报告', 'category': '演示资料',
            'entryTime': '2026-11-07 18:00', 'reportTime': '2026-11-07 17:00',
            'remark': '合成数据，仅验证录入闭环，不代表真实健康信息。',
            'images': [{'name': 'demo.png', 'url': asset_url}],
            'ocr': {'fields': [{'label': '演示指标', 'value': '5.2', 'unit': 'mmol/L', 'status': 'normal'}]},
        })
        assert report.status_code == 201
        report_id, record_id = report.json()['id'], report.json()['recordId']
        listing = client.get('/api/reports').json()
        assert any(item['id'] == report_id for item in listing)
        detail = client.get(f'/api/reports/{report_id}').json()
        assert detail['items'][0]['label'] == '演示指标'
        workbook = client.get(f'/api/reports/{report_id}/export')
        with ZipFile(io.BytesIO(workbook.content)) as archive:
            sheet = archive.read('xl/worksheets/sheet1.xml').decode()
            assert '演示指标' in sheet and '5.2' in sheet
        assert any(item['id'] == record_id for item in client.get('/api/health/records').json())
        assert client.get('/api/health/metrics').status_code == 200

        visit = client.post('/api/visits', json={
            'visitDate': '2026-11-07', 'hospital': '合成医院', 'department': '全科',
            'diagnosis': '演示诊断（非真实）', 'symptoms': '合成症状', 'advice': '仅用于接口验证',
        })
        assert visit.status_code == 201
        visit_id = visit.json()['id']
        assert client.get(f'/api/visits/{visit_id}').status_code == 200
        assert client.put(f'/api/visits/{visit_id}', json={
            'visitDate': '2026-11-06', 'diagnosis': '更新后的演示诊断',
        }).status_code == 200

        active_owner['id'] = 'flow-owner-b'
        assert client.get('/api/health/profile').json()['name'] == ''
        assert client.get('/api/health/records').json() == []
        assert client.get('/api/reports').json() == []
        assert client.get(f'/api/reports/{report_id}').status_code == 404
        assert client.get(f'/api/visits/{visit_id}').status_code == 404
        assert client.get(asset_url).status_code == 404

        active_owner['id'] = 'flow-owner-a'
        assert client.delete(f'/api/visits/{visit_id}').status_code == 204
        assert client.delete(f'/api/reports/{report_id}').status_code == 204
        assert client.get('/api/reports').json() == []
        assert client.get('/api/health/records').json() == []
        assert client.get(asset_url).status_code == 200

    engine.dispose()
