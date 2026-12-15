import gzip
from decimal import Decimal

import orjson

import cache


def test_decimal_values_are_serialized_as_numbers():
    data = cache.get_or_build("test:decimal", lambda: {"total": Decimal("12.5")}, force=True)
    assert orjson.loads(gzip.decompress(data)) == {"total": 12.5}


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
    assert orjson.loads(gzip.decompress(forced)) == {"n": 2}
    cache.clear()
