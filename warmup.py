"""Background startup work: indexes, then the most requested responses.

At startup this creates the indexes if missing, then fills the cache so the
first visitor does not pay for the queries. Afterwards it rebuilds those
entries shortly before they expire, so they never go cold.
"""
import logging
import threading
import time

from cache import get_or_build
from config import CACHE_TTL_SECONDS
from database import SessionLocal, ensure_indexes
from routers import WARM_ENTRIES

logger = logging.getLogger(__name__)

REFRESH_SECONDS = max(30, int(CACHE_TTL_SECONDS * 0.8))


def warm(force: bool) -> None:
    for key, build in WARM_ENTRIES:
        try:
            with SessionLocal() as db:
                get_or_build(key, lambda: build(db), force=force)
        except Exception as exc:  # never let warm-up take the app down
            logger.warning("Cache warm-up failed for %s: %s", key, exc)


def _run() -> None:
    ensure_indexes()
    # First pass reuses entries still valid in Redis (e.g. after a redeploy);
    # later passes rebuild them so they do not expire.
    force = False
    while True:
        started = time.monotonic()
        warm(force)
        logger.info("Cache warm-up done in %.1fs", time.monotonic() - started)
        force = True
        time.sleep(REFRESH_SECONDS)


def start() -> None:
    threading.Thread(target=_run, name="cache-warmup", daemon=True).start()
