import io
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api import medicines, upload
from app.db import session as db_session
from app.db.models import UploadAssetORM
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.services.medicines import medicine_management
from app.services.ocr import ocr_service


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


def test_medicine_images_survive_file_loss_and_remain_private(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'medicine-images.db'}", connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(upload, "SessionLocal", factory)
    monkeypatch.setattr(medicine_management, "SessionLocal", factory)
    monkeypatch.setattr(upload.settings, "upload_dir", str(tmp_path / "files"))
    monkeypatch.setattr(upload.settings, "ocr_output_dir", str(tmp_path / "ocr"))
    db_session.init_db()
    app = FastAPI()
    app.include_router(upload.router, prefix="/api")
    app.include_router(medicines.router, prefix="/api")
    owner = {"id": "image-owner"}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id=owner["id"])
    client = TestClient(app)
    image = b"\x89PNG\r\n\x1a\n" + b"medicine-photo" * 6000
    info = client.post("/api/upload/photo", files={"file": ("box.png", image, "image/png")}).json()
    created = client.post("/api/medicines", json={"name": "药品", "imagePath": info["url"]})
    assert created.status_code == 201, created.text
    with factory() as session:
        assert session.scalar(select(UploadAssetORM).where(UploadAssetORM.filename == info["filename"])).content == image
    (Path(upload.settings.upload_dir) / info["filename"]).unlink()
    assert client.get(f"/api/medicines/{created.json()['id']}").json()["imagePath"] == info["url"]
    response = client.get(info["url"])
    assert response.content == image
    assert response.headers["content-type"] == "image/png"
    replacement = b"\x89PNG\r\n\x1a\nreplacement-photo"
    replacement_info = client.post("/api/upload/photo", files={"file": ("new.png", replacement, "image/png")}).json()
    updated = client.put(f"/api/medicines/{created.json()['id']}",
                         json={"name": "药品", "imagePath": replacement_info["url"]})
    assert updated.status_code == 200, updated.text
    (Path(upload.settings.upload_dir) / replacement_info["filename"]).unlink()
    assert client.get(updated.json()["imagePath"]).content == replacement
    owner["id"] = "other-owner"
    assert client.get(info["url"]).status_code == 404
    assert client.post("/api/medicines", json={"name": "其他药品", "imagePath": info["url"]}).status_code == 400
    owner["id"] = "image-owner"
    from app.db.member_scope import CURRENT_MEMBER, MemberScope
    token = CURRENT_MEMBER.set(MemberScope(owner["id"], "other-member"))
    try:
        with factory() as session:
            assert session.scalar(select(UploadAssetORM).where(UploadAssetORM.filename == info["filename"])) is None
    finally:
        CURRENT_MEMBER.reset(token)
    engine.dispose()


def test_ocr_medicine_upload_saves_bytes_before_recognition(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'ocr-images.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(upload.settings, "ocr_output_dir", str(tmp_path / "ocr"))
    db_session.init_db()
    image = b"\x89PNG\r\n\x1a\nmedicine-photo"
    job = ocr_service.submit_scan_job(upload.UploadFile(filename="box.png", file=io.BytesIO(image)),
                                      source_type="medicine", owner_id="ocr-owner")
    assert job["status"] == "queued"
    with factory() as session:
        asset = session.scalar(select(UploadAssetORM).where(UploadAssetORM.owner_id == "ocr-owner"))
        assert asset.content == image
    engine.dispose()
