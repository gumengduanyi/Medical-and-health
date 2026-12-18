"""测试 P0 修复：会话清理、OCR 队列限制、日志脱敏、文件安全"""
import pytest
from datetime import datetime, timedelta, timezone
from app.services.auth.auth_service import cleanup_expired_sessions
from app.core.sanitizer import sanitize_message, sanitize_ocr_result, sanitize_error_detail


def test_sanitize_user_message():
    """测试用户消息脱敏"""
    # 身份证号脱敏
    result = sanitize_message("我的身份证是 123456789012345678")
    assert "[ID]" in result
    assert "123456789012345678" not in result
    
    # 手机号脱敏
    result = sanitize_message("联系方式：13800138000")
    assert "[PHONE]" in result
    assert "13800138000" not in result
    
    # 长度截断
    result = sanitize_message("a" * 200, max_length=50)
    assert len(result) <= 53  # 50 + "..."
    assert result.endswith("...")


def test_sanitize_ocr_result():
    """测试 OCR 结果脱敏"""
    result = sanitize_ocr_result({
        "confidence": 95,
        "fields": [{"label": "姓名", "value": "张三"}] * 10,
        "texts": ["敏感内容1", "敏感内容2"],
        "sourceType": "report",
    })
    
    assert result["confidence"] == 95
    assert result["field_count"] == 10
    assert result["text_count"] == 2
    assert "fields" not in result  # 敏感内容已移除
    assert "texts" not in result


def test_sanitize_error_detail():
    """测试错误详情脱敏"""
    # 文件路径脱敏
    result = sanitize_error_detail("/Volumes/SHARE/健康助手/backend/uploads/file.jpg not found")
    assert "[PATH]" in result
    assert "uploads" not in result
    
    # Token 脱敏
    result = sanitize_error_detail("Invalid token: abc123def456ghi789jkl012mno345pqr")
    assert "[TOKEN]" in result
    assert "abc123def456" not in result


def test_validate_safe_image():
    """测试安全图片验证通过"""
    # 跳过测试如果 file_security 模块不可用（CI 环境可能没有 libmagic）
    try:
        from app.core.file_security import validate_image_file
    except ImportError:
        pytest.skip("file_security module not available")
    
    # JPEG 文件头
    jpeg_content = b'\xff\xd8\xff\xe0\x00\x10JFIF' + b'\x00' * 100
    validate_image_file(jpeg_content, "test.jpg")  # 应该通过
    
    # PNG 文件头
    png_content = b'\x89PNG\r\n\x1a\n' + b'\x00' * 100
    validate_image_file(png_content, "test.png")  # 应该通过


def test_validate_unsafe_file():
    """测试不安全文件被拦截"""
    try:
        from app.core.file_security import validate_image_file
    except ImportError:
        pytest.skip("file_security module not available")
    
    # PHP 脚本伪装成图片
    malicious = b'\xff\xd8\xff\xe0' + b'<?php system($_GET["cmd"]); ?>'
    with pytest.raises(ValueError, match="不安全"):
        validate_image_file(malicious, "evil.jpg")
    
    # 未知文件头
    unknown = b'UNKNOWN_HEADER' + b'\x00' * 100
    with pytest.raises(ValueError, match="不支持的图片格式"):
        validate_image_file(unknown, "unknown.bin")


def test_cleanup_expired_sessions(member_api_db):
    """测试过期会话清理"""
    from app.db.models import AuthSessionORM
    from app.db.session import SessionLocal
    
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    
    with SessionLocal.begin() as session:
        # 创建过期会话
        session.add(AuthSessionORM(
            id="expired1", owner_id="user1", refresh_hash="hash1",
            expires_at=now - timedelta(days=1), revoked=False
        ))
        session.add(AuthSessionORM(
            id="expired2", owner_id="user2", refresh_hash="hash2",
            expires_at=now - timedelta(hours=1), revoked=False
        ))
        # 创建有效会话
        session.add(AuthSessionORM(
            id="active1", owner_id="user1", refresh_hash="hash3",
            expires_at=now + timedelta(days=1), revoked=False
        ))
    
    # 清理过期会话
    deleted = cleanup_expired_sessions(batch_size=100)
    assert deleted == 2
    
    # 验证清理结果
    with SessionLocal() as session:
        expired = session.get(AuthSessionORM, "expired1")
        active = session.get(AuthSessionORM, "active1")
        assert expired is None
        assert active is not None


def test_ocr_user_queue_limit(member_api_db, monkeypatch):
    """测试 OCR 用户级队列限制"""
    from app.services.ocr.ocr_service import _queue_capacity_available
    from app.db.models import OcrJobORM
    from app.db.session import SessionLocal
    from app.core.config import settings
    from datetime import datetime, timezone

    monkeypatch.setattr(settings, "ocr_max_pending_jobs", 500)
    
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    
    with SessionLocal.begin() as session:
        # 用户1创建5个待处理任务（达到上限）
        for i in range(5):
            session.add(OcrJobORM(
                id=f"job_user1_{i}", owner_id="user1", member_id="member1",
                source_type="report", image_filename=f"img{i}.jpg",
                original_filename=f"img{i}.jpg", status="queued",
                created_at=now, lease_token="", attempts=0, result_json="", error=""
            ))
        
        # 用户2创建2个待处理任务
        for i in range(2):
            session.add(OcrJobORM(
                id=f"job_user2_{i}", owner_id="user2", member_id="member2",
                source_type="report", image_filename=f"img{i}.jpg",
                original_filename=f"img{i}.jpg", status="queued",
                created_at=now, lease_token="", attempts=0, result_json="", error=""
            ))
    
    with SessionLocal() as session:
        # 用户1 已达上限（5个）
        assert not _queue_capacity_available(session, "user1")
        
        # 用户2 未达上限（2个）
        assert _queue_capacity_available(session, "user2")
        
        # 全局检查（7个，未达500）
        assert _queue_capacity_available(session, "")
