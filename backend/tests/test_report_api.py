from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import reports
from app.db import session as db_session
from app.db.models import UploadAssetORM
from app.services.platform import data_store
from app.services.reports import report_service
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user


@pytest.fixture
def client(monkeypatch):
    path = Path(__file__).parent / f"reports-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{path}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(report_service, "SessionLocal", factory)
    monkeypatch.setattr(data_store, "SessionLocal", factory)
    db_session.init_db()
    app = FastAPI()
    app.include_router(reports.router, prefix="/api")
    owner = {"id": "owner-a"}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(**owner)
    with TestClient(app) as test_client:
        yield test_client, owner, factory
    engine.dispose()
    path.unlink(missing_ok=True)


def test_report_create_list_detail_delete_and_owner_isolation(client):
    test_client, owner, factory = client
    with factory() as session:
        session.add(UploadAssetORM(id="owned.jpg", owner_id="owner-a", filename="owned.jpg", url="/api/upload/assets/owned.jpg", size=5, content_type="image/jpeg"))
        session.commit()
    assert test_client.get("/api/reports").json() == []
    created = test_client.post("/api/reports", json={
        "confirmed": True, "name": "附带照片报告", "reportTime": "2026-11-06", "images": [{"name": "owned.jpg", "url": "/api/upload/assets/owned.jpg"}]})
    assert created.status_code == 201
    foreign_attachment = test_client.post("/api/reports", json={"confirmed": True, "name": "越权附件", "reportTime": "2026-11-06", "images": [{"name": "forged", "url": "/api/upload/assets/other.jpg"}]})
    assert foreign_attachment.status_code == 400
    # Continue with the full report lifecycle after removing the setup report.
    setup_report_id = created.json()["id"]
    assert test_client.delete(f"/api/reports/{setup_report_id}").status_code == 204
    created = test_client.post("/api/reports", json={
        "confirmed": True, "name": "血常规", "category": "化验单",
        "entryTime": "2026-11-06 20:00", "reportTime": "2026-11-05 10:20",
        "remark": "复查",
        "ocr": {"fields": [{"label": "血红蛋白", "value": "130", "unit": "g/L"}]},
    })
    assert created.status_code == 201
    report_id = created.json()["id"]
    exported = test_client.get(f"/api/reports/{report_id}/export")
    assert exported.status_code == 200
    assert "spreadsheetml.sheet" in exported.headers["content-type"]
    with ZipFile(BytesIO(exported.content)) as workbook:
        sheet = workbook.read("xl/worksheets/sheet1.xml").decode()
        assert "血常规" in sheet and "血红蛋白" in sheet and "130" in sheet and "g/L" in sheet
    item = test_client.get("/api/reports").json()[0]
    assert item["name"] == "血常规" and item["items"][0]["label"] == "血红蛋白"
    assert test_client.get(f"/api/reports/{report_id}").json() == item
    update_payload = {"confirmed": True, "name": "更新血常规", "category": "化验单", "entryTime": "2026-11-06 20:00", "reportTime": "2026-11-05 11:00", "remark": "更新备注", "ocr": {"fields": [{"label": "白细胞", "value": "6", "unit": "10^9/L"}]}}
    updated = test_client.put(f"/api/reports/{report_id}", json=update_payload)
    assert updated.status_code == 200 and updated.json()["name"] == "更新血常规"
    assert updated.json()["items"][0]["label"] == "白细胞"
    owner["id"] = "owner-b"
    assert test_client.get("/api/reports").json() == []
    assert test_client.get(f"/api/reports/{report_id}").status_code == 404
    assert test_client.delete(f"/api/reports/{report_id}").status_code == 404
    owner["id"] = "owner-a"
    assert test_client.delete(f"/api/reports/{report_id}").status_code == 204
    assert test_client.get("/api/reports").json() == []


def test_reports_require_authentication():
    app = FastAPI()
    app.include_router(reports.router, prefix="/api")
    client = TestClient(app)
    assert client.get("/api/reports").status_code == 401
    assert client.get("/api/reports/r1/export").status_code == 401
    assert client.post("/api/reports", json={"confirmed": True, "name": "报告", "reportTime": "2026-11-06"}).status_code == 401


def test_report_rejects_attachment_not_owned_by_current_user(client):
    test_client, owner, factory = client
    with factory() as session:
        session.add(UploadAssetORM(id='private-a', owner_id='owner-a', filename='private-a.jpg',
                                   url='/api/upload/assets/private-a.jpg', size=1, content_type='image/jpeg'))
        session.commit()
    allowed = test_client.post('/api/reports', json={
        'confirmed': True, 'name': '我的附件报告', 'reportTime': '2026-11-07',
        'images': [{'name': 'a.jpg', 'url': '/api/upload/assets/private-a.jpg'}]
    })
    assert allowed.status_code == 201
    denied = test_client.post('/api/reports', json={
        'confirmed': True, 'name': '引用其他账号附件', 'reportTime': '2026-11-07',
        'images': [{'name': 'b.jpg', 'url': '/api/upload/assets/private-b.jpg'}]
    })
    assert denied.status_code == 400
