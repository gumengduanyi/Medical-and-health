"""测试 P1 改进：Redis 限流、429 重试、管理员审核"""
import pytest
from unittest.mock import patch, MagicMock
from fastapi import HTTPException


def test_redis_rate_limiter_basic():
    """测试 Redis 限流基本功能"""
    from app.core.redis_rate_limit import RedisRateLimiter
    
    # Mock Redis 客户端
    with patch('app.core.redis_rate_limit.Redis') as MockRedis:
        mock_redis = MagicMock()
        mock_redis.ping.return_value = True
        mock_redis.pipeline.return_value.execute.return_value = [1, 0, 1, True]  # 未达限制
        MockRedis.from_url.return_value = mock_redis
        
        limiter = RedisRateLimiter("redis://localhost:6379/0")
        
        # 正常请求应该通过
        limiter.consume("test:user1", 10, 60)  # 不抛出异常


def test_redis_rate_limiter_exceeds_limit():
    """测试 Redis 限流超限"""
    from app.core.redis_rate_limit import RedisRateLimiter
    
    with patch('app.core.redis_rate_limit.Redis') as MockRedis:
        mock_redis = MagicMock()
        mock_redis.ping.return_value = True
        mock_redis.pipeline.return_value.execute.return_value = [1, 10, 1, True]  # 已达限制
        mock_redis.zrange.return_value = [(b"event", 1000.0)]
        MockRedis.from_url.return_value = mock_redis
        
        limiter = RedisRateLimiter("redis://localhost:6379/0")
        
        # 超限应该抛出 429
        with pytest.raises(HTTPException) as exc_info:
            limiter.consume("test:user1", 10, 60)
        
        assert exc_info.value.status_code == 429
        assert "Retry-After" in exc_info.value.headers


def test_redis_fallback_to_database():
    """测试 Redis 不可用时降级到数据库"""
    from app.core.redis_rate_limit import RedisRateLimiter
    from redis.exceptions import RedisError
    
    with patch('app.core.redis_rate_limit.Redis') as MockRedis:
        MockRedis.from_url.side_effect = RedisError("Redis unavailable")
        
        # 应该捕获异常并设置 redis=None
        limiter = RedisRateLimiter("redis://localhost:6379/0")
        assert limiter.redis is None  # Redis 初始化失败
        
        # 应该降级到数据库限流
        with patch('app.core.rate_limit.consume') as mock_db_consume:
            limiter.consume("test:user1", 10, 60)
            mock_db_consume.assert_called_once()


def test_admin_leaflet_review_approve(member_api_db):
    """测试管理员批准说明书"""
    from app.api.admin import review_leaflet, LeafletReviewRequest
    from app.db.models import DrugLeafletORM
    from app.db.session import SessionLocal
    from app.schemas.models import UserProfile
    from datetime import datetime, timezone
    
    # 创建待审核说明书
    leaflet_id = "test_leaflet_123"
    with SessionLocal.begin() as session:
        session.add(DrugLeafletORM(
            id=leaflet_id,
            generic_name="测试药品",
            manufacturer="测试厂家",
            approval_number="国药准字H12345678",
            source_url="https://example.test/leaflet",
            raw_file_path="/tmp/leaflet.pdf",
            content_hash="a" * 64,
            confirmed_by="user_123",
            confirmed_at=datetime.now(timezone.utc).replace(tzinfo=None),
            status="pending_review",
            index_status="pending",
        ))
    
    # 管理员批准
    admin_user = UserProfile(id="admin_123", nickname="管理员", openid="admin_openid", avatarUrl="")
    
    with patch('app.services.ai.vector_service.upsert_documents'):
        result = review_leaflet(
            leaflet_id,
            LeafletReviewRequest(action="approve", review_note="内容准确"),
            admin_user
        )
    
    assert result["new_status"] == "approved"
    
    # 验证数据库状态
    with SessionLocal() as session:
        leaflet = session.get(DrugLeafletORM, leaflet_id)
        assert leaflet.status == "approved"
        assert leaflet.reviewed_by == "admin_123"
        assert leaflet.review_note == "内容准确"


def test_admin_leaflet_review_reject(member_api_db):
    """测试管理员拒绝说明书"""
    from app.api.admin import review_leaflet, LeafletReviewRequest
    from app.db.models import DrugLeafletORM
    from app.db.session import SessionLocal
    from app.schemas.models import UserProfile
    from datetime import datetime, timezone
    
    leaflet_id = "test_leaflet_456"
    with SessionLocal.begin() as session:
        session.add(DrugLeafletORM(
            id=leaflet_id,
            generic_name="测试药品2",
            manufacturer="测试厂家",
            approval_number="国药准字H87654321",
            source_url="https://example.test/leaflet2",
            raw_file_path="/tmp/leaflet2.pdf",
            content_hash="b" * 64,
            status="pending_review",
            confirmed_by="user_456",
            confirmed_at=datetime.now(timezone.utc).replace(tzinfo=None),
            index_status="pending",
        ))
    
    admin_user = UserProfile(id="admin_123", nickname="管理员", openid="admin_openid", avatarUrl="")
    
    result = review_leaflet(
        leaflet_id,
        LeafletReviewRequest(action="reject", review_note="内容不符合规范"),
        admin_user
    )
    
    assert result["new_status"] == "rejected"
    
    with SessionLocal() as session:
        leaflet = session.get(DrugLeafletORM, leaflet_id)
        assert leaflet.status == "rejected"
        assert leaflet.reviewed_by == "admin_123"


def test_rate_limit_auto_selection():
    """测试限流自动选择 Redis 或数据库"""
    from app.core.rate_limit import _get_rate_limit_consume
    from app.core.config import settings
    
    # 有 Redis 配置时应该返回 Redis 版本
    with patch.object(settings, 'redis_url', 'redis://localhost:6379/0'):
        with patch('app.core.redis_rate_limit.consume_redis') as mock_redis:
            consume_fn = _get_rate_limit_consume()
            # 注意：这里返回的是函数，不是调用结果
            # 实际使用中会调用 consume_fn(...)
    
    # 无 Redis 配置时应该返回数据库版本
    with patch.object(settings, 'redis_url', ''):
        from app.core.rate_limit import consume as db_consume
        consume_fn = _get_rate_limit_consume()
        assert consume_fn == db_consume
