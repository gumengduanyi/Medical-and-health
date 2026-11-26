from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import json
import logging

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api import auth, metrics
from app.core import observability, rate_limit
from app.core.config import Settings, settings
from app.db import session as database
from app.db.models import AuthSessionORM, RateLimitBucketORM, UserORM
from app.schemas.models import AuthLoginRequest
from app.services.auth import auth_service


@pytest.fixture
def runtime_db(monkeypatch, tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "runtime.db"), connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(auth_service, "SessionLocal", factory)
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "wechat_app_id", "")
    monkeypatch.setattr(settings, "wechat_app_secret", "")
    yield factory
    engine.dispose()


def test_refresh_rotates_once_persists_hash_and_logout_revokes_access(runtime_db):
    app = FastAPI()
    app.include_router(auth.router, prefix="/api")
    client = TestClient(app)
    first = client.post("/api/auth/wechat-login", json={"code": "fixture"}).json()
    with runtime_db() as session:
        row = session.scalar(select(AuthSessionORM))
        assert row.refresh_hash == hashlib.sha256(first["refreshToken"].encode()).hexdigest()
        assert row.refresh_hash != first["refreshToken"]
        expiry = row.expires_at
    second = client.post("/api/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert second.status_code == 200, second.text
    second = second.json()
    assert first["token"] != second["token"] and first["refreshToken"] != second["refreshToken"]
    assert client.post("/api/auth/refresh", json={"refreshToken": first["refreshToken"]}).status_code == 401
    # Rotation keeps the same session so in-flight access tokens remain usable until logout.
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer " + first["token"]}).status_code == 200
    with runtime_db() as session:
        assert session.scalar(select(AuthSessionORM)).expires_at == expiry
    headers = {"Authorization": "Bearer " + second["token"]}
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer " + first["token"]}).status_code == 401
    assert client.post("/api/auth/refresh", json={"refreshToken": second["refreshToken"]}).status_code == 401
    assert client.post("/api/auth/logout").status_code == 401


def test_concurrent_refresh_has_one_winner_and_expired_sessions_cannot_refresh(runtime_db):
    first = auth_service.login_with_wechat(AuthLoginRequest(code="fixture"))

    def refresh(_):
        try:
            return auth_service.refresh_auth_session(first.refresh_token)
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(refresh, range(2)))
    assert sum(result == 401 for result in results) == 1
    winner = next(result for result in results if result != 401)
    with runtime_db.begin() as session:
        row = session.scalar(select(AuthSessionORM))
        row.expires_at = auth_service._now() - timedelta(seconds=1)
    with pytest.raises(HTTPException) as expired:
        auth_service.refresh_auth_session(winner.refresh_token)
    assert expired.value.status_code == 401


@pytest.mark.parametrize("claims", [[], {"sub": "owner", "exp": "tomorrow"}, {"sub": "owner", "exp": 9999999999}])
def test_signed_malformed_or_legacy_tokens_are_rejected(claims):
    encoded = auth_service._base64url_encode(json.dumps(claims).encode())
    with pytest.raises(HTTPException) as invalid:
        auth_service._verify_token(encoded + "." + auth_service._sign(encoded))
    assert invalid.value.status_code == 401


def test_rate_window_is_shared_atomic_and_expires(runtime_db):
    def consume(_):
        try:
            rate_limit.consume("ai:one-owner", 4, 60)
            return 200
        except HTTPException as exc:
            assert exc.headers["Retry-After"]
            return exc.status_code

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(consume, range(12)))
    assert results.count(200) == 4 and results.count(429) == 8
    rate_limit.consume("ai:other-owner", 4, 60)
    with runtime_db.begin() as session:
        row = session.get(RateLimitBucketORM, hashlib.sha256(b"ai:one-owner").hexdigest())
        row.events_json = "[0]"
    rate_limit.consume("ai:one-owner", 4, 60)


def test_api_aliases_share_ai_quota_and_unauthenticated_calls_do_not_consume(runtime_db, monkeypatch):
    from app.api import ai
    from app.api.router import api_router
    from app.schemas.models import ChatResponse

    monkeypatch.setattr(settings, "ai_rate_limit_requests", 1)
    monkeypatch.setattr(ai, "generate_health_reply", lambda *args, **kwargs: ChatResponse(content="fixture"))
    app = FastAPI()
    app.include_router(api_router, prefix="/api")
    client = TestClient(app)
    assert client.post("/api/ai/chat", json={"message": "hello"}).status_code == 401
    first = client.post("/api/v1/auth/wechat-login", json={"code": "fixture"}).json()
    headers = {"Authorization": "Bearer " + first["token"]}
    assert client.post("/api/ai/chat", headers=headers, json={"message": "hello"}).status_code == 200
    limited = client.post("/api/v1/ai/chat", headers=headers, json={"message": "hello"})
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
    assert client.get("/api/ping").status_code == client.get("/api/v1/ping").status_code == 200


def test_metrics_require_secret_and_use_route_templates_not_private_ids(runtime_db, monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "")
    app = FastAPI()
    app.add_middleware(observability.RequestTelemetry)
    app.include_router(metrics.router, prefix="/api")

    @app.get("/api/private/{record_id}")
    def private(record_id: str):
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/api/metrics").status_code == 404
    monkeypatch.setattr(settings, "metrics_token", "fixture-metrics-secret")
    assert client.get("/api/metrics").status_code == 401
    response = client.get("/api/private/personal-record-123")
    assert len(response.headers["x-request-id"]) == 32
    response = client.get("/api/metrics", headers={"Authorization": "Bearer fixture-metrics-secret"})
    assert response.status_code == 200 and "version=0.0.4" in response.headers["content-type"]
    assert 'route="/api/private/{record_id}"' in response.text
    assert "personal-record-123" not in response.text
    assert "health_ocr_jobs" in response.text and "health_ai_sessions_active" in response.text


def test_log_exception_does_not_include_sensitive_exception_arguments():
    try:
        raise ValueError("private-health-data and secret-token")
    except ValueError:
        import sys
        record = logging.LogRecord("fixture", logging.ERROR, "", 0, "operation failed", (), sys.exc_info())
    formatted = json.loads(observability.JsonFormatter().format(record))
    assert formatted["error_type"] == "ValueError"
    assert "private-health-data" not in json.dumps(formatted)


def test_production_rejects_weak_secret_and_wildcard_cors():
    config = Settings(_env_file=None, app_env="production")
    with pytest.raises(ValueError, match="AUTH_TOKEN_SECRET"):
        config.validate_runtime()
    config.auth_token_secret = "generated-fixture-secret-32-characters"
    config.cors_origins = "https://fixture.example,*"
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        config.validate_runtime()
    config.cors_origins = "https://fixture.example"
    config.validate_runtime()
