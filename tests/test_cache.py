import gzip
from decimal import Decimal

import brotli
import orjson

import cache


def test_decimal_values_are_serialized_as_numbers():
    entry = cache.get_or_build("test:decimal", lambda: {"total": Decimal("12.5")}, force=True)
    assert orjson.loads(gzip.decompress(entry.gzip)) == {"total": 12.5}
    assert orjson.loads(brotli.decompress(entry.brotli)) == {"total": 12.5}


def test_payload_is_built_once_until_forced():
    cache.clear()
    calls = []

    def build():
        calls.append(1)
        return {"n": len(calls)}

    first = cache.get_or_build("test:count", build)
    second = cache.get_or_build("test:count", build)
    assert first == second and len(calls) == 1

    forced = cache.get_or_build("test:count", build, force=True)
    assert orjson.loads(gzip.decompress(forced.gzip)) == {"n": 2}
    assert forced.etag != first.etag
    cache.clear()


def test_stored_entries_round_trip_and_reject_garbage():
    entry = cache._build_entry({"a": [1, 2, 3]})
    assert cache._unpack(cache._pack(entry)) == entry
    assert cache._unpack(b"plain old gzip bytes") is None
    assert cache._unpack(cache._pack(entry)[:20]) is None


def test_accept_encoding_parsing():
    assert cache._accepted_encodings("gzip, deflate, br, zstd") == {"gzip", "deflate", "br", "zstd"}
    assert cache._accepted_encodings("br;q=0, gzip;q=0.8") == {"gzip"}
    assert cache._accepted_encodings("") == set()


def test_stale_entry_is_served_when_rebuild_fails(monkeypatch):
    cache.clear()
    cache.get_or_build("test:stale", lambda: {"v": 1})
    monkeypatch.setattr(cache, "CACHE_TTL_SECONDS", 0)  # everything is stale now

    def broken():
        raise RuntimeError("database unavailable")

    served = cache.get_or_build("test:stale", broken)
    assert orjson.loads(gzip.decompress(served.gzip)) == {"v": 1}

    # The warm-up (force) must still see the failure.
    try:
        cache.get_or_build("test:stale", broken, force=True)
    except RuntimeError:
        pass
    else:
        raise AssertionError("forced rebuild should raise")

    # A stale entry is rebuilt as soon as the data source works again.
    rebuilt = cache.get_or_build("test:stale", lambda: {"v": 2})
    assert orjson.loads(gzip.decompress(rebuilt.gzip)) == {"v": 2}
    cache.clear()


def test_missing_entry_still_raises_when_build_fails():
    cache.clear()

    def broken():
        raise RuntimeError("database unavailable")

    try:
        cache.get_or_build("test:missing", broken)
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected the build error")
