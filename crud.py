from sqlalchemy.orm import Session
from sqlalchemy import func, select, text
from collections import defaultdict
from models import DatosSadipem

# Columns the frontend actually reads from each row (/api/datos_resumen).
RESUMEN_COLUMNS = (
    "id", "tipo_ente", "ente", "RGF_clasificacion", "nombre_acreedor",
    "fecha_contratacion", "garantia_soberana", "tiempo_prestamo", "valor_usd",
)

# Columns of the data explorer (/api/explorar), every year. "descripcion" is
# served apart (/api/explorar/descripciones): the long texts would almost
# triple the payload, and the explorer can load them after the table.
EXPLORAR_COLUMNS = (
    "id", "fecha_contratacion", "tipo_ente", "uf", "ente", "região", "sector",
    "RGF_clasificacion", "tipo_deuda", "tipo_acreedor", "nombre_acreedor",
    "garantia_soberana", "tiempo_prestamo", "valor_usd", "divisa_contratacion",
    "valor", "estado", "fecha_finalizacion",
)

def get_datos(
    db: Session,
    region: str | None = None,
    sector: str | None = None,
    columns: tuple[str, ...] | None = None,
    years: tuple[str, str] | None = ("2018", "2024"),
) -> list[dict]:
    """Rows as plain dicts: every column (same keys as DatosSadipemSchema), or
    only ``columns``; contracted between ``years`` (inclusive), or any year
    when ``years`` is None.

    Selecting the columns directly avoids building one ORM object per row,
    which dominated the time of this endpoint.
    """
    table = DatosSadipem.__table__
    selected = [table.c[name] for name in columns] if columns else list(table.c)
    query = select(*selected)
    if years:
        # Filtro por año de fecha_contratacion (por defecto 2018-2024)
        year_col = func.substr(table.c.fecha_contratacion, 1, 4)
        query = query.where(year_col >= years[0], year_col <= years[1])
    if region:
        query = query.where(table.c["região"] == region)
    if sector:
        query = query.where(table.c.sector == sector)
    result = db.execute(query)
    keys = list(result.keys())
    return [dict(zip(keys, row)) for row in result]

def get_datos_resumen(db: Session) -> list[dict]:
    return get_datos(db, columns=RESUMEN_COLUMNS)

def get_explorar(db: Session) -> list[dict]:
    return get_datos(db, columns=EXPLORAR_COLUMNS, years=None)

def get_descripciones(db: Session) -> dict[str, str]:
    """``{id: descripcion}`` for every operation that has one, any year."""
    table = DatosSadipem.__table__
    query = select(table.c.id, table.c.descripcion).where(
        table.c.descripcion.isnot(None), table.c.descripcion != ""
    )
    return dict(db.execute(query).all())

def _distinct_values(db: Session, column) -> list[str]:
    # Sorted so the lists (and the filters built from them) keep a stable order.
    rows = db.query(column).filter(column.isnot(None), column != "").distinct().order_by(column).all()
    return [row[0] for row in rows]

def get_regiones(db: Session) -> list[str]:
    return _distinct_values(db, DatosSadipem.região)

def get_sectores(db: Session) -> list[str]:
    return _distinct_values(db, DatosSadipem.sector)

def get_stats(db: Session):
    sql = text(
        """
        SELECT "região" AS region, sector, SUM(valor_usd) AS total_usd
        FROM datos_sadipem
        GROUP BY GROUPING SETS (("região"), (sector))
        """
    )

    results = db.execute(sql).all()

    total_por_region = []
    total_por_sector = []
    for region, sector, total in results:
        if region is not None:
            total_por_region.append({"region": region, "total_usd": total})
        elif sector is not None:
            total_por_sector.append({"sector": sector, "total_usd": total})

    return {
        "total_por_region": total_por_region,
        "total_por_sector": total_por_sector,
    }

def get_valores_por_ente(db: Session):
    year_col = func.substr(DatosSadipem.fecha_contratacion, 1, 4)
    common_filters = [
        DatosSadipem.garantia_soberana == 'Si',
        DatosSadipem.tiempo_prestamo > 14,
        year_col >= "2019",
        year_col <= "2024",
    ]

    # Totales por ente
    resultados = (
        db.query(
            DatosSadipem.tipo_ente,
            DatosSadipem.ente,
            DatosSadipem.garantia_soberana,
            func.sum(DatosSadipem.valor_usd).label('total_usd')
        )
        .filter(*common_filters)
        .group_by(DatosSadipem.tipo_ente, DatosSadipem.ente, DatosSadipem.garantia_soberana)
        .all()
    )

    # Top 5 financiadores por ente utilizando funciones de ventana
    subq_fin = (
        db.query(
            DatosSadipem.ente.label('ente'),
            DatosSadipem.nombre_acreedor.label('nombre_acreedor'),
            func.sum(DatosSadipem.valor_usd).label('total_usd'),
            func.row_number().over(
                partition_by=DatosSadipem.ente,
                order_by=func.sum(DatosSadipem.valor_usd).desc()
            ).label('rn')
        )
        .filter(*common_filters)
        .group_by(DatosSadipem.ente, DatosSadipem.nombre_acreedor)
    ).subquery()

    top_financiadores_dict = defaultdict(list)
    for row in db.query(subq_fin).filter(subq_fin.c.rn <= 5).all():
        top_financiadores_dict[row.ente].append({
            'nombre_acreedor': row.nombre_acreedor,
            'total_usd': row.total_usd
        })

    # Top 5 sectores por ente utilizando funciones de ventana
    subq_sec = (
        db.query(
            DatosSadipem.ente.label('ente'),
            DatosSadipem.sector.label('sector'),
            func.sum(DatosSadipem.valor_usd).label('total_usd'),
            func.row_number().over(
                partition_by=DatosSadipem.ente,
                order_by=func.sum(DatosSadipem.valor_usd).desc()
            ).label('rn')
        )
        .filter(*common_filters)
        .group_by(DatosSadipem.ente, DatosSadipem.sector)
    ).subquery()

    top_sectores_dict = defaultdict(list)
    for row in db.query(subq_sec).filter(subq_sec.c.rn <= 5).all():
        top_sectores_dict[row.ente].append({
            'sector': row.sector,
            'total_usd': row.total_usd
        })

    return [
        {
            'tipo_ente': tipo_ente,
            'ente': ente,
            'garantia_soberana': garantia_soberana,
            'total_usd': total_usd,
            'top_financiadores': top_financiadores_dict.get(ente, []),
            'top_sectores': top_sectores_dict.get(ente, [])
        }
        for tipo_ente, ente, garantia_soberana, total_usd in resultados
    ]


def get_interno_externo_por_sector(db: Session, year: int):
    year_col = func.substr(DatosSadipem.fecha_contratacion, 1, 4)
    str_year = str(year)
    resultados = (
        db.query(
            DatosSadipem.sector,
            DatosSadipem.tipo_deuda,
            func.sum(DatosSadipem.valor_usd).label('total_usd')
        )
        .filter(year_col == str_year)
        .group_by(DatosSadipem.sector, DatosSadipem.tipo_deuda)
        .all()
    )

    data = defaultdict(lambda: {'interno': 0, 'externo': 0})
    for sector, tipo_deuda, total in resultados:
        if tipo_deuda:
            tipo = 'interno' if tipo_deuda.lower().startswith('int') else 'externo'
            # Add up: several tipo_deuda values can map to the same group, and
            # assigning would keep only the last one.
            data[sector][tipo] += total or 0

    return [
        {'sector': sector, 'interno': valores['interno'], 'externo': valores['externo']}
        for sector, valores in data.items()
    ]
