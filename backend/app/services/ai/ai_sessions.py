"""Short-lived, account/member-scoped context shared by API workers."""
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete as sql_delete, func, select

from app.db.models import AiSessionORM

TTL_SECONDS = 1800
MAX_SESSIONS = 500
MAX_STATE_BYTES = 16 * 1024


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def load(owner: str, session_id: str = '', reset: bool = False):
    if not owner:
        raise PermissionError('Session requires an authenticated account')
    from app.db.session import SessionLocal
    now = _now()
    with SessionLocal.begin() as session:
        session.execute(sql_delete(AiSessionORM).where(AiSessionORM.expires_at <= now))
        existing = session.scalar(select(AiSessionORM).where(AiSessionORM.id == session_id).with_for_update())
        if existing and existing.owner_scope != owner:
            raise PermissionError('Session does not belong to the current account')
        if reset and existing:
            session.delete(existing)
            session.flush()
            existing = None
        if existing:
            return session_id, json.loads(existing.state_json)
        count = session.scalar(select(func.count()).select_from(AiSessionORM))
        if count >= MAX_SESSIONS:
            oldest = session.scalar(select(AiSessionORM).order_by(AiSessionORM.expires_at, AiSessionORM.id)
                                    .limit(1).with_for_update())
            if oldest:
                session.delete(oldest)
        key = uuid.uuid4().hex
        session.add(AiSessionORM(id=key, owner_scope=owner, state_json='{}',
                                 expires_at=now + timedelta(seconds=TTL_SECONDS)))
        return key, {}


def save(owner: str, session_id: str, state: dict):
    if not isinstance(state, dict):
        raise ValueError('Session state must be an object')
    state_json = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
    if len(state_json.encode('utf-8')) > MAX_STATE_BYTES:
        raise ValueError('Session state exceeds the size limit')
    from app.db.session import SessionLocal
    now = _now()
    with SessionLocal.begin() as session:
        entry = session.scalar(select(AiSessionORM).where(AiSessionORM.id == session_id).with_for_update())
        if not entry or entry.owner_scope != owner or entry.expires_at <= now:
            raise PermissionError('Session is no longer available')
        entry.state_json = state_json
        entry.expires_at = now + timedelta(seconds=TTL_SECONDS)


def delete(owner: str, session_id: str):
    from app.db.session import SessionLocal
    with SessionLocal.begin() as session:
        entry = session.scalar(select(AiSessionORM).where(AiSessionORM.id == session_id).with_for_update())
        if entry and entry.owner_scope != owner:
            raise PermissionError('Session does not belong to the current account')
        if entry:
            session.delete(entry)
