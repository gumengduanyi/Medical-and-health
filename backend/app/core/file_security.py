"""文件上传安全检查"""
import logging

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/heic",
}

# 简单的文件头检查（无需 python-magic）
SAFE_SIGNATURES = {
    b'\xff\xd8\xff': 'image/jpeg',
    b'\x89PNG\r\n\x1a\n': 'image/png',
    b'GIF87a': 'image/gif',
    b'GIF89a': 'image/gif',
    b'RIFF': 'image/webp',  # 需要进一步检查 WEBP 标识
}


def validate_image_file(content: bytes, declared_filename: str = "") -> None:
    """
    验证上传文件是否为安全的图片文件
    
    Args:
        content: 文件二进制内容
        declared_filename: 声明的文件名（用于日志）
    
    Raises:
        ValueError: 文件不安全或格式不正确
    """
    if not content:
        raise ValueError("文件内容为空")
    
    # 1. 检查文件头
    detected = None
    for signature, mime in SAFE_SIGNATURES.items():
        if content.startswith(signature):
            detected = mime
            break
    
    if detected is None:
        logger.warning(f"未识别的文件头，文件名: {declared_filename[:50]}")
        raise ValueError("不支持的图片格式或文件已损坏")
    
    # 2. 使用 python-magic 二次确认（如果可用）
    try:
        import magic
        mime_type = magic.from_buffer(content, mime=True)
        if mime_type not in ALLOWED_IMAGE_TYPES:
            logger.warning(f"Magic 检测到非图片类型: {mime_type}, 文件名: {declared_filename[:50]}")
            raise ValueError(f"检测到不安全的文件类型: {mime_type}")
    except ImportError:
        # python-magic 不可用时降级到文件头检查
        logger.debug("python-magic 不可用，使用文件头检查")
    except Exception as e:
        # Magic 检测失败，记录但不阻止（已通过文件头检查）
        logger.debug(f"Magic 检测失败: {e}")
    
    # 3. 检查是否包含可疑的脚本标记（防御性检查）
    suspicious_patterns = [
        b'<script',
        b'<?php',
        b'#!/bin/',
        b'exec(',
        b'eval(',
    ]
    for pattern in suspicious_patterns:
        if pattern in content[:4096]:  # 只检查前 4KB
            logger.error(f"检测到可疑内容，文件名: {declared_filename[:50]}")
            raise ValueError("检测到不安全的文件内容")
    
    logger.info(f"文件验证通过: {declared_filename[:50]}, 大小: {len(content)} 字节")
