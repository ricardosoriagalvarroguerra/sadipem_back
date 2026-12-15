"""Test setup.

Unit tests run without any service. The API tests need a PostgreSQL database
whose name contains "test" (they drop and recreate the datos_sadipem table):

    TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/sadipem_test pytest

Redis is optional and only used when TEST_REDISHOST (and TEST_REDISPORT) is set,
so the tests never touch a developer's real cache.
"""
import os

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

# config.py reads the environment at import time, so this must run before the
# app modules are imported. load_dotenv() does not override these values.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL or "postgresql://unused@127.0.0.1:1/unused_test"
if os.getenv("TEST_REDISHOST"):
    os.environ["REDISHOST"] = os.environ["TEST_REDISHOST"]
    os.environ["REDISPORT"] = os.getenv("TEST_REDISPORT", "6379")
else:
    os.environ["REDISHOST"] = "127.0.0.1"
    os.environ["REDISPORT"] = "1"  # closed port: the app runs without Redis
os.environ.pop("CORS_ORIGINS", None)

FRONT_ORIGIN = "https://sadipemfront-production.up.railway.app"

COLUMNS = (
    "id", "tipo_ente", "ente", "tipo_deuda", "nombre_acreedor", "fecha_contratacion",
    "garantia_soberana", "tiempo_prestamo", "valor_usd", "sector", '"região"',
)
ROWS = (
    ("1", "Estado", "SP", "Interna", "BNDES", "2020-03-01", "Si", 20, 100, "Infra", "Sudeste"),
    ("2", "Estado", "SP", "Externa", "BID", "2021-05-01", "Si", 18, 250, "Saude", "Sudeste"),
    ("3", "Municipio", "Recife", "Interna", "CEF", "2019-07-01", "Si", 15, 80, "Infra", "Nordeste"),
    # Before 2018: excluded from /api/datos
    ("4", "Estado", "BA", "Externa", "Banco Mundial", "2017-01-01", "No", 10, 999, "Educacao", "Nordeste"),
    # Two different external tipo_deuda values in the same sector and year
    ("5", "Estado", "BA", "Externa com garantia", "CAF", "2020-08-01", "No", 10, 40, "Infra", "Nordeste"),
    ("6", "Estado", "AM", "Externa", "AFD", "2020-09-01", "No", 5, 60, "Infra", "Norte"),
    # After 2024: excluded from /api/datos and /api/valores_ente
    ("7", "Estado", "AM", "Interna", "BB", "2025-02-01", "Si", 20, 500, "Saude", "Norte"),
    # Missing region and empty sector: excluded from the filter lists
    ("8", "Estado", "RS", "Interna", "BRDE", "2018-01-01", "No", 3, 10, "", None),
)

CREATE_TABLE = """
CREATE TABLE datos_sadipem (
    tipo_ente text, uf text, ente text, id text PRIMARY KEY, tipo_registro text,
    tipo_deuda text, "RGF_clasificacion" text, tipo_acreedor text, nombre_acreedor text,
    fecha_contratacion text, divisa_contratacion text, valor text, descripcion text,
    estado text, garantia_soberana text, aprobacion_legislativa text,
    fecha_finalizacion text, value_num double precision, tiempo_prestamo double precision,
    descripcion_en text, tc double precision, valor_usd double precision, sector text,
    "região" text
)
"""


@pytest.fixture(scope="session")
def test_engine():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    if "test" not in (make_url(TEST_DATABASE_URL).database or ""):
        pytest.skip("TEST_DATABASE_URL must point to a database whose name contains 'test'")

    from database import engine

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS datos_sadipem"))
        conn.execute(text(CREATE_TABLE))
        placeholders = ", ".join(f":p{i}" for i in range(len(COLUMNS)))
        conn.execute(
            text(f"INSERT INTO datos_sadipem ({', '.join(COLUMNS)}) VALUES ({placeholders})"),
            [{f"p{i}": value for i, value in enumerate(row)} for row in ROWS],
        )
    return engine


@pytest.fixture()
def client(test_engine):
    from fastapi.testclient import TestClient

    import cache
    from main import app

    cache.clear()
    # Not used as a context manager: the lifespan (background warm-up) does not
    # run, so each test controls exactly what gets cached.
    yield TestClient(app)
    cache.clear()
