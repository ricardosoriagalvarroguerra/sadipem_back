"""Response cache: each JSON payload is serialized and compressed once, then
served as-is.

Each payload is kept in two places:
  * in process memory, so a hit costs no network round trip, and
  * in Redis (when available), so it survives restarts and is shared between
    replicas.

It is stored compressed with brotli (sent to the browsers that accept it, all of
them over HTTPS) and gzip (for the rest), together with an ETag: a browser that
already has the current version gets a 304 without a body. So the large
payloads are never re-validated, re-serialized or re-compressed per request.

An entry is fresh for CACHE_TTL_SECONDS. After that it is rebuilt on the next
request, but it is kept for STALE_GRACE_SECONDS more: if the rebuild fails
(e.g. Postgres briefly unavailable), the stale entry is served instead of an
error.
"""
import gzip
import hashlib
import logging
import struct
import threading
import time
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

import brotli
import orjson
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from fastapi import Request
from fastapi.responses import Response

from config import (
    BROWSER_CACHE_SECONDS,
    BROWSER_STALE_SECONDS,
    CACHE_TTL_SECONDS,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    REDIS_USER,
)

logger = logging.getLogger(__name__)

# Bump when the stored format or the content of a payload changes, so entries
# written by an older version are not served (old ones expire on their own).
# v4: entries hold brotli + gzip + ETag + build time (see _pack).
KEY_PREFIX = "v4:"
LOCAL_MAX_ENTRIES = 128
# How long an expired entry is kept to be served if it cannot be rebuilt.
STALE_GRACE_SECONDS = 86400
# After a Redis error, skip Redis for this long instead of making every request
# wait on a server that is down.
REDIS_COOLDOWN_SECONDS = 30
# ~20% smaller than gzip for these payloads at about 1s per 30 MB of JSON.
# Quality 11 saves ~10% more but is ~50x slower to compress.
BROTLI_QUALITY = 9
_MAGIC = b"SDP1"
_HEADER = struct.Struct(">dHI")  # build time, ETag length, gzip length

redis_client = None
if REDIS_HOST:
    try:
        redis_client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD,
            username=REDIS_USER,
            socket_connect_timeout=2,
            socket_timeout=5,
            # redis-py retries 10 times with exponential backoff by default: far
            # too slow for a cache. One immediate retry covers a dropped connection.
            retry=Retry(NoBackoff(), 1),
        )
        # Test the connection so a failure doesn't stop app startup
        redis_client.ping()
    except redis.RedisError as exc:
        logger.warning("Redis connection failed: %s", exc)
        redis_client = None
else:
    logger.info("Redis not configured (REDISHOST empty): caching in memory only")


@dataclass(frozen=True)
class Entry:
    etag: str  # hash of the JSON, the same for every encoding
    gzip: bytes
    brotli: bytes
    built_at: float  # time.time() when built (wall clock: shared via Redis)

    def is_fresh(self) -> bool:
        return time.time() - self.built_at < CACHE_TTL_SECONDS


def _pack(entry: Entry) -> bytes:
    etag = entry.etag.encode()
    header = _HEADER.pack(entry.built_at, len(etag), len(entry.gzip))
    return _MAGIC + header + etag + entry.gzip + entry.brotli


def _unpack(blob: bytes) -> Entry | None:
    """Inverse of _pack; None for anything that is not a valid entry."""
    if not blob.startswith(_MAGIC):
        return None
    try:
        built_at, etag_len, gzip_len = _HEADER.unpack_from(blob, len(_MAGIC))
        start = len(_MAGIC) + _HEADER.size
        etag = blob[start:start + etag_len].decode("ascii")
        gzip_data = blob[start + etag_len:start + etag_len + gzip_len]
        brotli_data = blob[start + etag_len + gzip_len:]
    except (struct.error, UnicodeDecodeError):
        return None
    if len(etag) != etag_len or len(gzip_data) != gzip_len or not brotli_data:
        return None
    return Entry(etag, gzip_data, brotli_data, built_at)


# Least recently used entries are dropped first; freshness is per entry.
_local: "OrderedDict[str, Entry]" = OrderedDict()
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


def _local_get(key: str) -> Entry | None:
    with _local_guard:
        entry = _local.get(key)
        if entry is None:
            return None
        if time.time() - entry.built_at >= CACHE_TTL_SECONDS + STALE_GRACE_SECONDS:
            del _local[key]
            return None
        _local.move_to_end(key)
        return entry


