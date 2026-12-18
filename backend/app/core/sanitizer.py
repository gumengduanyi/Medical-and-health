"""日志和错误消息中敏感信息脱敏工具"""
import re
from typing import Any


def sanitize_message(text: str, max_length: int = 100) -> str:
    """脱敏用户消息：截断并移除可能的敏感信息"""
    if not text:
        return ""
    # 移除可能的身份证号、手机号
    text = re.sub(r'\b\d{15,18}\b', '[ID]', text)
    text = re.sub(r'\b1[3-9]\d{9}\b', '[PHONE]', text)
    # 截断
    if len(text) > max_length:
        return text[:max_length] + "..."
    return text


def sanitize_ocr_result(result: dict[str, Any]) -> dict[str, Any]:
    """脱敏 OCR 结果：只保留元数据，移除识别文本"""
    if not isinstance(result, dict):
        return {}
    return {
        "confidence": result.get("confidence"),
        "field_count": len(result.get("fields", [])),
        "text_count": len(result.get("texts", [])),
        "source_type": result.get("sourceType"),
        "has_conflict": bool(result.get("reviewReason")),
    }


def sanitize_error_detail(detail: Any) -> str:
    """脱敏错误详情，避免泄露内部路径或敏感数据"""
    if not detail:
        return "Internal error"
    text = str(detail)
    # 移除文件系统路径
    text = re.sub(r'/[\w/\-\.]+/(uploads|runtime|backend)', '[PATH]', text)
    text = re.sub(r'[A-Z]:[\\\/][\w\\\/\-\.]+', '[PATH]', text)
    # 移除可能的 token
    text = re.sub(r'\b[A-Za-z0-9_-]{32,}\b', '[TOKEN]', text)
    return text[:200]


def sanitize_query_params(params: dict[str, Any]) -> dict[str, Any]:
    """脱敏 SQL 查询参数"""
    if not params:
        return {}
    sensitive_keys = {"password", "token", "secret", "openid", "session_id", "refresh_token"}
    return {
        k: "[REDACTED]" if any(sk in k.lower() for sk in sensitive_keys) else v
        for k, v in params.items()
    }
