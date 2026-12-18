from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import delete, select, update

from app.core.config import settings
from app.db.models import AuthSessionORM, UserORM
from app.db import session as database
from app.schemas.models import AuthLoginRequest, AuthLoginResponse, UserProfile


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _base64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _base64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode((data + "=" * (-len(data) % 4)).encode("ascii"))


def _sign(payload: str) -> str:
    return hmac.new(settings.auth_token_secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()


def _refresh_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _issue_token(user_id: str, session_id: str | None = None) -> str:
    if session_id is None:
        return _create_auth_session(user_id)[0]
    issued_at = int(time.time())
    payload = {"sub": user_id, "sid": session_id, "iat": issued_at,
               "exp": issued_at + settings.auth_token_ttl_seconds, "jti": secrets.token_hex(8)}
    encoded_payload = _base64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{encoded_payload}.{_sign(encoded_payload)}"


def _decode_token(token: str) -> dict:
    try:
        if len(token) > 2048:
            raise ValueError("Oversized token")
        encoded_payload, signature = token.split(".")
        if not hmac.compare_digest(signature.encode("ascii"), _sign(encoded_payload).encode("ascii")):
            raise ValueError("Invalid signature")
        payload = json.loads(_base64url_decode(encoded_payload))
        if (not isinstance(payload, dict) or type(payload.get("exp")) is not int
                or not isinstance(payload.get("sub"), str) or not payload["sub"]
                or not isinstance(payload.get("sid"), str) or not payload["sid"]):
            raise ValueError("Invalid token claims")
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(401, "登录状态无效") from exc
    if payload["exp"] <= int(time.time()):
        raise HTTPException(401, "登录已过期")
    return payload


def _verify_token(token: str) -> str:
    payload = _decode_token(token)
    with database.SessionLocal() as session:
        row = session.get(AuthSessionORM, payload["sid"])
        if row is None or row.owner_id != payload["sub"] or row.revoked or row.expires_at <= _now():
            raise HTTPException(401, "登录状态已失效")
    return payload["sub"]


def _user_to_schema(row: UserORM) -> UserProfile:
    return UserProfile(id=row.id, openid=row.openid, nickname=row.nickname, avatarUrl=row.avatar_url)


def _create_auth_session(user_id: str) -> tuple[str, str]:
    session_id = secrets.token_hex(32)
    refresh_token = secrets.token_urlsafe(48)
    now = _now()
    with database.SessionLocal.begin() as session:
        # Cleanup expired sessions: limit per-user to avoid scanning entire table
        expired = list(session.scalars(select(AuthSessionORM.id).where(
            AuthSessionORM.owner_id == user_id, AuthSessionORM.expires_at <= now).limit(50)))
        if expired:
            session.execute(delete(AuthSessionORM).where(AuthSessionORM.id.in_(expired)))
        session.add(AuthSessionORM(id=session_id, owner_id=user_id, refresh_hash=_refresh_hash(refresh_token),
                                  expires_at=now + timedelta(seconds=settings.auth_refresh_ttl_seconds), revoked=False))
    return _issue_token(user_id, session_id), refresh_token


def cleanup_expired_sessions(batch_size: int = 500) -> int:
    """定期清理过期会话，返回清理数量。建议通过定时任务调用。"""
    now = _now()
    with database.SessionLocal.begin() as session:
        expired = list(session.scalars(select(AuthSessionORM.id).where(
            AuthSessionORM.expires_at <= now).limit(batch_size)))
        if expired:
            session.execute(delete(AuthSessionORM).where(AuthSessionORM.id.in_(expired)))
            return len(expired)
    return 0


def login_with_wechat(payload: AuthLoginRequest) -> AuthLoginResponse:
    code = payload.code.strip()
    if not code:
        raise HTTPException(400, "缺少微信登录 code")

    if settings.wechat_app_id and settings.wechat_app_secret:
        from app.services.notifications.notification_service import is_real_openid, wechat_json
        try:
            result = wechat_json("sns/jscode2session", {
                "appid": settings.wechat_app_id, "secret": settings.wechat_app_secret,
                "js_code": code, "grant_type": "authorization_code",
            })
        except (OSError, ValueError) as exc:
            raise HTTPException(502, "微信登录服务暂不可用") from exc
        openid = result.get("openid", "")
        if result.get("errcode") or not is_real_openid(openid):
            raise HTTPException(401, "微信登录凭证无效")
    elif settings.app_env == "development" and not settings.wechat_app_id and not settings.wechat_app_secret:
        openid = f"local_{hashlib.sha256(code.encode('utf-8')).hexdigest()[:24]}"
    else:
        raise HTTPException(503, "微信登录尚未配置")
    user_id = f"user_{hashlib.sha256(openid.encode('utf-8')).hexdigest()[:24]}"
    with database.SessionLocal() as session:
        row = session.scalar(select(UserORM).where(UserORM.openid == openid))
        if row is None:
            row = UserORM(id=user_id, openid=openid, nickname=payload.nickname or "微信用户", avatar_url=payload.avatar_url or "")
            session.add(row)
        else:
            row.nickname = payload.nickname or "微信用户"
            row.avatar_url = payload.avatar_url or ""
        session.commit()
        session.refresh(row)
        user = _user_to_schema(row)

    token, refresh_token = _create_auth_session(user.id)
    return AuthLoginResponse(token=token, accessToken=token, refreshToken=refresh_token, user=user,
                             expiresIn=settings.auth_token_ttl_seconds)


def refresh_auth_session(refresh_token: str) -> AuthLoginResponse:
    token_hash = _refresh_hash(refresh_token)
    now = _now()
    rotated = secrets.token_urlsafe(48)
    with database.SessionLocal.begin() as session:
        row = session.scalar(select(AuthSessionORM).where(AuthSessionORM.refresh_hash == token_hash))
        if row is None or row.revoked or row.expires_at <= now:
            raise HTTPException(401, "刷新令牌无效或已过期")
        user = session.get(UserORM, row.owner_id)
        if user is None:
            raise HTTPException(401, "用户不存在")
        changed = session.execute(update(AuthSessionORM).where(
            AuthSessionORM.id == row.id, AuthSessionORM.refresh_hash == token_hash,
            AuthSessionORM.revoked.is_(False), AuthSessionORM.expires_at > now,
        ).values(refresh_hash=_refresh_hash(rotated)).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(401, "刷新令牌已使用，请重新登录")
        profile = _user_to_schema(user)
        session_id = row.id
    token = _issue_token(profile.id, session_id)
    return AuthLoginResponse(token=token, accessToken=token, refreshToken=rotated, user=profile,
                             expiresIn=settings.auth_token_ttl_seconds)


def revoke_auth_session(token: str) -> None:
    payload = _decode_token(token)
    with database.SessionLocal.begin() as session:
        session.execute(update(AuthSessionORM).where(AuthSessionORM.id == payload["sid"],
                        AuthSessionORM.owner_id == payload["sub"]).values(revoked=True))


def get_current_user_from_token(token: str) -> UserProfile:
    user_id = _verify_token(token)
    with database.SessionLocal() as session:
        row = session.get(UserORM, user_id)
        if row is None:
            raise HTTPException(401, "用户不存在")
        return _user_to_schema(row)


def get_current_user(request: Request) -> UserProfile:
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "请先登录")
    return get_current_user_from_token(token)
