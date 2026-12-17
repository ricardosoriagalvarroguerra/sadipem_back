import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, declarative_base
from config import SQLALCHEMY_DATABASE_URL

logger = logging.getLogger(__name__)

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    # Checks each connection before using it, so a connection dropped by a
    # Postgres restart or an idle timeout is replaced instead of failing a request.
    pool_pre_ping=True,
    pool_recycle=1800,
    # Fail fast instead of hanging when the database is unreachable.
    connect_args={"connect_timeout": 10},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def ensure_indexes() -> bool:
    """Create the indexes that keep the most common filters fast.

    Called from the warm-up thread at startup (not at import time), so a slow
    first-time index build never delays the server or the tests.
    """
    index_statements = (
        'CREATE INDEX IF NOT EXISTS idx_datos_sadipem_regiao ON datos_sadipem ("região")',
        'CREATE INDEX IF NOT EXISTS idx_datos_sadipem_sector ON datos_sadipem (sector)',
        'CREATE INDEX IF NOT EXISTS idx_datos_sadipem_tipo_deuda ON datos_sadipem (tipo_deuda)',
        'CREATE INDEX IF NOT EXISTS idx_datos_sadipem_year ON datos_sadipem ((substr(fecha_contratacion, 1, 4)))',
    )

    try:
        with engine.begin() as connection:
            for statement in index_statements:
                connection.execute(text(statement))
    except Exception as exc:  # defensive: never take the app down for an index
        logger.warning("Could not ensure performance indexes exist: %s", exc)
        return False
    return True


def check_connection() -> None:
    """Raise if the database cannot run a trivial query (used by /health)."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
