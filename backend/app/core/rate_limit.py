"""Database-backed sliding windows shared across API processes and API aliases."""
import hashlib
import json
import logging
import math
from datetime import timedelta, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.models import RateLimitBucketORM
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user

logger = logging.getLogger(__name__)


def consume(key: str, limit: int, window: int) -> None:
    """数据库版本限流（Redis 不可用时的降级方案）"""
    from app.db.session import SessionLocal

    bucket_id = hashlib.sha256(key.encode()).hexdigest()
    retry_after = 0
    try:
        with SessionLocal.begin() as session:
            dialect = session.get_bind().dialect.name
            if dialect == "sqlite":
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            clock = func.utc_timestamp() if dialect == "mysql" else func.current_timestamp()
            now = session.scalar(select(clock))
            timestamp = now.replace(tzinfo=timezone.utc).timestamp()
            query = select(RateLimitBucketORM).where(RateLimitBucketORM.id == bucket_id).with_for_update()
            if dialect == "mysql":
                # Upsert before SELECT avoids competing gap locks on a new account's first request.
                session.execute(mysql_insert(RateLimitBucketORM).values(
                    id=bucket_id, events_json="[]", expires_at=now).on_duplicate_key_update(id=bucket_id))
            row = session.scalar(query)
            if row is None:
                row = RateLimitBucketORM(id=bucket_id, events_json="[]", expires_at=now)
                session.add(row)
            events = [event for event in json.loads(row.events_json) if event > timestamp - window]
            if len(events) >= limit:
                retry_after = max(1, math.ceil(events[0] + window - timestamp))
            else:
                events.append(timestamp)
                row.events_json = json.dumps(events, separators=(",", ":"))
                row.expires_at = now + timedelta(seconds=window)
    except SQLAlchemyError as exc:
        logger.error("Rate limit storage unavailable error_type=%s", type(exc).__name__)
        raise HTTPException(503, "请求配额服务暂不可用", headers={"Retry-After": "5"}) from exc
    if retry_after:
        raise HTTPException(429, "请求过于频繁，请稍后重试", headers={"Retry-After": str(retry_after)})


def _get_rate_limit_consume():
    """根据配置选择限流实现：优先使用 Redis，降级到数据库"""
    if settings.redis_url:
        try:
            from app.core.redis_rate_limit import consume_redis
            return consume_redis
        except ImportError:
            logger.warning("Redis rate limiter not available, using database fallback")
    return consume


def limit_ai(user: UserProfile = Depends(get_current_user)) -> None:
    _get_rate_limit_consume()("ai:" + user.id, settings.ai_rate_limit_requests, settings.ai_rate_limit_window_seconds)


def limit_login(request: Request) -> None:
    # Only the ASGI peer is trusted; arbitrary forwarded headers grant no new quota.
    peer = request.client.host if request.client else "unknown"
    _get_rate_limit_consume()("login:" + peer, settings.login_rate_limit_requests, settings.entry_rate_limit_window_seconds)


def limit_upload(user: UserProfile = Depends(get_current_user)) -> None:
    _get_rate_limit_consume()("upload:" + user.id, settings.upload_rate_limit_requests, settings.entry_rate_limit_window_seconds)


def limit_refresh(request: Request) -> None:
    peer = request.client.host if request.client else "unknown"
    _get_rate_limit_consume()("refresh-source:" + peer, settings.refresh_rate_limit_requests, settings.entry_rate_limit_window_seconds)
