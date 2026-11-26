from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

from app.db import session as db_session
from app.db.models import UploadAssetORM
from app.services.ocr import ocr_service


def test_ocr_submission_stores_owner_and_hides_private_job_fields(monkeypatch, tmp_path):
    database = tmp_path / f"ocr-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{database}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    db_session.init_db()
    image = tmp_path / "image.jpg"
    image.write_bytes(b"synthetic image")
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(ocr_service, "_save_upload", lambda _file: image)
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
    worker = create_engine(f"sqlite:///{database}")
    with worker.begin() as connection:
        connection.execute(text("UPDATE ocr_jobs SET status='processing', attempts=1, lease_token='dead', lease_until='2000-01-01 00:00:00' WHERE id=:job"), {"job": job_id})
    monkeypatch.setattr(db_session, "engine", worker)
    monkeypatch.setattr(db_session, "SessionLocal", sessionmaker(bind=worker, expire_on_commit=False))
    retry = ocr_service._claim_next_job()
    assert retry["id"] == job_id and retry["token"] != "dead"
    with worker.begin() as connection:
        connection.execute(text("UPDATE ocr_jobs SET attempts=3, lease_until='2000-01-01 00:00:00' WHERE id=:job"), {"job": job_id})
    assert ocr_service._claim_next_job() is None
    assert ocr_service.get_scan_job(job_id, "owner-a")["status"] == "failed"
    image.unlink(missing_ok=True)
    worker.dispose()
    engine.dispose()


def test_ocr_claim_uses_database_lease_and_fences_old_worker(member_api_db, monkeypatch):
    from datetime import timedelta
    from app.db.models import FamilyMemberORM, OcrJobORM
    from app.db.member_scope import self_member_id
    from app.services.ocr import ocr_service
    from sqlalchemy import text

    with db_session.SessionLocal.begin() as session:
        session.add(FamilyMemberORM(id=self_member_id("owner"), owner_id="owner", display_name="本人",
                                    relationship="self", self_key="owner"))
        session.add(UploadAssetORM(id="asset", owner_id="owner", member_id=self_member_id("owner"),
                                  filename="asset", url="/asset", size=1, content_type="image/png"))
        now = ocr_service._db_now(session)
        session.add(OcrJobORM(id="job", owner_id="owner", member_id=self_member_id("owner"),
                              source_type="medicine", image_filename="asset", original_filename="box.png",
                              status="queued", created_at=now, lease_token="", attempts=0,
                              result_json="", error=""))
    claim = ocr_service._claim_next_job()
    assert claim is not None
    assert ocr_service._claim_next_job() is None
    with db_session.SessionLocal.begin() as session:
        job = session.get(OcrJobORM, "job")
        job.lease_until = ocr_service._db_now(session) - timedelta(seconds=1)
    recovered = ocr_service._claim_next_job()
    assert recovered and recovered["token"] != claim["token"]
    assert ocr_service._finish_claimed_job(claim, '{"texts":["stale"]}') is False
    assert ocr_service._finish_claimed_job(recovered, '{"texts":["fresh"]}') is True
    assert ocr_service.get_scan_job("job", "owner")["result"]["texts"] == ["fresh"]
