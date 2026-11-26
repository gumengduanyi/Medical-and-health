from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import upload
from app.db import session as db_session
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user


def test_upload_assets_require_owner_and_cannot_cross_accounts(monkeypatch, tmp_path):
    database = tmp_path / f"uploads-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{database}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(upload, "SessionLocal", factory)
    monkeypatch.setattr(upload.settings, "upload_dir", str(tmp_path / "files"))
    db_session.init_db()
    app = FastAPI()
    app.include_router(upload.router, prefix="/api")
    owner = {"id": "upload-owner-a"}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id=owner["id"])
    client = TestClient(app)
    image = b"\x89PNG\r\n\x1a\n"
    response = client.post("/api/upload/photo", files={"file": ("test.png", image, "image/png")})
    assert response.status_code == 200
    asset_url = response.json()["url"]
    assert asset_url.startswith("/api/upload/assets/")
    assert client.get(asset_url).content == image
    owner["id"] = "upload-owner-b"
    assert client.get(asset_url).status_code == 404
    owner["id"] = "upload-owner-a"
    assert client.post("/api/upload/file", files={"file": ("note.txt", b"private", "text/plain")}).status_code == 200
    owner["id"] = "upload-owner-b"
    assert client.post("/api/upload/photo", files={"file": ("unauth.png", image, "image/png")}).status_code == 200
    assert client.get(asset_url).status_code == 404
    engine.dispose()


def test_upload_routes_require_authentication(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'unauth-upload.db'}")
    monkeypatch.setattr(db_session, "engine", engine)
    db_session.init_db()
    app = FastAPI()
    app.include_router(upload.router, prefix="/api")
    client = TestClient(app)
    assert client.get("/api/upload/assets/unknown.jpg").status_code == 401
    assert client.post("/api/upload/photo", files={"file": ("test.png", b"not-image", "image/png")}).status_code == 401
    engine.dispose()
