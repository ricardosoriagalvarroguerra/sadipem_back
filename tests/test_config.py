from sqlalchemy.engine import make_url

import config


def test_railway_url_gets_psycopg2_driver(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.railway.internal:5432/railway")
    assert config.database_url() == "postgresql+psycopg2://u:p@db.railway.internal:5432/railway"


def test_legacy_postgres_scheme_gets_psycopg2_driver(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host:5432/db")
    assert config.database_url() == "postgresql+psycopg2://u:p@host:5432/db"


def test_url_with_explicit_driver_is_kept(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg2://u:p@host/db")
    assert config.database_url() == "postgresql+psycopg2://u:p@host/db"


def test_local_url_has_no_default_password(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    url = make_url(config.database_url())
    assert url.password is None
    assert url.drivername == "postgresql+psycopg2"


def test_local_password_with_special_characters(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/w:rd")
    monkeypatch.setenv("POSTGRES_HOST", "dbhost")
    url = make_url(config.database_url())
    assert url.password == "p@ss/w:rd"
    assert url.host == "dbhost"


def test_non_numeric_int_variable_uses_default(monkeypatch):
    monkeypatch.setenv("REDISPORT", "${{Redis.REDISPORT}}")
    assert config._int_env("REDISPORT", 6379) == 6379
    monkeypatch.setenv("REDISPORT", " 6380 ")
    assert config._int_env("REDISPORT", 6379) == 6380


def test_empty_int_variable_uses_default(monkeypatch):
    monkeypatch.setenv("REDISPORT", "")
    assert config._int_env("REDISPORT", 6379) == 6379
    monkeypatch.setenv("REDISPORT", "6380")
    assert config._int_env("REDISPORT", 6379) == 6380
