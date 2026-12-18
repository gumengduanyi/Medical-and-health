from __future__ import annotations

import json
import logging
import math
import re
import shutil
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from fastapi import UploadFile
from sqlalchemy import and_, delete, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.member_scope import CURRENT_MEMBER, self_member_id
from app.db.models import OcrJobORM, OcrQueueLockORM, UploadAssetORM
from app.schemas.models import (
    MedicalRecord,
    MedicalRecordItem,
    Medicine,
    OcrConfirmRequest,
    OcrConfirmResponse,
)
from app.services.platform import data_store
from app.services.ocr.medicine_fields import (
    _MEDICINE_MULTI_MESSAGE, _extract_medicine_fields, _medicine_display_name, _medicine_strength_value,
)
from app.services.ocr.report_fields import (
    _extract_report_fields, _extract_table_fields, _fields_from_table_html, _table_html_from_geometry,
)
from app.services.ocr.ocr_process import run_resident_ocr
from app.services.platform.upload_service import detect_image_type


class OcrCapacityError(RuntimeError):
    pass


MAX_RETAINED_OCR_JOBS = 500
MAX_USER_PENDING_JOBS = 5  # 单用户最多待处理任务数
OCR_JOB_RETENTION = timedelta(hours=24)
MAX_OCR_ATTEMPTS = 3
MAX_OCR_RESULT_BYTES = 8 * 1024 * 1024
MAX_OCR_IMAGE_SIZE = 15 * 1024 * 1024
logger = logging.getLogger(__name__)
OCR_WORKER_STOP = Event()
OCR_WORKER_THREAD: Thread | None = None
OCR_WORKER_LOCK = Lock()
OCR_EXTENSIONS = {
    "jpeg": ".jpg",
    "png": ".png",
    "gif": ".gif",
    "webp": ".webp",
    "heic": ".heic",
}


def _safe_filename(name: str | None, detected_type: str = "jpeg") -> str:
    suffix = Path(name or "upload.jpg").suffix.lower()
    expected = OCR_EXTENSIONS.get(detected_type, ".jpg")
    allowed = {expected, ".jpeg" if expected == ".jpg" else expected}
    if suffix not in allowed:
        suffix = expected
    return f"ocr_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{suffix}"


