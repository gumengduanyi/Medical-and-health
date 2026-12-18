from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import visits
from app.db import session as db_session
from app.schemas.models import UserProfile
from app.services.health import visit_service
from app.services.auth.auth_service import get_current_user


@pytest.fixture
def client(monkeypatch):
    path = Path(__file__).parent / f"visits-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{path}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(visit_service, "SessionLocal", factory)
    db_session.init_db()
    app = FastAPI()
    app.include_router(visits.router, prefix="/api")
    owner = {"id": "owner-a"}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(**owner)
    with TestClient(app) as test_client:
        yield test_client, owner
    engine.dispose()
    path.unlink(missing_ok=True)


def test_visit_record_full_crud_and_owner_isolation(client):
    test_client, owner = client
    assert test_client.get("/api/visits").status_code == 200
    created = test_client.post("/api/visits", json={
        "visitDate": "2026-11-06", "hospital": "市立医院", "department": "心内科",
        "diagnosis": "高血压复诊", "symptoms": "偶发头晕", "advice": "按医嘱复诊",
        "medications": "阿司匹林", "notes": "三个月后复查",
    })
    assert created.status_code == 201
    body = created.json()
    assert body["visitDate"] == "2026-11-06"
    visit_id = body["id"]
    assert test_client.get("/api/visits").json()[0]["diagnosis"] == "高血压复诊"
    assert test_client.get(f"/api/visits/{visit_id}").json() == body
    updated = test_client.put(f"/api/visits/{visit_id}", json={
        "visitDate": "2026-11-05", "hospital": "另一医院", "department": "内科", "diagnosis": "复诊",
    })
    assert updated.status_code == 200 and updated.json()["hospital"] == "另一医院"
    owner["id"] = "owner-b"
    assert test_client.get(f"/api/visits/{visit_id}").status_code == 404
    assert test_client.put(f"/api/visits/{visit_id}", json={"visitDate": "2026-11-06", "diagnosis": "偷改"}).status_code == 404
    assert test_client.delete(f"/api/visits/{visit_id}").status_code == 404
    owner["id"] = "owner-a"
    assert test_client.delete(f"/api/visits/{visit_id}").status_code == 204
    assert test_client.get(f"/api/visits/{visit_id}").status_code == 404


def test_visit_requires_valid_date_and_diagnosis(client):
    test_client, _ = client
    assert test_client.post("/api/visits", json={"visitDate": "2026-02-30", "diagnosis": "诊断"}).status_code == 422
    assert test_client.post("/api/visits", json={"visitDate": "2026-11-06", "diagnosis": " "}).status_code == 422


def test_visits_require_authentication():
    app = FastAPI()
    app.include_router(visits.router, prefix="/api")
    client = TestClient(app)
    assert client.get("/api/visits").status_code == 401
    assert client.post("/api/visits", json={"visitDate": "2026-11-06", "diagnosis": "诊断"}).status_code == 401
