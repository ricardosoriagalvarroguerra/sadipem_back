from pydantic import BaseModel, ConfigDict
from typing import Optional

class DatosSadipemSchema(BaseModel):
    tipo_ente: Optional[str]
    uf: Optional[str]
    ente: Optional[str]
    id: str
    tipo_registro: Optional[str]
    tipo_deuda: Optional[str]
    RGF_clasificacion: Optional[str]
    tipo_acreedor: Optional[str]
    nombre_acreedor: Optional[str]
    fecha_contratacion: Optional[str]
    divisa_contratacion: Optional[str]
    valor: Optional[str]
    descripcion: Optional[str]
    estado: Optional[str]
    garantia_soberana: Optional[str]
    aprobacion_legislativa: Optional[str]
    fecha_finalizacion: Optional[str]
    value_num: Optional[float]
    tiempo_prestamo: Optional[float]
    descripcion_en: Optional[str]
    tc: Optional[float]
    valor_usd: Optional[float]
    sector: Optional[str]
    região: Optional[str]

    model_config = ConfigDict(from_attributes=True)

class DatosResumenSchema(BaseModel):
    id: str
    tipo_ente: Optional[str]
    ente: Optional[str]
    RGF_clasificacion: Optional[str]
    nombre_acreedor: Optional[str]
    fecha_contratacion: Optional[str]
    garantia_soberana: Optional[str]
    tiempo_prestamo: Optional[float]
    valor_usd: Optional[float]

class ExplorarSchema(BaseModel):
    id: str
    fecha_contratacion: Optional[str]
    tipo_ente: Optional[str]
    uf: Optional[str]
    ente: Optional[str]
    região: Optional[str]
    sector: Optional[str]
    RGF_clasificacion: Optional[str]
    tipo_deuda: Optional[str]
    tipo_acreedor: Optional[str]
    nombre_acreedor: Optional[str]
    garantia_soberana: Optional[str]
    tiempo_prestamo: Optional[float]
    valor_usd: Optional[float]
    divisa_contratacion: Optional[str]
    valor: Optional[str]
    estado: Optional[str]
    fecha_finalizacion: Optional[str]

class RegionResponse(BaseModel):
    regiones: list[str]

class SectorResponse(BaseModel):
    sectores: list[str]


class InternoExternoSectorSchema(BaseModel):
    sector: Optional[str]
    interno: float
    externo: float
