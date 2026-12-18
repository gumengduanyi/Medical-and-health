"""Redis-backed rate limiting for high-performance concurrent requests."""
import hashlib
import logging
import math
import time
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.core.config import settings

logger = logging.getLogger(__name__)


class RedisRateLimiter:
    """Redis 滑动窗口限流器，性能优于数据库版本"""
    
    def __init__(self, redis_url: str):
        self.redis: Optional[Redis] = None
        if redis_url:
            try:
                self.redis = Redis.from_url(
                    redis_url, 
                    decode_responses=False,  # 二进制模式，存储 sorted set
                    socket_timeout=0.5,
                    socket_connect_timeout=0.5,
                    max_connections=32,
                    retry=Retry(NoBackoff(), 1)
                )
                # 测试连接
                self.redis.ping()
                logger.info("Redis rate limiter initialized successfully")
            except (RedisError, OSError, ValueError) as e:
                logger.warning(f"Redis rate limiter unavailable: {e}, falling back to database")
                self.redis = None
    
    def consume(self, key: str, limit: int, window_seconds: int) -> None:
        """
        消耗一次配额，超限时抛出 429 异常
        
        Args:
            key: 限流键（如 "ai:user123"）
            limit: 窗口内最大请求数
            window_seconds: 窗口时间（秒）
        
        Raises:
            HTTPException: 429 请求过于频繁
        """
        if not self.redis:
            # 降级到数据库限流
            from app.core.rate_limit import consume as db_consume
            return db_consume(key, limit, window_seconds)
        
        bucket_key = f"ratelimit:{hashlib.sha256(key.encode()).hexdigest()}"
        now = time.time()
        window_start = now - window_seconds
        
        try:
            pipe = self.redis.pipeline()
            # 1. 移除过期事件
            pipe.zremrangebyscore(bucket_key, 0, window_start)
            # 2. 统计当前窗口内事件数
            pipe.zcard(bucket_key)
            # 3. 添加当前事件（使用微秒避免冲突）
            pipe.zadd(bucket_key, {f"{now}:{id(pipe)}": now})
            # 4. 设置过期时间
            pipe.expire(bucket_key, window_seconds + 60)
            
            results = pipe.execute()
            current_count = results[1]  # zcard 结果
            
            if current_count >= limit:
                # 获取最早的事件时间用于计算 retry_after
                earliest = self.redis.zrange(bucket_key, 0, 0, withscores=True)
                if earliest:
                    earliest_time = earliest[0][1]
                    retry_after = max(1, math.ceil(earliest_time + window_seconds - now))
                else:
                    retry_after = window_seconds
                
                raise HTTPException(
                    429, 
                    "请求过于频繁，请稍后重试",
                    headers={"Retry-After": str(retry_after)}
                )
        
        except RedisError as exc:
            logger.error(f"Redis rate limit error: {exc}, falling back to database")
            # Redis 故障时降级到数据库
            from app.core.rate_limit import consume as db_consume
            return db_consume(key, limit, window_seconds)


# 全局实例
_limiter: Optional[RedisRateLimiter] = None


def get_limiter() -> RedisRateLimiter:
    """获取限流器单例"""
    global _limiter
    if _limiter is None:
        _limiter = RedisRateLimiter(settings.redis_url)
    return _limiter


def consume_redis(key: str, limit: int, window_seconds: int) -> None:
    """便捷函数：使用 Redis 限流"""
    get_limiter().consume(key, limit, window_seconds)
