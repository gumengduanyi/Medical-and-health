"""Optional real-store checks; CI supplies fresh, dedicated MySQL and Redis services."""
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core import rate_limit
from app.core.config import settings
from app.db import session as database
from app.db.migrations import check_revision, config, upgrade
from app.schemas.models import AuthLoginRequest
from app.services.auth import auth_service
from app.services.ai import shared_cache


def test_mysql_migration_refresh_and_account_quota_are_atomic(monkeypatch):
    url = os.environ.get("TEST_MYSQL_URL", "")
    if not url:
        pytest.skip("TEST_MYSQL_URL is not configured")
    if make_url(url).database != "health_optimization_test":
        pytest.fail("MySQL integration requires the dedicated health_optimization_test database")
    engine = create_engine(url, pool_pre_ping=True)
    if inspect(engine).get_table_names():
        engine.dispose()
        pytest.fail("MySQL migration integration requires a fresh empty database")
    from alembic import command

    try:
        with engine.begin() as connection:
            command.upgrade(config(connection), "0004_ocr_jobs")
            connection.execute(text("INSERT INTO users (id,openid,nickname,avatar_url) VALUES ('legacy-owner','legacy-openid','Fixture','')"))
        upgrade(engine)
        check_revision(engine)
        upgrade(engine)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT nickname FROM users WHERE id='legacy-owner'")).scalar_one() == "Fixture"
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        monkeypatch.setattr(database, "SessionLocal", factory)
        monkeypatch.setattr(database, "engine", engine)
        monkeypatch.setattr(auth_service, "SessionLocal", factory)
        monkeypatch.setattr(settings, "app_env", "development")
        monkeypatch.setattr(settings, "wechat_app_id", "")
        monkeypatch.setattr(settings, "wechat_app_secret", "")
        login = auth_service.login_with_wechat(AuthLoginRequest(code="mysql-runtime-fixture"))

        def rotate(_):
            try:
                return auth_service.refresh_auth_session(login.refresh_token)
            except HTTPException as exc:
                return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(rotate, range(2)))
        assert results.count(401) == 1
        rotated = next(result for result in results if result != 401)
        assert auth_service.get_current_user_from_token(rotated.token).id == login.user.id
        auth_service.revoke_auth_session(rotated.token)
        with pytest.raises(HTTPException):
            auth_service.get_current_user_from_token(login.token)
        key = "ai:mysql-fixture:" + uuid4().hex

        def consume(_):
            try:
                rate_limit.consume(key, 3, 60)
                return 200
            except HTTPException as exc:
                return exc.status_code

        with ThreadPoolExecutor(max_workers=8) as executor:
            responses = list(executor.map(consume, range(12)))
        assert responses.count(200) == 3 and responses.count(429) == 9
    finally:
        engine.dispose()


def test_real_redis_persists_public_results_with_expiry(monkeypatch):
    url = os.environ.get("TEST_REDIS_URL", "")
    if not url:
        pytest.skip("TEST_REDIS_URL is not configured")
    monkeypatch.setattr(settings, "redis_url", url)
    monkeypatch.setattr(settings, "rag_shared_cache_seconds", 600)
    key = "health:documents:integration:" + uuid4().hex
    client = shared_cache._client(url)
    try:
        assert client.ping()
        shared_cache.set(key, [{"id": "public-fixture", "content": "Public test document"}])
        assert shared_cache.get(key)[0]["id"] == "public-fixture"
        assert 0 < client.ttl(key) <= 600
    finally:
        client.delete(key)
        client.close()
        shared_cache._client.cache_clear()
