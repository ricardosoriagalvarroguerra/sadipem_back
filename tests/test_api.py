import time

import pytest
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import text

import cache
from tests.conftest import FRONT_ORIGIN

ROW_KEYS = {
    "tipo_ente", "uf", "ente", "id", "tipo_registro", "tipo_deuda", "RGF_clasificacion",
    "tipo_acreedor", "nombre_acreedor", "fecha_contratacion", "divisa_contratacion", "valor",
    "descripcion", "estado", "garantia_soberana", "aprobacion_legislativa", "fecha_finalizacion",
    "value_num", "tiempo_prestamo", "descripcion_en", "tc", "valor_usd", "sector", "região",
}


def ids(response):
    return sorted(row["id"] for row in response.json())


def test_root(client):
    assert client.get("/").json() == {"message": "API Brasil SADIPEM"}


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body) == {"status", "started_at", "uptime_seconds", "commit"}
    assert body["started_at"].endswith("+00:00")
    assert body["uptime_seconds"] >= 0


def test_health_reports_database_down(client, monkeypatch):
    import routers

    def fail():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(routers, "check_connection", fail)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "error"
    assert "started_at" in response.json()


def test_keep_alive_ping(test_engine, monkeypatch):
    import warmup

    assert warmup.ping_database() is True

    def fail():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(warmup, "check_connection", fail)
    assert warmup.ping_database() is False


def test_datos_only_2018_to_2024(client):
    response = client.get("/api/datos")
    assert response.status_code == 200
    assert ids(response) == ["1", "2", "3", "5", "6", "8"]
    assert set(response.json()[0]) == ROW_KEYS


def test_datos_resumen_has_only_the_frontend_columns(client):
    resumen = client.get("/api/datos_resumen").json()
    assert ids(client.get("/api/datos_resumen")) == ["1", "2", "3", "5", "6", "8"]
    assert list(resumen[0]) == [
        "id", "tipo_ente", "ente", "RGF_clasificacion", "nombre_acreedor",
        "fecha_contratacion", "garantia_soberana", "tiempo_prestamo", "valor_usd",
    ]
    completos = {row["id"]: row for row in client.get("/api/datos").json()}
    for row in resumen:
        assert row == {key: completos[row["id"]][key] for key in row}


def test_explorar_has_every_year_and_the_explorer_columns(client):
    filas = client.get("/api/explorar").json()
    assert sorted(row["id"] for row in filas) == ["1", "2", "3", "4", "5", "6", "7", "8"]
    assert list(filas[0]) == [
        "id", "fecha_contratacion", "tipo_ente", "uf", "ente", "região", "sector",
        "RGF_clasificacion", "tipo_deuda", "tipo_acreedor", "nombre_acreedor",
        "garantia_soberana", "tiempo_prestamo", "valor_usd", "divisa_contratacion",
        "valor", "estado", "fecha_finalizacion",
    ]
    por_id = {row["id"]: row for row in filas}
    assert por_id["4"]["fecha_contratacion"] == "2017-01-01"
    assert por_id["5"]["tipo_deuda"] == "Externa com garantia"
    assert por_id["8"]["região"] is None


def test_explorar_descripciones_only_non_empty(client, test_engine):
    with test_engine.begin() as conn:
        conn.execute(text("UPDATE datos_sadipem SET descripcion = 'Obras ' || id WHERE id IN ('1', '4')"))
        conn.execute(text("UPDATE datos_sadipem SET descripcion = '' WHERE id = '2'"))
    try:
        assert client.get("/api/explorar/descripciones").json() == {"1": "Obras 1", "4": "Obras 4"}
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("UPDATE datos_sadipem SET descripcion = NULL"))


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("region=Sudeste", ["1", "2"]),
        ("sector=Infra", ["1", "3", "5", "6"]),
        ("region=Nordeste&sector=Infra", ["3", "5"]),
        ("region=", ["1", "2", "3", "5", "6", "8"]),
        ("region=NoExiste", []),
    ],
)
def test_datos_filters(client, query, expected):
    assert ids(client.get(f"/api/datos?{query}")) == expected


