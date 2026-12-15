"""Response cache: JSON is serialized and gzip-compressed once, then served as-is.

Each payload is kept in two places:
  * in process memory, so a hit costs no network round trip, and
  * in Redis (when available), so it survives restarts and is shared between
    replicas.

Responses are sent already compressed to clients that accept gzip (every
browser does), so the large /api/datos payload is not re-validated,
re-serialized or re-compressed on every request.
"""
import gzip
import logging
import threading
import time
import zlib
from collections import OrderedDict
from decimal import Decimal
from typing import Any, Callable

import orjson
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from fastapi import Request
from fastapi.responses import Response

from config import (
    BROWSER_CACHE_SECONDS,
    CACHE_TTL_SECONDS,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    REDIS_USER,
)

logger = logging.getLogger(__name__)

# Bump when the stored format or the content of a payload changes, so entries
# written by an older version are not served (old ones expire on their own).
# v3: interno/externo totals are summed per group; regiones/sectores sorted.
KEY_PREFIX = "v3:"
LOCAL_MAX_ENTRIES = 128
# After a Redis error, skip Redis for this long instead of making every request
# wait on a server that is down.
REDIS_COOLDOWN_SECONDS = 30

try:
    redis_client = redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        password=REDIS_PASSWORD,
        username=REDIS_USER,
        socket_connect_timeout=2,
        socket_timeout=5,
        # redis-py retries 10 times with exponential backoff by default: far too
        # slow for a cache. One immediate retry covers a dropped connection.
        retry=Retry(NoBackoff(), 1),
    )
    # Test the connection so a failure doesn't stop app startup
    redis_client.ping()
except redis.RedisError as exc:
    logger.warning("Redis connection failed: %s", exc)
    redis_client = None

_local: "OrderedDict[str, tuple[float, bytes]]" = OrderedDict()
_local_guard = threading.Lock()
# Striped locks: concurrent requests for the same cold key wait for the first
# one instead of all running the same heavy query.
_build_locks = [threading.Lock() for _ in range(32)]
_redis_down_until = 0.0


def _redis_available() -> bool:
    return redis_client is not None and time.monotonic() >= _redis_down_until


def _redis_failed(action: str, key: str, exc: Exception) -> None:
    global _redis_down_until
    _redis_down_until = time.monotonic() + REDIS_COOLDOWN_SECONDS
    logger.warning("Redis error %s %s (skipping Redis for %ss): %s", action, key, REDIS_COOLDOWN_SECONDS, exc)


def _local_get(key: str) -> bytes | None:
    with _local_guard:
        hit = _local.get(key)
        if hit is None:
            return None
        if hit[0] <= time.monotonic():
            del _local[key]
            return None
        _local.move_to_end(key)
        return hit[1]


def _local_set(key: str, data: bytes) -> None:
    with _local_guard:
        _local[key] = (time.monotonic() + CACHE_TTL_SECONDS, data)
        _local.move_to_end(key)
        while len(_local) > LOCAL_MAX_ENTRIES:
            _local.popitem(last=False)


def _get(key: str) -> bytes | None:
    data = _local_get(key)
    if data is not None:
        return data
    if _redis_available():
        try:
            data = redis_client.get(KEY_PREFIX + key)
        except redis.RedisError as exc:
            _redis_failed("getting", key, exc)
            data = None
        if data is not None:
            _local_set(key, data)
            return data
    return None


def _set(key: str, data: bytes) -> None:
    _local_set(key, data)
    if _redis_available():
        try:
            redis_client.set(KEY_PREFIX + key, data, ex=CACHE_TTL_SECONDS)
        except redis.RedisError as exc:
            _redis_failed("setting", key, exc)


def _json_default(value: Any) -> Any:
    # NUMERIC columns and SUM() over them come back as Decimal.
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"Type is not JSON serializable: {type(value).__name__}")


def get_or_build(key: str, build: Callable[[], Any], force: bool = False) -> bytes:
    """Return the gzip-compressed JSON for ``key``, building it on a miss."""
    if not force:
        data = _get(key)
        if data is not None:
            return data
    with _build_locks[zlib.crc32(key.encode()) % len(_build_locks)]:
        if not force:
            # Another request may have built it while this one was waiting.
            data = _get(key)
            if data is not None:
                return data
        data = gzip.compress(orjson.dumps(build(), default=_json_default), compresslevel=6)
        _set(key, data)
        return data


def cached_json_response(request: Request, key: str, build: Callable[[], Any]) -> Response:
    data = get_or_build(key, build)
    headers = {
        "Vary": "Accept-Encoding",
        "Cache-Control": f"public, max-age={BROWSER_CACHE_SECONDS}",
    }
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        headers["Content-Encoding"] = "gzip"
    else:
        data = gzip.decompress(data)
    return Response(content=data, media_type="application/json", headers=headers)


def clear() -> None:
    """Drop every cached response (memory and Redis), e.g. after loading new data."""
    with _local_guard:
        _local.clear()
    if _redis_available():
        try:
            keys = list(redis_client.scan_iter(match=KEY_PREFIX + "*", count=500))
            if keys:
                redis_client.delete(*keys)
        except redis.RedisError as exc:
            _redis_failed("clearing", KEY_PREFIX + "*", exc)
