import logging
import os
import time
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from cache import cached_json_response
from database import SessionLocal, check_connection
import crud, schemas

logger = logging.getLogger(__name__)

router = APIRouter()

# Process start, reported by /health so restarts can be told apart from the outside.
STARTED_AT = time.time()
STARTED_AT_ISO = datetime.fromtimestamp(STARTED_AT, timezone.utc).isoformat(timespec="seconds")
# Railway sets this variable; the commit is public anyway (public repository).
COMMIT = (os.getenv("RAILWAY_GIT_COMMIT_SHA") or "")[:7] or None

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Cache keys and payload builders. warmup.py uses the same ones, so the entries
# it pre-builds are exactly the ones these endpoints read.
def datos_key(region: str | None, sector: str | None) -> str:
    return f"datos:{region}:{sector}"

def build_regiones(db: Session):
    return {"regiones": crud.get_regiones(db)}

def build_sectores(db: Session):
    return {"sectores": crud.get_sectores(db)}

WARM_ENTRIES = (
    ("datos_resumen", crud.get_datos_resumen),
    ("explorar", crud.get_explorar),
    ("explorar_descripciones", crud.get_descripciones),
    (datos_key(None, None), crud.get_datos),
    ("valores_ente", crud.get_valores_por_ente),
    ("regiones", build_regiones),
    ("sectores", build_sectores),
    ("stats", crud.get_stats),
)

# Every distinct filter value becomes a cache entry: bound their length.
FilterParam = Annotated[str | None, Query(max_length=200)]


@router.get("/health", include_in_schema=False)
def health():
    """Used by the Railway healthcheck: the app is up and can reach Postgres.

    ``started_at`` changes whenever the process restarts.
    """
    process = {
        "started_at": STARTED_AT_ISO,
        "uptime_seconds": int(time.time() - STARTED_AT),
        "commit": COMMIT,
    }
    try:
        check_connection()
    except Exception as exc:
        logger.warning("Health check failed: %s", exc)
        return JSONResponse({"status": "error", "database": "unavailable", **process}, status_code=503)
    return {"status": "ok", **process}


# The endpoints return the cached, already-serialized JSON directly, so the
# models are only declared for the OpenAPI docs (``responses``): with
# response_model FastAPI would re-validate every row on every request, even on
# a cache hit.

@router.get("/api/datos", response_model=None, responses={200: {"model": list[schemas.DatosSadipemSchema]}})
def read_datos(request: Request, region: FilterParam = None, sector: FilterParam = None, db: Session = Depends(get_db)):
    region = region or None
    sector = sector or None
    return cached_json_response(request, datos_key(region, sector), lambda: crud.get_datos(db, region, sector))

@router.get("/api/datos_resumen", response_model=None, responses={200: {"model": list[schemas.DatosResumenSchema]}})
def read_datos_resumen(request: Request, db: Session = Depends(get_db)):
    """Same rows as /api/datos (2018-2024), only the columns the frontend uses."""
    return cached_json_response(request, "datos_resumen", lambda: crud.get_datos_resumen(db))

@router.get("/api/explorar", response_model=None, responses={200: {"model": list[schemas.ExplorarSchema]}})
def read_explorar(request: Request, db: Session = Depends(get_db)):
    """Every operation, any year, with the columns of the data explorer."""
    return cached_json_response(request, "explorar", lambda: crud.get_explorar(db))

@router.get("/api/explorar/descripciones", response_model=None, responses={200: {"model": dict[str, str]}})
def read_explorar_descripciones(request: Request, db: Session = Depends(get_db)):
    """``{id: descripcion}`` for the operations of /api/explorar that have one."""
    return cached_json_response(request, "explorar_descripciones", lambda: crud.get_descripciones(db))

@router.get("/api/regiones", response_model=None, responses={200: {"model": schemas.RegionResponse}})
def read_regiones(request: Request, db: Session = Depends(get_db)):
    return cached_json_response(request, "regiones", lambda: build_regiones(db))

@router.get("/api/sectores", response_model=None, responses={200: {"model": schemas.SectorResponse}})
def read_sectores(request: Request, db: Session = Depends(get_db)):
    return cached_json_response(request, "sectores", lambda: build_sectores(db))

@router.get("/api/stats", response_model=None)
def read_stats(request: Request, db: Session = Depends(get_db)):
    return cached_json_response(request, "stats", lambda: crud.get_stats(db))

@router.get("/api/valores_ente", response_model=None)
def read_valores_ente(request: Request, db: Session = Depends(get_db)):
    return cached_json_response(request, "valores_ente", lambda: crud.get_valores_por_ente(db))


@router.get("/api/interno_externo_sector/{year}", response_model=None, responses={200: {"model": list[schemas.InternoExternoSectorSchema]}})
def read_interno_externo_sector(request: Request, year: Annotated[int, Path(ge=1900, le=2100)], db: Session = Depends(get_db)):
    return cached_json_response(
        request, f"interno_externo_sector:{year}", lambda: crud.get_interno_externo_por_sector(db, year)
    )
