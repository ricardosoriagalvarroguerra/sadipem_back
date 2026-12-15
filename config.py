# config.py
import os
from dotenv import load_dotenv

# Carga tu .env local (solo para desarrollo)
load_dotenv()

# Primero intenta leer DATABASE_URL (Railway la inyecta en producción)
DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL:
    # Railway inyecta "postgresql://..." (o el antiguo "postgres://...") sin driver.
    # Desde SQLAlchemy 2.1 ese esquema usa psycopg (v3) por defecto, pero aquí se
    # instala psycopg2-binary: sin forzar el driver la app se cae al arrancar con
    # "ModuleNotFoundError: No module named 'psycopg'".
    for prefix in ("postgres://", "postgresql://"):
        if DATABASE_URL.startswith(prefix):
            DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL[len(prefix):]
            break
    SQLALCHEMY_DATABASE_URL = DATABASE_URL
else:
    # Fallback a tu configuración local si no existe DATABASE_URL
    POSTGRES_HOST     = os.getenv("POSTGRES_HOST", "localhost")
    POSTGRES_PORT     = os.getenv("POSTGRES_PORT", "5433")
    POSTGRES_DB       = os.getenv("POSTGRES_DB", "brasil")
    POSTGRES_USER     = os.getenv("POSTGRES_USER", "postgres")
    POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "rsgg2025")

    SQLALCHEMY_DATABASE_URL = (
        f"postgresql+psycopg2://"
        f"{POSTGRES_USER}:{POSTGRES_PASSWORD}@"
        f"{POSTGRES_HOST}:{POSTGRES_PORT}/"
        f"{POSTGRES_DB}"
    )

# Opcional: levanta error si no hay URL en ningún lado
if not SQLALCHEMY_DATABASE_URL:
    raise RuntimeError("Ninguna configuración de base de datos encontrada en DATABASE_URL ni en variables locales")

# Ahora tu database.py sigue igual:
# engine = create_engine(SQLALCHEMY_DATABASE_URL)

# Configuración de Redis
REDIS_HOST = os.getenv("REDISHOST", "localhost")
# "or" en vez de un default: una variable vacía (p. ej. una referencia a un
# servicio Redis borrado) no debe tumbar el arranque con int("").
REDIS_PORT = int(os.getenv("REDISPORT") or 6379)
REDIS_PASSWORD = os.getenv("REDISPASSWORD")
REDIS_USER = os.getenv("REDISUSER")

# Caché de respuestas (segundos). Los datos casi no cambian, y las respuestas
# más usadas se recalculan en segundo plano antes de vencer (ver warmup.py).
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS") or 3600)
# Cuánto puede reutilizar el navegador una respuesta sin volver a pedirla.
BROWSER_CACHE_SECONDS = int(os.getenv("BROWSER_CACHE_SECONDS") or 300)
