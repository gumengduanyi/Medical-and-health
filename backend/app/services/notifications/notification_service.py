"""Persistent one-shot consent and conservative WeChat subscription outbox.

An API success means WeChat accepted the message, never proof of delivery.
A send with an unknown outcome is terminal and is never automatically resent.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib import error, parse, request

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.models import UserORM
from app.db.notification_models import NotificationOutboxORM, SubscriptionBudgetORM, SubscriptionRequestORM
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)
_token = {"value": "", "expires": 0.0}


def wechat_json(path: str, params: dict, payload: dict | None = None) -> dict:
    url = "https://api.weixin.qq.com/" + path + "?" + parse.urlencode(params)
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with request.urlopen(req, timeout=settings.notification_http_timeout_seconds) as response:
        result = json.loads(response.read())
    if not isinstance(result, dict):
        raise ValueError("Invalid WeChat response")
    return result


def _config() -> tuple[dict, dict]:
    try:
        templates = json.loads(settings.notification_templates)
        fields = json.loads(settings.notification_field_mapping)
        if not isinstance(templates, dict) or not templates or not isinstance(fields, dict):
            return {}, {}
        for kind, template in templates.items():
            mapping = fields.get(kind)
            if (not isinstance(kind, str) or not isinstance(template, str) or not template.strip()
                    or not isinstance(mapping, dict) or not mapping
                    or any(not re.fullmatch(r"(?:thing|time|date|character_string|phrase)\d+", key)
                           or value not in ("title", "time", "message") for key, value in mapping.items())):
                return {}, {}
        return templates, fields
    except (ValueError, TypeError):
        return {}, {}


def is_real_openid(openid: str) -> bool:
    return isinstance(openid, str) and bool(re.fullmatch(r"o[A-Za-z0-9_-]{20,127}", openid))


def configuration_diagnostics() -> list[str]:
    """Return actionable environment-variable errors without exposing secret values."""
    missing = []
    if not settings.wechat_app_id.strip():
        missing.append("WECHAT_APP_ID")
    if not settings.wechat_app_secret.strip():
        missing.append("WECHAT_APP_SECRET")
    try:
        templates = json.loads(settings.notification_templates)
        fields = json.loads(settings.notification_field_mapping)
    except (ValueError, TypeError):
        templates, fields = None, None
    if not isinstance(templates, dict) or not templates:
        missing.append("NOTIFICATION_TEMPLATES (valid non-empty JSON mapping)")
    elif not isinstance(fields, dict) or not fields:
        missing.append("NOTIFICATION_FIELD_MAPPING (valid JSON mapping)")
    elif not _config()[0]:
        missing.append("NOTIFICATION_TEMPLATES / NOTIFICATION_FIELD_MAPPING (invalid template or field mapping)")
    return missing


def availability(openid: str = "") -> dict:
    templates, _ = _config()
    reason = ""
    configuration_errors = configuration_diagnostics()
    if not settings.notifications_enabled:
        reason = "disabled"
    elif configuration_errors:
        reason = "configuration_missing"
    elif not is_real_openid(openid):
        reason = "real_wechat_login_required"
    return {"enabled": not reason, "reason": reason,
            "configuration_errors": configuration_errors if settings.notifications_enabled else [],
            "templates": templates if not reason else {}}


def subscription_status(owner_id: str, openid: str) -> dict:
    result = availability(openid)
    with SessionLocal() as session:
        rows = session.scalars(select(SubscriptionBudgetORM).where(SubscriptionBudgetORM.owner_id == owner_id)).all()
        result["budgets"] = {row.template_id: row.remaining for row in rows}
    return result


def record_subscription(owner_id: str, openid: str, request_id: str, template_id: str, accepted: bool) -> dict:
    state = availability(openid)
    if not state["enabled"]:
        raise HTTPException(409, detail=state["reason"])
    if template_id not in state["templates"].values():
        raise HTTPException(400, detail="未知订阅模板")
    with SessionLocal() as session:
        try:
            session.add(SubscriptionRequestORM(id=uuid.uuid4().hex, owner_id=owner_id, request_id=request_id,
                                               template_id=template_id, accepted=accepted))
            session.flush()
            if accepted:
                budget = session.scalar(select(SubscriptionBudgetORM).where(
                    SubscriptionBudgetORM.owner_id == owner_id, SubscriptionBudgetORM.template_id == template_id))
                if budget is None:
                    try:
                        with session.begin_nested():
                            session.add(SubscriptionBudgetORM(id=uuid.uuid4().hex, owner_id=owner_id,
                                                              template_id=template_id, remaining=0))
                            session.flush()
                    except IntegrityError:
                        pass
                session.execute(update(SubscriptionBudgetORM).where(
                    SubscriptionBudgetORM.owner_id == owner_id, SubscriptionBudgetORM.template_id == template_id
                ).values(remaining=SubscriptionBudgetORM.remaining + 1))
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = session.scalar(select(SubscriptionRequestORM).where(
                SubscriptionRequestORM.owner_id == owner_id, SubscriptionRequestORM.request_id == request_id))
            if existing is None:
                raise
            if existing.template_id != template_id or existing.accepted != accepted:
                raise HTTPException(409, detail="订阅请求编号已用于不同结果")
    return subscription_status(owner_id, openid)


def due_items(now: datetime) -> list[dict]:
    from app.services.medicines.medicine_management import notification_due_items
    return notification_due_items(now)


def _utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def event_id(item: dict) -> str:
    due = _utc(item["due_at"])
    occurrence = due.isoformat() if item["kind"] == "dose" else due.date().isoformat()
    raw = json.dumps([item["owner_id"], item["kind"], str(item["entity_id"]), occurrence], separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _access_token() -> str:
    if _token["value"] and time.monotonic() < _token["expires"]:
        return _token["value"]
    result = wechat_json("cgi-bin/token", {"grant_type": "client_credential", "appid": settings.wechat_app_id,
                                          "secret": settings.wechat_app_secret})
    if not result.get("access_token"):
        raise ValueError("WeChat token unavailable")
    _token.update(value=result["access_token"], expires=time.monotonic() + max(0, int(result.get("expires_in", 7200)) - 120))
    return _token["value"]


def _finish(event: str, state: str, code: str = "", retry: bool = False, attempt: int | None = None) -> None:
    with SessionLocal() as session:
        row = session.scalar(select(NotificationOutboxORM).where(NotificationOutboxORM.id == event).with_for_update())
        if row is None or (attempt is not None and (row.attempts != attempt or row.status not in ("preparing", "sending"))):
            logger.info("Stale notification completion ignored")
            return
        row.status = "retry" if retry and row.attempts < settings.notification_max_attempts else state
        row.error_code = code[:64]
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        row.next_attempt_at = row.updated_at + timedelta(seconds=min(3600, 30 * 2 ** row.attempts))
        session.commit()


def _still_due(event: str, now: datetime) -> bool:
    return any(event_id(item) == event for item in due_items(now))


def dispatch(event: str, now: datetime) -> None:
    templates, fields = _config()
    with SessionLocal() as session:
        # A single compare-and-swap prevents two workers from sending the same event.
        claimed = session.execute(update(NotificationOutboxORM).where(
            NotificationOutboxORM.id == event, NotificationOutboxORM.status.in_(["pending", "retry"]),
            NotificationOutboxORM.next_attempt_at <= now, NotificationOutboxORM.due_at <= now
        ).values(status="preparing", updated_at=now, attempts=NotificationOutboxORM.attempts + 1))
        if not claimed.rowcount:
            session.rollback()
            return
        session.commit()
        row = session.get(NotificationOutboxORM, event)
        claimed_attempt = row.attempts

        def finish(state, code="", retry=False):
            _finish(event, state, code, retry, attempt=claimed_attempt)

        user = session.get(UserORM, row.owner_id)
        if not user or not availability(user.openid)["enabled"] or templates.get(row.kind) != row.template_id:
            finish("cancelled", "disabled_or_invalid_owner")
            return
        openid, kind, template_id, due_at = user.openid, row.kind, row.template_id, row.due_at
    if not _still_due(event, now):
        finish("cancelled", "source_inactive")
        return
    try:
        token = _access_token()
    except (OSError, ValueError, error.URLError):
        finish("failed", "token_unavailable", retry=True)
        return
    # Recheck the active plan after acquiring credentials, before consuming consent.
    if not settings.notifications_enabled or not _still_due(event, datetime.now(timezone.utc).replace(tzinfo=None)):
        finish("cancelled", "source_inactive")
        return
    with SessionLocal() as session:
        row = session.scalar(select(NotificationOutboxORM).where(NotificationOutboxORM.id == event).with_for_update())
        if row is None or row.status != "preparing" or row.attempts != claimed_attempt:
            logger.warning("Notification claim no longer belongs to this attempt; send skipped")
            return
        if not row.budget_reserved:
            reserved = session.execute(update(SubscriptionBudgetORM).where(
                SubscriptionBudgetORM.owner_id == row.owner_id,
                SubscriptionBudgetORM.template_id == row.template_id,
                SubscriptionBudgetORM.remaining > 0
            ).values(remaining=SubscriptionBudgetORM.remaining - 1))
            if not reserved.rowcount:
                row.status = "pending"
                row.error_code = "consent_required"
                row.next_attempt_at = now + timedelta(seconds=settings.notification_poll_seconds)
                row.updated_at = now
                session.commit()
                return
            row.budget_reserved = True
        # Commit intent before any send: crashes from here are unknown, not retryable.
        row.status = "sending"
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.commit()
    generic = {"title": "服药提醒" if kind == "dose" else "药箱提醒",
               "message": "请打开小程序查看提醒", "time": due_at.strftime("%Y-%m-%d %H:%M")}
    data = {key: {"value": generic[value]} for key, value in fields[kind].items()}
    try:
        result = wechat_json("cgi-bin/message/subscribe/send", {"access_token": token},
                             {"touser": openid, "template_id": template_id, "page": settings.notification_page,
                              "data": data, "miniprogram_state": "formal", "lang": "zh_CN"})
    except (OSError, ValueError, error.URLError):
        finish("unknown", "send_outcome_unknown")
        return
    code = result.get("errcode")
    if code == 0:
        finish("accepted")
    elif code in (40001, 40014, 42001, -1, 45009, 45011):
        if code in (40001, 40014, 42001):
            _token.update(value="", expires=0.0)
        finish("failed", str(code), retry=True)
    elif isinstance(code, int):
        if code == 43101:
            with SessionLocal() as session:
                session.execute(update(SubscriptionBudgetORM).where(
                    SubscriptionBudgetORM.owner_id == row.owner_id,
                    SubscriptionBudgetORM.template_id == template_id).values(remaining=0))
                session.commit()
        finish("failed", str(code))
    else:
        finish("unknown", "invalid_send_response")


def run_once(now: datetime | None = None) -> int:
    now = _utc(now or datetime.now(timezone.utc))
    templates, _ = _config()
    if not settings.notifications_enabled or not templates or not settings.wechat_app_id or not settings.wechat_app_secret:
        return 0
    with SessionLocal() as session:
        stale = now - timedelta(seconds=max(120, settings.notification_http_timeout_seconds * 4))
        session.execute(update(NotificationOutboxORM).where(
            NotificationOutboxORM.status == "sending", NotificationOutboxORM.updated_at < stale
        ).values(status="unknown", error_code="worker_interrupted", updated_at=now))
        session.execute(update(NotificationOutboxORM).where(
            NotificationOutboxORM.status == "preparing", NotificationOutboxORM.updated_at < stale
        ).values(status="retry", next_attempt_at=now, updated_at=now))
        session.commit()
    for item in due_items(now):
        if item.get("kind") not in templates or _utc(item["due_at"]) > now:
            continue
        with SessionLocal() as session:
            try:
                session.add(NotificationOutboxORM(id=event_id(item), owner_id=item["owner_id"], kind=item["kind"],
                                                  entity_id=str(item["entity_id"]), template_id=templates[item["kind"]],
                                                  due_at=_utc(item["due_at"]), next_attempt_at=now, updated_at=now))
                session.commit()
            except IntegrityError:
                session.rollback()
    with SessionLocal() as session:
        events = list(session.scalars(select(NotificationOutboxORM.id).where(
            NotificationOutboxORM.status.in_(["pending", "retry"]), NotificationOutboxORM.next_attempt_at <= now,
            NotificationOutboxORM.due_at <= now
        ).order_by(NotificationOutboxORM.due_at, NotificationOutboxORM.id).limit(settings.notification_batch_size)))
    for event in events:
        try:
            dispatch(event, now)
        except Exception:
            # Do not log tokens, openids, medication data or HTTP URLs containing secrets.
            logger.error("Notification dispatch interrupted; persistent state retained")
    return len(events)


def history(owner_id: str) -> list[dict]:
    with SessionLocal() as session:
        rows = session.scalars(select(NotificationOutboxORM).where(NotificationOutboxORM.owner_id == owner_id)
                               .order_by(NotificationOutboxORM.due_at.desc()).limit(100))
        return [{"id": row.id, "kind": row.kind, "due_at": row.due_at.isoformat(), "status": row.status,
                 "error_code": row.error_code, "attempts": row.attempts} for row in rows]
