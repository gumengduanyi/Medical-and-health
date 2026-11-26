import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import subprocess
import sys
from threading import Barrier, Event

from fastapi import UploadFile
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.db import session as database
from app.db.member_scope import CURRENT_MEMBER, MemberScope, self_member_id
from app.db.models import FamilyMemberORM, OcrJobORM, UploadAssetORM, UserORM
from app.services.ocr import ocr_service as ocr


@pytest.fixture
def queue_db(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue.db'}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    database.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    with factory.begin() as session:
        session.add_all([UserORM(id=owner, openid=owner) for owner in ("owner-a", "owner-b")])
    with factory.begin() as session:
        session.add_all([FamilyMemberORM(id=self_member_id(owner), owner_id=owner,
                         display_name="Fixture", relationship="self", self_key=owner)
                         for owner in ("owner-a", "owner-b")])
        session.add(FamilyMemberORM(id="child-a", owner_id="owner-a", display_name="Child", relationship="child"))
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(ocr.settings, "ocr_output_dir", str(tmp_path / "images"))
    monkeypatch.setattr(ocr.settings, "ocr_max_pending_jobs", 2)
    monkeypatch.setattr(ocr, "OCR_WORKER_STOP", Event())
    yield engine
    ocr.shutdown_scan_job_worker()
    engine.dispose()


def submit(owner="owner-a"):
    return ocr.submit_scan_job(UploadFile(filename="fixture.png", file=io.BytesIO(b"\x89PNG\r\n\x1a\nfixture")),
                               source_type="medicine", owner_id=owner)


def expire(claim):
    with ocr._queue_transaction() as session:
        session.get(OcrJobORM, claim["id"]).lease_until = ocr._db_now(session) - timedelta(seconds=1)


def child_process(engine, code, *args):
    env = {**os.environ, "DATABASE_URL": str(engine.url), "OCR_OUTPUT_DIR": ocr.settings.ocr_output_dir}
    return subprocess.Popen([sys.executable, "-c", code, *args], cwd=Path(__file__).resolve().parents[1],
                            env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def read_child(process):
    try:
        stdout, stderr = process.communicate(timeout=20)
        assert process.returncode == 0, stderr
        return json.loads(stdout)
    finally:
        if process.poll() is None:
            process.terminate()
            process.communicate(timeout=5)


def test_independent_processes_claim_distinct_jobs_and_share_results(queue_db):
    submitted_jobs = [submit()["jobId"], submit()["jobId"]]
    submitted = set(submitted_jobs)
    code = "import json; from app.services.ocr.ocr_service import _claim_next_job; print(json.dumps(_claim_next_job()))"
    processes = [child_process(queue_db, code) for _ in range(2)]
    try:
        claims = [read_child(process) for process in processes]
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                process.communicate(timeout=5)
    claimed = [claim for claim in claims if claim is not None]
    assert len(claimed) == 2
    assert {claim["id"] for claim in claimed} == submitted
    for claim in claimed:
        assert ocr._finish_claimed_job(claim, json.dumps({"texts": ["persisted"]}))
    claim = claimed[0]
    code = ("import json,sys; from app.services.ocr.ocr_service import get_scan_job; "
            "print(json.dumps(get_scan_job(sys.argv[1], 'owner-a')))")
    result = read_child(child_process(queue_db, code, claim["id"]))
    assert result["status"] == "succeeded"
    assert result["result"]["texts"] == ["persisted"]
    assert not {"owner_id", "member_id", "lease_token", "image_filename"} & result.keys()
    assert ocr._claim_next_job() is None


def test_independent_processes_cannot_claim_same_job(queue_db):
    job_id = submit()["jobId"]
    code = "import json; from app.services.ocr.ocr_service import _claim_next_job; print(json.dumps(_claim_next_job()))"
    processes = [child_process(queue_db, code) for _ in range(2)]
    try:
        claims = [read_child(process) for process in processes]
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                process.communicate(timeout=5)
    claimed = [claim for claim in claims if claim is not None]
    assert len(claimed) == 1 and claimed[0]["id"] == job_id


def test_concurrent_submissions_enforce_global_capacity_and_remove_rejected_file(queue_db, monkeypatch):
    monkeypatch.setattr(ocr.settings, "ocr_max_pending_jobs", 1)
    barrier = Barrier(2)
    save = ocr._save_upload

    def save_together(file):
        image = save(file)
        barrier.wait(timeout=5)
        return image

    def attempt(owner):
        try:
            return submit(owner)
        except ocr.OcrCapacityError:
            return None

    monkeypatch.setattr(ocr, "_save_upload", save_together)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(attempt, ["owner-a", "owner-b"]))
    assert sum(response is not None for response in responses) == 1
    with database.SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(OcrJobORM)) == 1
        assert session.scalar(select(func.count()).select_from(UploadAssetORM)) == 1
    assert len(list(Path(ocr.settings.ocr_output_dir).iterdir())) == 1


def test_failed_commit_rolls_back_job_asset_and_image(queue_db):
    factory = database.SessionLocal

    def fail_commit(session):
        if any(isinstance(item, OcrJobORM) for item in session.new):
            raise RuntimeError("fixture transaction failure")

    event.listen(factory, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="fixture transaction failure"):
            submit()
    finally:
        event.remove(factory, "before_commit", fail_commit)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(OcrJobORM)) == 0
        assert session.scalar(select(func.count()).select_from(UploadAssetORM)) == 0
    output_dir = Path(ocr.settings.ocr_output_dir)
    assert output_dir.exists() and list(output_dir.iterdir()) == []


