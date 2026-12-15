from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from database import SessionLocal
from cache import cached_json_response
import crud, schemas

router = APIRouter()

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
    (datos_key(None, None), crud.get_datos),
    ("valores_ente", crud.get_valores_por_ente),
    ("regiones", build_regiones),
    ("sectores", build_sectores),
    ("stats", crud.get_stats),
)


# The endpoints return the cached, already-serialized JSON directly, so the
# models are only declared for the OpenAPI docs (``responses``): with
# response_model FastAPI would re-validate every row on every request, even on
# a cache hit.

@router.get("/api/datos", response_model=None, responses={200: {"model": list[schemas.DatosSadipemSchema]}})
def read_datos(request: Request, region: str | None = None, sector: str | None = None, db: Session = Depends(get_db)):
    region = region or None
    sector = sector or None
    return cached_json_response(request, datos_key(region, sector), lambda: crud.get_datos(db, region, sector))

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
def read_interno_externo_sector(request: Request, year: int, db: Session = Depends(get_db)):
    return cached_json_response(
        request, f"interno_externo_sector:{year}", lambda: crud.get_interno_externo_por_sector(db, year)
    )
