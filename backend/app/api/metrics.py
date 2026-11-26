import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select

from app.core.config import settings
from app.core.observability import http_metrics
from app.db.models import AiSessionORM, OcrJobORM
from app.db.notification_models import NotificationOutboxORM

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request):
    if not settings.metrics_token:
        raise HTTPException(404, "Not found")
    supplied = request.headers.get("authorization", "")
    if not hmac.compare_digest(supplied.encode(), ("Bearer " + settings.metrics_token).encode()):
        raise HTTPException(401, "Metrics authentication required")
    from app.db.session import SessionLocal

    lines = http_metrics()
    from app.services.ai.web_search_service import metrics as search_metrics
    lines.extend(search_metrics())
    with SessionLocal() as session:
        for model, name, states in (
            (OcrJobORM, "health_ocr_jobs", ("queued", "processing", "succeeded", "failed")),
            (NotificationOutboxORM, "health_notifications", ("pending", "retry", "preparing", "sending", "accepted", "unknown", "failed", "cancelled")),
        ):
            counts = dict(session.execute(select(model.status, func.count()).group_by(model.status)).all())
            lines.append(f"# TYPE {name} gauge")
            lines.extend(f'{name}{{status="{state}"}} {counts.get(state, 0)}' for state in states)
        active = session.scalar(select(func.count()).select_from(AiSessionORM).where(
            AiSessionORM.expires_at > datetime.now(timezone.utc).replace(tzinfo=None)))
        lines.extend(["# TYPE health_ai_sessions_active gauge", f"health_ai_sessions_active {active}"])
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        oldest = session.scalar(select(func.min(OcrJobORM.created_at)).where(OcrJobORM.status == "queued"))
        age = max(0, (now - oldest).total_seconds()) if oldest else 0
        lines.extend(["# TYPE health_ocr_oldest_queued_seconds gauge", f"health_ocr_oldest_queued_seconds {age:.3f}"])
        recent_unknown = session.scalar(select(func.count()).select_from(NotificationOutboxORM).where(
            NotificationOutboxORM.status == "unknown", NotificationOutboxORM.updated_at > now - __import__("datetime").timedelta(hours=1)))
        lines.extend(["# TYPE health_notifications_recent_unknown gauge", f"health_notifications_recent_unknown {recent_unknown}"])
        pool = session.get_bind().pool
        checkedout = getattr(pool, "checkedout", None)
        if callable(checkedout):
            lines.extend(["# TYPE health_db_connections_checked_out gauge", f"health_db_connections_checked_out {checkedout()}"])
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
