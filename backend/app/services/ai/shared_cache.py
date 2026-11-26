"""Optional, bounded Redis cache for public document retrieval only."""
from functools import lru_cache
import json
import logging

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.core.config import settings

logger = logging.getLogger(__name__)
MAX_CACHE_BYTES = 2 * 1024 * 1024


@lru_cache(maxsize=2)
def _client(url: str) -> Redis:
    return Redis.from_url(url, decode_responses=True, socket_timeout=0.25, socket_connect_timeout=0.25,
                          max_connections=16, retry=Retry(NoBackoff(), 0))


def get(key: str):
    if not settings.redis_url or settings.rag_shared_cache_seconds <= 0:
        return None
    try:
        raw = _client(settings.redis_url).get(key)
        if raw is None:
            return None
        if len(raw.encode("utf-8")) > MAX_CACHE_BYTES:
            raise ValueError("Oversized cache value")
        return json.loads(raw)
    except (RedisError, ValueError) as exc:
        logger.warning("Shared document cache read unavailable error_type=%s; querying source", type(exc).__name__)
        return None


def set(key: str, value) -> None:
    if not settings.redis_url or settings.rag_shared_cache_seconds <= 0:
        return
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > MAX_CACHE_BYTES:
        logger.warning("Shared document cache result exceeds size limit; result not cached")
        return
    try:
        _client(settings.redis_url).setex(key, settings.rag_shared_cache_seconds, raw)
    except RedisError as exc:
        logger.warning("Shared document cache write unavailable error_type=%s", type(exc).__name__)