def _save_upload(file: UploadFile | None) -> Path:
    if file is None:
        raise ValueError("请上传需要识别的图片")

    content = file.file.read()
    if not content:
        raise ValueError("上传的图片为空")
    if len(content) > MAX_OCR_IMAGE_SIZE:
        raise ValueError("图片大小不能超过 15MB")

    # 安全检查
    from app.core.file_security import validate_image_file
    try:
        validate_image_file(content, file.filename or "unknown")
    except ValueError as e:
        logger.warning(f"文件上传安全检查失败: {e}")
        raise

    detected_type = detect_image_type(content)
    if detected_type is None:
        raise ValueError("仅支持有效图片文件")

    output_dir = Path(settings.ocr_output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    image_path = output_dir / _safe_filename(file.filename, detected_type)
    image_path.write_bytes(content)
    return image_path


def _run_ppstructure(image_path: Path, source_type: str = "report", output_dir: Path | None = None) -> dict[str, Any]:
    output_dir = output_dir or image_path.parent / f"{image_path.stem}_structure"
    return run_resident_ocr(settings.ocr_python, "report", image_path, output_dir, {
        "max_side": settings.ocr_max_side, "max_pixels": settings.ocr_max_image_pixels,
        "save_engine_result": settings.ocr_save_engine_result,
        "use_orientation": settings.ocr_use_orientation,
        "use_unwarping": settings.ocr_use_unwarping, "use_tables": source_type != "medicine",
        "cpu_threads": settings.ocr_cpu_threads,
    }, settings.ocr_timeout_seconds)


def _extract_texts(page: dict[str, Any]) -> list[str]:
    ocr = page.get("overall_ocr_res", {})
    texts = ocr.get("rec_texts", [])
    boxes = ocr.get("rec_boxes", [])
    if len(boxes) == len(texts) and all(
        isinstance(box, (list, tuple)) and len(box) == 4
        and all(isinstance(value, (int, float)) for value in box)
        and box[2] > box[0] and box[3] > box[1] for box in boxes
    ):
        rows: list[list[int]] = []
        for index in sorted(range(len(texts)), key=lambda i: (boxes[i][1] + boxes[i][3]) / 2):
            box = boxes[index]
            center = (box[1] + box[3]) / 2
            if rows:
                anchor = boxes[rows[-1][0]]
                anchor_center = (anchor[1] + anchor[3]) / 2
                same_row = abs(center - anchor_center) <= min(box[3] - box[1], anchor[3] - anchor[1]) * 0.5
            else:
                same_row = False
            if same_row:
                rows[-1].append(index)
            else:
                rows.append([index])
        texts = [texts[i] for row in rows for i in sorted(row, key=lambda i: boxes[i][0])]
    cleaned: list[str] = []
    for text in texts:
        value = re.sub(r"\s+", " ", str(text)).strip()
        if value:
            cleaned.append(value)
    return cleaned


def _normalise_generated_html(output_dir: str) -> None:
    style = """
<meta charset="utf-8"><style>
body { margin: 24px; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; color: #17231F; }
table { border-collapse: collapse; min-width: 860px; width: 100%; }
th, td { border: 1px solid #DDE7E1; padding: 10px 12px; text-align: left; }
th { background: #E1F3ED; color: #0E7F72; font-weight: 600; }
tr:nth-child(even) td { background: #F7FBF9; }
</style>""".strip()
    for html_path in Path(output_dir).rglob("*.html"):
        content = html_path.read_text(encoding="utf-8")
        if "<meta charset=" not in content and "<html><body>" in content:
            content = content.replace("<html><body>", f"<html><head>{style}</head><body>", 1)
        html_path.write_text(content, encoding="utf-8")


def _extract_ocr_scores(page: dict[str, Any]) -> list[float]:
    scores = page.get("overall_ocr_res", {}).get("rec_scores", [])
    values = []
    for score in scores:
        try:
            values.append(float(score))
        except (TypeError, ValueError):
            continue
    return values


def _extract_layout_boxes(page: dict[str, Any]) -> list[dict[str, Any]]:
    boxes = page.get("layout_det_res", {}).get("boxes", [])
    return [
        {
            "label": str(item.get("label", "")),
            "score": round(float(item.get("score", 0.0)), 3),
            "coordinate": item.get("coordinate", []),
        }
        for item in boxes
        if isinstance(item, dict)
    ]


MEDICINE_FALLBACK_ROTATIONS = (90, 270, 180)
MEDICINE_MIN_RETRY_SECONDS = 15.0


def _run_text_ocr(image_path: Path, output_dir: Path | None = None, rotation: int = 0,
                  timeout: float | None = None) -> dict[str, Any]:
    output_dir = output_dir or image_path.parent / f"{image_path.stem}_ocr"
    extra = {"rotation": rotation} if rotation else {}
    return run_resident_ocr(settings.ocr_python, "medicine", image_path, output_dir, {
        "max_side": settings.ocr_max_side, "max_pixels": settings.ocr_max_image_pixels,
        "save_engine_result": settings.ocr_save_engine_result,
        "use_orientation": settings.ocr_medicine_use_orientation,
        "crop_model": settings.ocr_medicine_crop_model,
        "cpu_threads": settings.ocr_cpu_threads,
    }, settings.ocr_medicine_timeout_seconds if timeout is None else timeout, **extra)


def _medicine_identity(texts: list[str], page: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    extracted = _extract_medicine_fields(texts, page)
    conflict = any(field.get("reviewReason") == "multiple_medicine_names" for field in extracted)
    selected_name = next((field for label in ("通用名称", "药品名称", "商品名称")
                          for field in extracted if field.get("label") == label), None)
    fields = ([{"label": "药品名称", "value": selected_name["value"], "status": "pending"}]
              if selected_name is not None and not conflict else [])
    if fields:
        for output_label, aliases in (
            ("规格", ("规格",)),
            ("生产厂家", ("生产企业", "生产厂家", "制造商", "委托生产企业")),
        ):
            candidate = next((field for label in aliases for field in extracted
                              if field.get("label") == label and str(field.get("value", "")).strip()), None)
            if candidate is not None:
                fields.append({"label": output_label, "value": candidate["value"], "status": "pending"})
    return fields, conflict


def _medicine_identity_score(fields: list[dict[str, Any]], page: dict[str, Any]) -> float:
    ocr = page.get("overall_ocr_res", {})
    if not isinstance(ocr, dict):
        return 0.0
    texts, scores = ocr.get("rec_texts", []), ocr.get("rec_scores", [])
    if not fields or not isinstance(texts, list) or not isinstance(scores, list) or len(texts) != len(scores):
        return 0.0
    field_scores = []
    for field in fields:
        value = re.sub(r"\s+", "", field["value"]).casefold()
        matches = [float(score) for text, score in zip(texts, scores)
                   if isinstance(text, str) and isinstance(score, (int, float))
                   and not isinstance(score, bool) and math.isfinite(score) and 0 <= score <= 1
                   and value in re.sub(r"\s+", "", text).casefold()]
        if not matches:
            return 0.0
        field_scores.append(max(matches))
    return sum(field_scores) / len(field_scores)


def _scan_medicine_with_rotation(image_path: Path, output_dir: Path | None):
    """Rank right-angle retries within one budget without mixing conflicting names."""
    deadline = time.monotonic() + settings.ocr_medicine_timeout_seconds
    kwargs = {} if output_dir is None else {"output_dir": output_dir}
    result = _run_text_ocr(image_path, **kwargs)
    page = (result["raw"] or [{}])[0]
    texts = _extract_texts(page)
    fields, conflict = _medicine_identity(texts, page)
    rotation = 0
    if fields or conflict:
        return result, page, texts, fields, conflict, rotation, False
    best = result, page, texts, fields, conflict, rotation, False
    best_rank = (0, 0.0)
    names: set[str] = set()
    for candidate in MEDICINE_FALLBACK_ROTATIONS:
        remaining = deadline - time.monotonic()
        if remaining < MEDICINE_MIN_RETRY_SECONDS:
            logger.info("Medicine OCR rotation fallback stopped: time budget exhausted")
            break
        try:
            retry = _run_text_ocr(image_path, rotation=candidate, timeout=remaining, **kwargs)
        except Exception:
            logger.warning("Medicine OCR rotation %s failed; keeping best completed result", candidate, exc_info=True)
            break
        retry_page = (retry["raw"] or [{}])[0]
        retry_texts = _extract_texts(retry_page)
        retry_fields, retry_conflict = _medicine_identity(retry_texts, retry_page)
        if retry_conflict:
            return retry, retry_page, retry_texts, [], True, candidate, False
        if not retry_fields:
            continue
        names.add(re.sub(r"\s+", "", retry_fields[0]["value"]).casefold())
        if len(names) > 1:
            return retry, retry_page, retry_texts, [], True, candidate, True
        score = _medicine_identity_score(retry_fields, retry_page)
        rank = (sum(2 if field["label"] == "药品名称" else 1 for field in retry_fields), score)
        if rank > best_rank:
            best = retry, retry_page, retry_texts, retry_fields, False, candidate, False
            best_rank = rank
        if len(retry_fields) >= 2 and score >= 0.90:
            break
    return best


def _scan_image_path(image_path: Path, original_filename: str = "", source_type: str = "report",
                     output_dir: Path | None = None) -> dict[str, Any]:
    rotation = 0
    rotation_conflict = False
    if source_type == "medicine":
        result, page, texts, fields, medicine_conflict, rotation, rotation_conflict = _scan_medicine_with_rotation(
            image_path, output_dir)
    else:
        result = (_run_ppstructure(image_path) if output_dir is None
                  else _run_ppstructure(image_path, output_dir=output_dir))
        pages = result["raw"]
        page = pages[0] if pages else {}
        texts = _extract_texts(page)
    ocr_scores = _extract_ocr_scores(page)
    boxes = _extract_layout_boxes(page)
    table_scores = [box["score"] for box in boxes if box["label"] == "table"]
    if source_type != "medicine":
        fields = _extract_table_fields(page, result["output_dir"])
        text_fields = _extract_report_fields(texts)
        if fields:
            for field in fields:
                matches = [candidate for candidate in text_fields
                           if candidate["label"] == field["label"] and candidate["value"] == field["value"]]
                if len(matches) == 1 and matches[0].get("flag"):
                    if not field["flag"]:
                        field["flag"] = matches[0]["flag"]
                        field["flagSource"] = "ocr_text"
                        field["status"] = "warning"
                    elif field["flag"] != matches[0]["flag"]:
                        field["flagNeedsReview"] = True
        else:
            fields = text_fields
    score_groups = [score for score in ocr_scores if score > 0]
    if score_groups:
        confidence = round(sum(score_groups) / len(score_groups) * 100)
    elif table_scores:
        confidence = round(sum(table_scores) / len(table_scores) * 100)
    else:
        confidence = 0

    if source_type != "medicine":
        _normalise_generated_html(result["output_dir"])
    response = {
        "id": image_path.stem,
        "sourceType": source_type,
        "confidence": confidence,
        "fields": fields,
        "texts": texts,
        "localRecognition": page.get("localRecognition", []) if source_type == "medicine" else [],
        "layout": boxes,
        "ocrScores": [round(score, 3) for score in ocr_scores[:200]],
        "page": {
            "width": page.get("width"),
            "height": page.get("height"),
            "angle": page.get("doc_preprocessor_res", {}).get("angle"),
            "rotation": rotation,
        },
        "file": original_filename or image_path.name,
        "storedFile": str(image_path),
        "outputDir": result["output_dir"],
        "message": (
            "不同方向识别出的药名不一致，请把药盒正面朝上重新拍摄。" if rotation_conflict
            else _MEDICINE_MULTI_MESSAGE if source_type == "medicine" and medicine_conflict
            else (("已提取药名及可识别的规格、厂家候选，请对照药盒核对；缺失项及其他信息请手动填写。" if fields
                   else "未能可靠提取药盒药名，请单独拍摄药盒正面或手动填写。") if source_type == "medicine"
                  else "PaddleOCR PPStructureV3 识别完成，请核对后再入库。")
        ),
    }
    if source_type == "medicine":
        if rotation:
            response["message"] += f"已自动旋转 {rotation}° 识别，请核对。"
        response.update(extractionScope="medicine_identity", needsReview=True,
                        reviewReason="multiple_medicine_names" if medicine_conflict else ("" if fields else "name_not_found"))
    return response


def scan_upload(file: UploadFile, source_type: str = "report") -> dict[str, Any]:
    image_path = _save_upload(file)
    return _scan_image_path(image_path, file.filename or image_path.name, source_type)


def _db_now(session: Session) -> datetime:
    clock = func.utc_timestamp() if session.get_bind().dialect.name == "mysql" else func.current_timestamp()
    return session.scalar(select(clock))


def _db_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def _queue_transaction():
    from app.db.session import SessionLocal
    with SessionLocal.begin() as session:
        # SQLite ignores FOR UPDATE; take its writer lock before reading capacity or leases.
        if session.get_bind().dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            if session.get(OcrQueueLockORM, 1) is None:
                session.add(OcrQueueLockORM(id=1))
                session.flush()
        else:
            if session.get(OcrQueueLockORM, 1, with_for_update=True) is None:
                raise RuntimeError("OCR queue lock is missing; run the database migrations")
            session.execute(select(OcrQueueLockORM.id).where(OcrQueueLockORM.id == 1).with_for_update())
        yield session


def _public_job(job: OcrJobORM) -> dict[str, Any]:
    payload = {
        "jobId": job.id,
        "status": job.status,
        "sourceType": job.source_type,
        "createdAt": _db_iso(job.created_at),
        "startedAt": _db_iso(job.started_at),
        "completedAt": _db_iso(job.completed_at),
        "message": {
            "queued": "OCR 任务已创建",
            "processing": "OCR 识别中",
            "succeeded": "OCR 识别完成",
            "failed": "OCR 识别失败",
        }.get(job.status, "OCR 任务状态未知"),
    }
    if job.result_json:
        payload["result"] = json.loads(job.result_json)
    if job.error:
        payload["error"] = job.error
    return payload


def _queue_capacity_available(session: Session, owner_id: str = "") -> bool:
    """检查全局队列容量和用户级队列限制"""
    active = session.scalar(select(func.count()).select_from(OcrJobORM).where(
        OcrJobORM.status.in_(("queued", "processing"))))
    if active >= settings.ocr_max_pending_jobs:
        return False
    # 用户级队列限制
    if owner_id:
        user_pending = session.scalar(select(func.count()).where(
            OcrJobORM.owner_id == owner_id, OcrJobORM.status.in_(("queued", "processing"))))
        if user_pending >= MAX_USER_PENDING_JOBS:
            return False
    return True


def _prune_ocr_jobs_db(session: Session) -> None:
    session.flush()
    terminal = OcrJobORM.status.in_(("succeeded", "failed"))
    session.execute(delete(OcrJobORM).where(terminal,
                    OcrJobORM.completed_at <= _db_now(session) - OCR_JOB_RETENTION))
    while old_ids := list(session.scalars(select(OcrJobORM.id).where(terminal)
                            .order_by(OcrJobORM.completed_at.desc(), OcrJobORM.id.desc())
                            .offset(MAX_RETAINED_OCR_JOBS).limit(MAX_RETAINED_OCR_JOBS))):
        session.execute(delete(OcrJobORM).where(OcrJobORM.id.in_(old_ids)))


def _claim_next_job() -> dict[str, Any] | None:
    with _queue_transaction() as session:
        now = _db_now(session)
        processing = OcrJobORM.status == "processing"
        active = session.scalar(select(func.count()).select_from(OcrJobORM).where(
            processing, OcrJobORM.lease_until > now))
        if active >= settings.ocr_max_pending_jobs:
            return None
        session.execute(delete(OcrJobORM).where(
            OcrJobORM.status.in_(("succeeded", "failed")),
            OcrJobORM.completed_at <= now - OCR_JOB_RETENTION))
        expired = and_(processing, or_(OcrJobORM.lease_until <= now, OcrJobORM.lease_until.is_(None)))
        exhausted = list(session.scalars(select(OcrJobORM).where(expired, OcrJobORM.attempts >= MAX_OCR_ATTEMPTS)))
        for job in exhausted:
            job.status = "failed"
            job.error = "OCR 任务多次中断，请重新上传"
            job.completed_at = now
            job.lease_until = None
            job.lease_token = ""
        session.flush()
        job = session.scalar(select(OcrJobORM).where(or_(OcrJobORM.status == "queued", expired))
                             .order_by(OcrJobORM.created_at, OcrJobORM.id).limit(1))
        if job is None:
            return None
        asset = session.get(UploadAssetORM, job.image_filename)
        if asset is None:
            job.status = "failed"
            job.error = "OCR 上传资产不存在"
            job.completed_at = now
            job.lease_until = None
            job.lease_token = ""
            return None
        token = uuid.uuid4().hex
        timeout = settings.ocr_medicine_timeout_seconds if job.source_type == "medicine" else settings.ocr_timeout_seconds
        job.status = "processing"
        job.started_at = now
        job.lease_until = now + timedelta(seconds=timeout + 60)
        job.lease_token = token
        job.attempts += 1
        return {"id": job.id, "token": token, "image_path": job.image_filename,
                "original_filename": job.original_filename, "source_type": job.source_type}


def _finish_claimed_job(claim: dict[str, Any], result_json: str = "", error: str = "") -> bool:
    with _queue_transaction() as session:
        now = _db_now(session)
        job = session.scalar(select(OcrJobORM).where(
            OcrJobORM.id == claim["id"], OcrJobORM.lease_token == claim["token"],
            OcrJobORM.status == "processing", OcrJobORM.lease_until > now))
        if job is None:
            logger.warning("Discarding stale OCR result for job %s", claim["id"])
            return False
        job.completed_at = now
        job.lease_until = None
        job.lease_token = ""
        if error:
            job.status = "failed"
            job.error = error[:255]
        else:
            job.status = "succeeded"
            job.result_json = result_json
            job.error = ""
        _prune_ocr_jobs_db(session)
    return True


def _release_claim(claim: dict[str, Any]) -> None:
    with _queue_transaction() as session:
        job = session.scalar(select(OcrJobORM).where(
            OcrJobORM.id == claim["id"], OcrJobORM.lease_token == claim["token"],
            OcrJobORM.status == "processing"))
        if job is not None:
            job.status = "queued"
            job.lease_token = ""
            job.lease_until = None
            job.attempts -= 1


def _run_persisted_job(claim: dict[str, Any]) -> None:
    image_path = Path(settings.ocr_output_dir) / claim["image_path"]
    output_dir = image_path.parent / f"{image_path.stem}_{claim['token']}"
    error = ""
    result_json = ""
    try:
        result = _scan_image_path(image_path, claim["original_filename"], claim["source_type"], output_dir=output_dir)
        result["storedFile"] = f"{settings.api_prefix}/upload/assets/{image_path.name}"
        result["outputDir"] = ""
        result_json = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(result_json.encode("utf-8")) > MAX_OCR_RESULT_BYTES:
            raise ValueError("OCR result exceeds the persistence size limit")
    except Exception:
        logger.exception("OCR job %s failed", claim["id"])
        error = "OCR 识别失败，请重新上传或手动填写"
    finally:
        try:
            shutil.rmtree(output_dir)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove temporary OCR output for job %s", claim["id"], exc_info=True)
    if OCR_WORKER_STOP.is_set():
        _release_claim(claim)
    else:
        _finish_claimed_job(claim, result_json, error)


def _job_dispatch_loop() -> None:
    last_pruned = time.monotonic()
    while not OCR_WORKER_STOP.is_set():
        try:
            if time.monotonic() - last_pruned >= 60:
                with _queue_transaction() as session:
                    _prune_ocr_jobs_db(session)
                last_pruned = time.monotonic()
            claim = _claim_next_job()
            if claim is None:
                OCR_WORKER_STOP.wait(0.5)
            elif OCR_WORKER_STOP.is_set():
                _release_claim(claim)
            else:
                _run_persisted_job(claim)
        except SQLAlchemyError:
            logger.exception("OCR queue database operation failed; leases will recover unfinished jobs")
            OCR_WORKER_STOP.wait(2)


def start_scan_job_worker() -> None:
    global OCR_WORKER_THREAD
    with OCR_WORKER_LOCK:
        if OCR_WORKER_THREAD is not None and OCR_WORKER_THREAD.is_alive():
            if OCR_WORKER_STOP.is_set():
                raise RuntimeError("Previous OCR queue worker is still stopping")
            return
        with _queue_transaction() as session:
            _prune_ocr_jobs_db(session)
        OCR_WORKER_STOP.clear()
        OCR_WORKER_THREAD = Thread(target=_job_dispatch_loop, name="ocr-queue", daemon=True)
        OCR_WORKER_THREAD.start()


def shutdown_scan_job_worker() -> None:
    global OCR_WORKER_THREAD
    from app.services.ocr.ocr_process import shutdown_ocr_workers
    with OCR_WORKER_LOCK:
        thread = OCR_WORKER_THREAD
        OCR_WORKER_STOP.set()
        shutdown_ocr_workers()
        if thread is not None:
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("OCR queue worker did not stop within 10 seconds")
        OCR_WORKER_THREAD = None


def submit_scan_job(file: UploadFile | None, source_type: str = "report", owner_id: str = "") -> dict[str, Any]:
    if not owner_id:
        raise ValueError("OCR 上传需要已登录用户")
    if source_type not in {"report", "medicine"}:
        raise ValueError("不支持的 OCR 图片类型")
    scope = CURRENT_MEMBER.get()
    if scope is not None and scope.owner_id != owner_id:
        raise PermissionError("Account does not match selected member")
    member_id = scope.member_id if scope is not None else self_member_id(owner_id)
    if file is not None and len(file.filename or "") > 255:
        raise ValueError("图片文件名过长")
    with _queue_transaction() as session:
        if not _queue_capacity_available(session, owner_id):
            raise OcrCapacityError("OCR 任务队列已满或您有过多待处理任务，请稍后重试")
    image_path = None
    try:
        image_path = _save_upload(file)
        job_id = uuid.uuid4().hex
        with _queue_transaction() as session:
            if not _queue_capacity_available(session, owner_id):
                raise OcrCapacityError("OCR 任务队列已满或您有过多待处理任务，请稍后重试")
            session.add(UploadAssetORM(
                id=image_path.name, owner_id=owner_id, filename=image_path.name,
                url=f"{settings.api_prefix}/upload/assets/{image_path.name}",
                size=image_path.stat().st_size, content_type="image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else f"image/{image_path.suffix.lstrip('.')}",
                content=image_path.read_bytes() if source_type == "medicine" else None,
            ))
            session.flush()
            job = OcrJobORM(id=job_id, owner_id=owner_id, member_id=member_id,
                                  source_type=source_type, image_filename=image_path.name,
                                  original_filename=file.filename or image_path.name, status="queued",
                                  created_at=_db_now(session), lease_token="", attempts=0, result_json="", error="")
            session.add(job)
            response = _public_job(job)
    except Exception:
        if image_path is not None:
            image_path.unlink(missing_ok=True)
        raise
    return response


def get_scan_job(job_id: str, owner_id: str) -> dict[str, Any]:
    from app.db.session import SessionLocal
    scope = CURRENT_MEMBER.get()
    member_id = scope.member_id if scope is not None else self_member_id(owner_id)
    with SessionLocal() as session:
        job = session.scalar(select(OcrJobORM).where(OcrJobORM.id == job_id,
                             OcrJobORM.owner_id == owner_id, OcrJobORM.member_id == member_id))
        if (not owner_id or scope is not None and scope.owner_id != owner_id or job is None
                or job.completed_at is not None and job.completed_at <= _db_now(session) - OCR_JOB_RETENTION):
            raise KeyError(job_id)
        return _public_job(job)


def _field_value(fields: list[dict[str, Any]], labels: tuple[str, ...]) -> str:
    for field in fields:
        label = str(field.get("label", ""))
        if any(name in label for name in labels):
            return str(field.get("value", "")).strip()
    return ""


def _record_content(payload: OcrConfirmRequest) -> str:
    lines = []
    for field in payload.fields:
        label = str(field.get("label", "")).strip()
        value = str(field.get("value", "")).strip()
        reference = str(field.get("reference", "")).strip()
        status = str(field.get("status", "")).strip()
        if label and value:
            suffix = f"，参考范围 {reference}" if reference else ""
            warning = "，需关注" if status == "warning" else ""
            lines.append(f"{label}：{value}{suffix}{warning}")
    if not lines and payload.texts:
        lines = payload.texts[:20]

    source_note = f"来源图片：{payload.stored_file}" if payload.stored_file else "来源：OCR 上传识别"
    return "；".join(lines + [source_note])


def _record_items(payload: OcrConfirmRequest) -> list[MedicalRecordItem]:
    items: list[MedicalRecordItem] = []
    for field in payload.fields:
        label = str(field.get("label", "")).strip()
        value = str(field.get("value", "")).strip()
        if not label or not value or label == "识别文本":
            continue
        items.append(
            MedicalRecordItem(
                label=label,
                value=value,
                unit=str(field.get("unit", "")).strip(),
                reference=str(field.get("reference", "")).strip(),
                status=str(field.get("status", "normal")).strip() or "normal",
            )
        )
    return items


def confirm_ocr_result(payload: OcrConfirmRequest, owner_id: str = "") -> OcrConfirmResponse:
    source_type = payload.source_type
    if not payload.confirmed:
        raise ValueError("请先确认 OCR 字段后再归档")
    if not payload.fields and not payload.texts:
        raise ValueError("没有可确认的 OCR 结果")
    if source_type == "medicine":
        if payload.review_reason == "multiple_medicine_names" or any(field.get("reviewReason") == "multiple_medicine_names" for field in payload.fields):
            raise ValueError(_MEDICINE_MULTI_MESSAGE)
        joined_text = " ".join(payload.texts)
        name = _field_value(payload.fields, ("药品名称", "通用名称", "商品名称"))
        if not name:
            raise ValueError("请核对并填写药品名称后再归档")
        if not owner_id:
            raise ValueError("药品归档需要已登录用户")
        from app.services.medicines import medicine_management
        medicine = medicine_management.create_medicine(
            owner_id, Medicine(
                name=name[:80],
                dose=_field_value(payload.fields, ("用法用量", "用法", "用量")),
                specification=_field_value(payload.fields, ("规格",)),
                batch_number=_field_value(payload.fields, ("批号", "产品批号")),
                manufacturer=_field_value(payload.fields, ("生产企业", "生产厂家", "上市许可持有人", "委托生产企业", "制造商")),
                approval_number=_field_value(payload.fields, ("批准文号",)),
                stock=0,
                expire=_field_value(payload.fields, ("有效期",)),
                risk=f"OCR 确认入库，原文：{joined_text[:120]}",
                imagePath=payload.stored_file,
                ocrOutputDir=payload.output_dir,
            )
        )
        message = "OCR 药品已确认入库；说明书候选仍需单独审核和导入。"
        return OcrConfirmResponse(
            sourceType="medicine",
            medicine=medicine,
            message=message,
        )

    from datetime import date
    try:
        record_date = date.fromisoformat(payload.record_date).isoformat()
    except ValueError as exc:
        raise ValueError("请核对检查日期，使用 YYYY-MM-DD") from exc
    title = payload.title or "OCR 识别报告"
    record = data_store.create_record(
        MedicalRecord(
            owner_id=owner_id,
            title=title[:80],
            date=record_date,
            status="已确认",
            content=_record_content(payload),
            items=_record_items(payload),
        ),
        owner_id=owner_id,
    )
    return OcrConfirmResponse(sourceType=source_type, record=record, message="OCR 报告已确认入库。")