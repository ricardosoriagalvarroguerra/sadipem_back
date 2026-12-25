"""Configuración leída de variables de entorno (y de un .env local en desarrollo).

Ver .env.example para la lista completa.
"""
import logging
import os

from dotenv import load_dotenv
from sqlalchemy.engine import URL

# Carga tu .env local (solo para desarrollo)
load_dotenv()


def _int_env(name: str, default: int) -> int:
    # Una variable vacía o que no es un número (p. ej. una referencia a un
    # servicio borrado en Railway) usa el valor por defecto en vez de tumbar el
    # arranque con int("").
    value = (os.getenv(name) or "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        logging.getLogger(__name__).warning("%s=%r no es un número: se usa %s", name, value, default)
        return default


def database_url() -> str:
    """URL de SQLAlchemy: DATABASE_URL (Railway) o las variables POSTGRES_*."""
    url = os.getenv("DATABASE_URL")
    if url:
        # Railway inyecta "postgresql://..." (o el antiguo "postgres://...") sin
        # driver. Desde SQLAlchemy 2.1 ese esquema usa psycopg (v3) por defecto,
        # pero aquí se instala psycopg2-binary: sin forzar el driver la app se
        # cae al arrancar con "ModuleNotFoundError: No module named 'psycopg'".
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg2://" + url[len(prefix):]
        return url

    # Desarrollo local. Sin contraseña por defecto: el repositorio es público.
    return URL.create(
        "postgresql+psycopg2",
        username=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD") or None,
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=_int_env("POSTGRES_PORT", 5433),
        database=os.getenv("POSTGRES_DB", "brasil"),
    ).render_as_string(hide_password=False)


SQLALCHEMY_DATABASE_URL = database_url()

# Redis es opcional: sin REDISHOST la caché funciona solo en memoria.
REDIS_HOST = (os.getenv("REDISHOST") or "").strip() or None
REDIS_PORT = _int_env("REDISPORT", 6379)
REDIS_PASSWORD = os.getenv("REDISPASSWORD") or os.getenv("REDIS_PASSWORD") or None
REDIS_USER = os.getenv("REDISUSER") or os.getenv("REDIS_USER") or None

# Caché de respuestas (segundos). Los datos casi no cambian, y las respuestas
# más usadas se recalculan en segundo plano antes de vencer (ver warmup.py).
CACHE_TTL_SECONDS = _int_env("CACHE_TTL_SECONDS", 3600)
# Cuánto puede reutilizar el navegador una respuesta sin volver a pedirla.
BROWSER_CACHE_SECONDS = _int_env("BROWSER_CACHE_SECONDS", 300)
# Después de eso, cuánto tiempo puede seguir mostrándola al instante mientras la
# revalida en segundo plano (normalmente un 304 sin cuerpo).
BROWSER_STALE_SECONDS = _int_env("BROWSER_STALE_SECONDS", 86400)

# Orígenes que pueden llamar a la API desde el navegador, separados por comas.
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "https://sadipemfront-production.up.railway.app").split(",")
    if origin.strip()
]

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
