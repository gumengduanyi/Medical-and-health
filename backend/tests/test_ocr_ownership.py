from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import session as db_session
from app.db.models import UploadAssetORM
from app.services import ocr_service


class Slots:
    def acquire(self, blocking=False):
        return True

    def release(self):
        pass


class Executor:
    def __init__(self):
        self.job = None

    def submit(self, fn, *args):
        self.job = (fn, args)


def test_ocr_submission_stores_owner_and_hides_private_job_fields(monkeypatch, tmp_path):
    database = tmp_path / f"ocr-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{database}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    db_session.init_db()
    image = tmp_path / "image.jpg"
    image.write_bytes(b"synthetic image")
    executor = Executor()
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(ocr_service, "_save_upload", lambda _file: image)
    monkeypatch.setattr(ocr_service, "OCR_JOB_SLOTS", Slots())
    monkeypatch.setattr(ocr_service, "OCR_EXECUTOR", executor)
    monkeypatch.setattr(ocr_service, "OCR_JOBS", {})
    created = ocr_service.submit_scan_job(type("Upload", (), {"filename": "image.jpg"})(), source_type="medicine", owner_id="owner-a")
    job_id = created["jobId"]
    assert "_owner_id" not in created
    assert ocr_service.get_scan_job(job_id, "owner-a")["jobId"] == job_id
    with pytest.raises(KeyError):
        ocr_service.get_scan_job(job_id, "owner-b")
    with factory() as session:
        asset = session.scalar(select(UploadAssetORM).where(UploadAssetORM.filename == image.name))
        assert asset.owner_id == "owner-a"
        assert asset.url == f"/api/upload/assets/{image.name}"
    image.unlink(missing_ok=True)
    engine.dispose()