def _local_set(key: str, entry: Entry) -> None:
    with _local_guard:
        _local[key] = entry
        _local.move_to_end(key)
        while len(_local) > LOCAL_MAX_ENTRIES:
            _local.popitem(last=False)


def _get(key: str) -> Entry | None:
    """The stored entry for ``key``, fresh or stale (check ``is_fresh``)."""
    entry = _local_get(key)
    if entry is not None and entry.is_fresh():
        return entry
    if _redis_available():
        try:
            blob = redis_client.get(KEY_PREFIX + key)
        except redis.RedisError as exc:
            _redis_failed("getting", key, exc)
            blob = None
        shared = _unpack(blob) if blob is not None else None
        # Another replica may have rebuilt it: prefer the newest one.
        if shared is not None and (entry is None or shared.built_at > entry.built_at):
            _local_set(key, shared)
            return shared
    return entry


def _set(key: str, entry: Entry) -> None:
    _local_set(key, entry)
    if _redis_available():
        try:
            redis_client.set(KEY_PREFIX + key, _pack(entry), ex=CACHE_TTL_SECONDS + STALE_GRACE_SECONDS)
        except redis.RedisError as exc:
            _redis_failed("setting", key, exc)


def _json_default(value: Any) -> Any:
    # NUMERIC columns and SUM() over them come back as Decimal.
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"Type is not JSON serializable: {type(value).__name__}")


def _build_entry(payload: Any) -> Entry:
    raw = orjson.dumps(payload, default=_json_default)
    return Entry(
        etag=hashlib.blake2b(raw, digest_size=16).hexdigest(),
        gzip=gzip.compress(raw, compresslevel=6),
        brotli=brotli.compress(raw, quality=BROTLI_QUALITY),
        built_at=time.time(),
    )


def get_or_build(key: str, build: Callable[[], Any], force: bool = False) -> Entry:
    """Return the cached entry for ``key``, building it when missing or stale.

    If building fails and a stale entry exists, the stale entry is returned
    (unless ``force``: the warm-up wants to know that its rebuild failed).
    """
    if not force:
        entry = _get(key)
        if entry is not None and entry.is_fresh():
            return entry
    with _build_locks[zlib.crc32(key.encode()) % len(_build_locks)]:
        # Another request may have built it while this one was waiting.
        current = _get(key)
        if not force and current is not None and current.is_fresh():
            return current
        try:
            entry = _build_entry(build())
        except Exception as exc:
            if not force and current is not None:
                logger.warning("Serving stale %s: rebuild failed: %s", key, exc)
                return current
            raise
        _set(key, entry)
        return entry


def _accepted_encodings(header: str) -> set[str]:
    """Content codings of an Accept-Encoding header, without those with q=0."""
    accepted = set()
    for part in header.lower().split(","):
        name, _, params = part.partition(";")
        quality = 1.0
        for param in params.split(";"):
            param_name, _, value = param.partition("=")
            if param_name.strip() == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        if name.strip() and quality > 0:
            accepted.add(name.strip())
    return accepted


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    tags = [tag.strip() for tag in if_none_match.split(",")]
    return "*" in tags or any(tag.removeprefix("W/") == f'"{etag}"' for tag in tags)


def cached_json_response(request: Request, key: str, build: Callable[[], Any]) -> Response:
    entry = get_or_build(key, build)
    headers = {
        "Vary": "Accept-Encoding",
        # The browser reuses the response for BROWSER_CACHE_SECONDS; after
        # that it may still show it at once while it revalidates in the
        # background, which usually costs a 304 without a body.
        "Cache-Control": (
            f"public, max-age={BROWSER_CACHE_SECONDS}, "
            f"stale-while-revalidate={BROWSER_STALE_SECONDS}"
        ),
        # Weak: the same JSON is sent with different content codings.
        "ETag": f'W/"{entry.etag}"',
    }
    if _etag_matches(request.headers.get("if-none-match"), entry.etag):
        return Response(status_code=304, headers=headers)

    accepted = _accepted_encodings(request.headers.get("accept-encoding", ""))
    if "br" in accepted:
        headers["Content-Encoding"] = "br"
        body = entry.brotli
    elif "gzip" in accepted:
        headers["Content-Encoding"] = "gzip"
        body = entry.gzip
    else:
        body = gzip.decompress(entry.gzip)
    return Response(content=body, media_type="application/json", headers=headers)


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
