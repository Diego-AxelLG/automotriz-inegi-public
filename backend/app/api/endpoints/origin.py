from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

router = APIRouter(prefix="/origin", tags=["origin"])


@router.get("/summary")
def get_summary(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH anual AS (
                SELECT origen, pais_origen, SUM(unidades) AS unidades
                FROM mercado.mv_origen_fabricacion
                WHERE fecha >= (CAST(:anio AS TEXT) || '-01-01')::date
                  AND fecha < ((CAST(:anio AS INT) + 1)::text || '-01-01')::date
                GROUP BY origen, pais_origen
            )
            SELECT origen, pais_origen, unidades,
                   ROUND(unidades::numeric / NULLIF(SUM(unidades) OVER (), 0) * 100, 2)
                       AS pct_origen
            FROM anual
            ORDER BY unidades DESC
        """),
        {"anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/trend")
def get_trend(meses: int = Query(36, ge=1, le=120), db: Session = Depends(get_db)):
    rows = db.execute(
        text("""
            WITH meses_top AS (
                SELECT DISTINCT fecha, anio_mes
                FROM mercado.mv_origen_fabricacion
                ORDER BY fecha DESC
                LIMIT CAST(:meses AS INT)
            )
            SELECT m.anio_mes, o.origen,
                   ROUND(SUM(o.unidades)::numeric
                         / NULLIF(SUM(SUM(o.unidades)) OVER (PARTITION BY m.fecha), 0)
                         * 100, 2) AS pct_origen
            FROM mercado.mv_origen_fabricacion o
            JOIN meses_top m ON o.fecha = m.fecha
            GROUP BY m.anio_mes, m.fecha, o.origen
            ORDER BY m.fecha, o.origen
        """),
        {"meses": meses},
    ).mappings().all()
    return [dict(r) for r in reversed(rows)]


@router.get("/flows")
def get_flows(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH base AS (
                SELECT p.nombre AS pais,
                       v.marca_id,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
                WHERE t.anio = CAST(:anio AS INT)
                GROUP BY p.nombre, v.marca_id
            ),
            por_pais AS (
                SELECT pais, SUM(unidades) AS unidades
                FROM base
                GROUP BY pais
            ),
            top_marcas AS (
                SELECT b.pais,
                       array_agg(m.nombre ORDER BY b.unidades DESC) AS marcas
                FROM (
                    SELECT pais, marca_id, unidades,
                           ROW_NUMBER() OVER (PARTITION BY pais ORDER BY unidades DESC) AS rn
                    FROM base
                ) b
                JOIN mercado.dim_marca m ON b.marca_id = m.marca_id
                WHERE b.rn <= 3
                GROUP BY b.pais
            )
            SELECT pp.pais, pp.unidades,
                   ROUND(pp.unidades::numeric
                         / NULLIF(SUM(pp.unidades) OVER (), 0) * 100, 2) AS pct,
                   COALESCE(tm.marcas, ARRAY[]::text[]) AS marcas_principales
            FROM por_pais pp
            LEFT JOIN top_marcas tm ON pp.pais = tm.pais
            ORDER BY pp.unidades DESC
        """),
        {"anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/brand-origin")
def get_brand_origin(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH base AS (
                SELECT m.nombre AS marca, v.origen,
                       p.nombre AS pais,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
                WHERE t.anio = CAST(:anio AS INT)
                GROUP BY m.nombre, v.origen, p.nombre
            ),
            por_marca AS (
                SELECT marca, SUM(unidades) AS total
                FROM base
                GROUP BY marca
            ),
            origen_pct AS (
                SELECT b.marca,
                       ROUND(SUM(CASE WHEN b.origen = 'NACIONAL' THEN b.unidades ELSE 0 END)::numeric
                             / NULLIF(pm.total, 0) * 100, 2) AS pct_nacional,
                       ROUND(SUM(CASE WHEN b.origen = 'IMPORTADO' THEN b.unidades ELSE 0 END)::numeric
                             / NULLIF(pm.total, 0) * 100, 2) AS pct_importado
                FROM base b
                JOIN por_marca pm ON b.marca = pm.marca
                GROUP BY b.marca, pm.total
            ),
            paises AS (
                SELECT b.marca, b.pais,
                       ROUND(b.unidades::numeric / NULLIF(pm.total, 0) * 100, 2) AS pct
                FROM base b
                JOIN por_marca pm ON b.marca = pm.marca
                ORDER BY b.marca, b.unidades DESC
            )
            SELECT op.marca, op.pct_nacional, op.pct_importado,
                   (SELECT json_agg(json_build_object('pais', p.pais, 'pct', p.pct)
                                    ORDER BY p.pct DESC)
                    FROM paises p WHERE p.marca = op.marca
                   ) AS paises
            FROM origen_pct op
            ORDER BY (op.pct_nacional + op.pct_importado) DESC, op.marca
        """),
        {"anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/national-production")
def get_national_production(db: Session = Depends(get_db)):
    anio_max = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH anual AS (
                SELECT t.anio,
                       SUM(v.unidades) AS total,
                       SUM(CASE WHEN v.origen = 'NACIONAL' THEN v.unidades ELSE 0 END) AS nacional
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio <= CAST(:anio_max AS INT)
                GROUP BY t.anio
            ),
            top_prod AS (
                SELECT t.anio, m.nombre AS marca,
                       SUM(v.unidades) AS unidades,
                       ROW_NUMBER() OVER (PARTITION BY t.anio
                                          ORDER BY SUM(v.unidades) DESC) AS rn
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE v.origen = 'NACIONAL'
                  AND t.anio <= CAST(:anio_max AS INT)
                GROUP BY t.anio, m.nombre
            )
            SELECT a.anio,
                   ROUND(a.nacional::numeric / NULLIF(a.total, 0) * 100, 2) AS pct_nacional,
                   (SELECT json_agg(json_build_object(
                               'marca', tp.marca,
                               'pct_produccion', ROUND(tp.unidades::numeric
                                                       / NULLIF(a.nacional, 0) * 100, 2))
                            ORDER BY tp.unidades DESC)
                    FROM top_prod tp
                    WHERE tp.anio = a.anio AND tp.rn <= 5
                   ) AS top_productores
            FROM anual a
            ORDER BY a.anio
        """),
        {"anio_max": anio_max},
    ).mappings().all()
    return [dict(r) for r in rows]