def test_expired_lease_cannot_publish_even_before_reclaim_and_retries_are_bounded(queue_db):
    job_id = submit()["jobId"]
    for attempt in range(ocr.MAX_OCR_ATTEMPTS):
        claim = ocr._claim_next_job()
        assert claim["id"] == job_id
        expire(claim)
        assert not ocr._finish_claimed_job(claim, '{"texts":["late"]}')
    assert ocr._claim_next_job() is None
    result = ocr.get_scan_job(job_id, "owner-a")
    assert result["status"] == "failed"
    assert "result" not in result
    next_id = submit()["jobId"]
    assert ocr._claim_next_job()["id"] == next_id


def test_jobs_and_assets_stay_in_selected_member(queue_db):
    token = CURRENT_MEMBER.set(MemberScope("owner-a", "child-a"))
    try:
        job_id = submit()["jobId"]
        assert ocr.get_scan_job(job_id, "owner-a")["status"] == "queued"
        with database.SessionLocal() as session:
            assert session.scalar(select(UploadAssetORM)).member_id == "child-a"
    finally:
        CURRENT_MEMBER.reset(token)
    for owner in ("owner-a", "owner-b", ""):
        with pytest.raises(KeyError):
            ocr.get_scan_job(job_id, owner)


def test_retention_keeps_newest_results_and_preserves_active_jobs_and_uploads(queue_db, monkeypatch):
    monkeypatch.setattr(ocr, "MAX_RETAINED_OCR_JOBS", 2)
    queued_id = submit()["jobId"]
    with database.SessionLocal.begin() as session:
        queued = session.get(OcrJobORM, queued_id)
        now = ocr._db_now(session)
        for index, age in enumerate([timedelta(hours=25), timedelta(minutes=3), timedelta(minutes=2), timedelta(minutes=1)]):
            session.add(OcrJobORM(id=f"terminal-{index}", owner_id=queued.owner_id, member_id=queued.member_id,
                                  source_type=queued.source_type, image_filename=queued.image_filename,
                                  original_filename=queued.original_filename, status="succeeded", created_at=now - age,
                                  completed_at=now - age, lease_token="", attempts=1, result_json="{}", error=""))
    with pytest.raises(KeyError):
        ocr.get_scan_job("terminal-0", "owner-a")
    with ocr._queue_transaction() as session:
        ocr._prune_ocr_jobs_db(session)
    with database.SessionLocal() as session:
        assert set(session.scalars(select(OcrJobORM.id))) == {queued_id, "terminal-2", "terminal-3"}
        assert session.scalar(select(func.count()).select_from(UploadAssetORM)) == 1
    assert len(list(Path(ocr.settings.ocr_output_dir).iterdir())) == 1


def test_shutdown_requeues_inflight_job_and_restart_completes_it(queue_db, monkeypatch):
    from app.services.ocr import ocr_process

    job_id = submit()["jobId"]
    entered, release, completed = Event(), Event(), Event()
    output_dirs = []
    finish = ocr._finish_claimed_job

    def scan(image, original, kind, output_dir):
        output_dirs.append(output_dir)
        entered.set()
        assert release.wait(timeout=5)
        return {"texts": ["fixture"], "storedFile": str(image), "outputDir": str(output_dir)}

    def record_completion(*args, **kwargs):
        result = finish(*args, **kwargs)
        completed.set()
        return result

    monkeypatch.setattr(ocr, "_scan_image_path", scan)
    monkeypatch.setattr(ocr_process, "shutdown_ocr_workers", release.set)
    monkeypatch.setattr(ocr, "_finish_claimed_job", record_completion)
    ocr.start_scan_job_worker()
    assert entered.wait(timeout=5)
    ocr.shutdown_scan_job_worker()
    assert ocr.get_scan_job(job_id, "owner-a")["status"] == "queued"
    ocr.start_scan_job_worker()
    assert completed.wait(timeout=5)
    ocr.shutdown_scan_job_worker()
    result = ocr.get_scan_job(job_id, "owner-a")
    assert result["status"] == "succeeded"
    assert result["result"]["storedFile"].startswith("/api/upload/assets/")
    assert result["result"]["outputDir"] == ""
    assert len(output_dirs) == 2 and output_dirs[0] != output_dirs[1]


def test_dispatch_retries_transient_database_failure(queue_db, monkeypatch, caplog):
    job_id = submit()["jobId"]
    claim_next, finish = ocr._claim_next_job, ocr._finish_claimed_job
    completed = Event()
    calls = 0

    def flaky_claim():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OperationalError("fixture", {}, RuntimeError("temporarily unavailable"))
        return claim_next()

    def record_completion(*args, **kwargs):
        result = finish(*args, **kwargs)
        completed.set()
        return result

    monkeypatch.setattr(ocr, "_claim_next_job", flaky_claim)
    monkeypatch.setattr(ocr, "_scan_image_path", lambda *args, **kwargs: {"texts": []})
    monkeypatch.setattr(ocr, "_finish_claimed_job", record_completion)
    ocr.start_scan_job_worker()
    assert completed.wait(timeout=6)
    ocr.shutdown_scan_job_worker()
    assert "database operation failed" in caplog.text
    assert ocr.get_scan_job(job_id, "owner-a")["status"] == "succeeded"


def test_oversized_result_fails_explicitly_without_persisting_partial_payload(queue_db, monkeypatch, caplog):
    job_id = submit()["jobId"]
    monkeypatch.setattr(ocr, "MAX_OCR_RESULT_BYTES", 100)
    monkeypatch.setattr(ocr, "_scan_image_path", lambda *args, **kwargs: {"texts": ["x" * 200]})
    ocr._run_persisted_job(ocr._claim_next_job())
    result = ocr.get_scan_job(job_id, "owner-a")
    assert result["status"] == "failed"
    assert "result" not in result
    assert "persistence size limit" in caplog.text
