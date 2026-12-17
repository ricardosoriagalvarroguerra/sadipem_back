"""Background startup work: indexes, then the most requested responses.

At startup this creates the indexes if missing, then fills the cache so the
first visitor does not pay for the queries. Afterwards it rebuilds those
entries shortly before they expire, so they never go cold. If something fails
(e.g. Postgres not reachable yet), it tries again after RETRY_SECONDS instead
of waiting for the next refresh.

A second thread pings Postgres every KEEPALIVE_SECONDS. Railway puts a service
to sleep after 10 minutes without outbound traffic when its Serverless mode is
on; railway.json turns that off, and the ping keeps the service from ever
looking idle (and keeps the connection pool warm) even if it is turned on again.
"""
import logging
import threading
import time

from cache import get_or_build
from config import CACHE_TTL_SECONDS
from database import SessionLocal, check_connection, ensure_indexes
from routers import WARM_ENTRIES

logger = logging.getLogger(__name__)

REFRESH_SECONDS = max(30, int(CACHE_TTL_SECONDS * 0.8))
RETRY_SECONDS = 60
KEEPALIVE_SECONDS = 240


def warm(force: bool) -> int:
    """Build (or with ``force`` rebuild) every warm entry; return the failures."""
    failures = 0
    for key, build in WARM_ENTRIES:
        try:
            with SessionLocal() as db:
                get_or_build(key, lambda: build(db), force=force)
        except Exception as exc:  # never let warm-up take the app down
            failures += 1
            logger.warning("Cache warm-up failed for %s: %s", key, exc)
    return failures


def _run() -> None:
    indexes_ready = False
    # First pass reuses entries still valid in Redis (e.g. after a redeploy);
    # later passes rebuild them so they do not expire.
    force = False
    while True:
        if not indexes_ready:
            indexes_ready = ensure_indexes()
        started = time.monotonic()
        failures = warm(force)
        logger.info("Cache warm-up done in %.1fs (%d failed)", time.monotonic() - started, failures)
        if failures or not indexes_ready:
            time.sleep(RETRY_SECONDS)
            continue
        force = True
        time.sleep(REFRESH_SECONDS)


def ping_database() -> bool:
    try:
        check_connection()
    except Exception as exc:
        logger.warning("Keep-alive ping to Postgres failed: %s", exc)
        return False
    return True


def _keep_alive() -> None:
    while True:
        time.sleep(KEEPALIVE_SECONDS)
        ping_database()


def start() -> None:
    threading.Thread(target=_run, name="cache-warmup", daemon=True).start()
    threading.Thread(target=_keep_alive, name="keep-alive", daemon=True).start()