def test_responses_are_gzip_compressed_when_accepted(client):
    compressed = client.get("/api/datos", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers["content-encoding"] == "gzip"
    assert "Accept-Encoding" in compressed.headers["vary"]

    plain = client.get("/api/datos", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert plain.json() == compressed.json()


def test_brotli_is_preferred_when_accepted(client):
    br = client.get("/api/datos", headers={"Accept-Encoding": "gzip, deflate, br"})
    assert br.headers["content-encoding"] == "br"
    gz = client.get("/api/datos", headers={"Accept-Encoding": "gzip, br;q=0"})
    assert gz.headers["content-encoding"] == "gzip"
    assert br.json() == gz.json()


def test_etag_gives_304_when_unchanged(client):
    first = client.get("/api/explorar")
    etag = first.headers["etag"]
    assert etag.startswith('W/"')
    assert "stale-while-revalidate=" in first.headers["cache-control"]

    again = client.get("/api/explorar", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == etag

    other = client.get("/api/explorar", headers={"If-None-Match": 'W/"otra-version"'})
    assert other.status_code == 200
    assert other.json() == first.json()


def test_etag_changes_when_the_data_changes(client, test_engine):
    before = client.get("/api/regiones").headers["etag"]
    with test_engine.begin() as conn:
        conn.execute(text("""INSERT INTO datos_sadipem (id, "região") VALUES ('tmp2', 'Sul')"""))
    try:
        cache.clear()
        after = client.get("/api/regiones", headers={"If-None-Match": before})
        assert after.status_code == 200
        assert after.headers["etag"] != before
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM datos_sadipem WHERE id = 'tmp2'"))


def test_regiones_and_sectores_are_sorted_without_blanks(client):
    assert client.get("/api/regiones").json() == {"regiones": ["Nordeste", "Norte", "Sudeste"]}
    assert client.get("/api/sectores").json() == {"sectores": ["Educacao", "Infra", "Saude"]}


def test_stats(client):
    stats = client.get("/api/stats").json()
    por_region = {r["region"]: r["total_usd"] for r in stats["total_por_region"]}
    por_sector = {s["sector"]: s["total_usd"] for s in stats["total_por_sector"]}
    assert por_region == {"Sudeste": 350, "Nordeste": 1119, "Norte": 560}
    assert por_sector["Infra"] == 280
    assert por_sector["Saude"] == 750
    assert por_sector["Educacao"] == 999


def test_valores_ente(client):
    entes = {e["ente"]: e for e in client.get("/api/valores_ente").json()}
    assert set(entes) == {"SP", "Recife"}
    assert entes["SP"]["total_usd"] == 350
    assert entes["SP"]["top_financiadores"] == [
        {"nombre_acreedor": "BID", "total_usd": 250},
        {"nombre_acreedor": "BNDES", "total_usd": 100},
    ]
    assert [s["sector"] for s in entes["SP"]["top_sectores"]] == ["Saude", "Infra"]


def test_interno_externo_adds_every_external_type(client):
    assert client.get("/api/interno_externo_sector/2020").json() == [
        {"sector": "Infra", "interno": 100, "externo": 100}
    ]
    assert client.get("/api/interno_externo_sector/1999").json() == []


def test_invalid_parameters_are_rejected(client):
    assert client.get("/api/interno_externo_sector/99999").status_code == 422
    assert client.get("/api/datos", params={"region": "x" * 201}).status_code == 422


def test_cors_allows_only_the_frontend(client):
    allowed = client.get("/api/regiones", headers={"Origin": FRONT_ORIGIN})
    assert allowed.headers["access-control-allow-origin"] == FRONT_ORIGIN

    other = client.get("/api/regiones", headers={"Origin": "https://example.com"})
    assert "access-control-allow-origin" not in other.headers


def test_responses_are_cached_until_cleared(client, test_engine):
    assert "Sul" not in client.get("/api/regiones").json()["regiones"]
    with test_engine.begin() as conn:
        conn.execute(text("""INSERT INTO datos_sadipem (id, "região") VALUES ('tmp', 'Sul')"""))
    try:
        assert "Sul" not in client.get("/api/regiones").json()["regiones"]  # cached
        cache.clear()
        assert "Sul" in client.get("/api/regiones").json()["regiones"]
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM datos_sadipem WHERE id = 'tmp'"))


def test_cached_data_survives_a_database_outage(client, monkeypatch):
    import crud

    expected = client.get("/api/explorar").json()
    monkeypatch.setattr(cache, "CACHE_TTL_SECONDS", 0)  # entries are now stale

    def database_down(db):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(crud, "get_explorar", database_down)
    response = client.get("/api/explorar")
    assert response.status_code == 200
    assert response.json() == expected


def test_redis_down_does_not_slow_requests(client, monkeypatch):
    dead = redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=1, retry=Retry(NoBackoff(), 1))
    monkeypatch.setattr(cache, "redis_client", dead)
    monkeypatch.setattr(cache, "_redis_down_until", 0.0)

    started = time.monotonic()
    assert client.get("/api/sectores").status_code == 200
    assert client.get("/api/stats").status_code == 200
    assert time.monotonic() - started < 3
    # After the first error Redis is skipped for a while.
    assert cache._redis_down_until > time.monotonic()
