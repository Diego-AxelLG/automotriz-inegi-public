from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

router = APIRouter(prefix="/overview", tags=["overview"])


@router.get("/kpis")
def get_kpis(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    row = db.execute(
        text("""
            WITH ytd AS (
                SELECT SUM(unidades) AS total
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT)
            ),
            ytd_prev AS (
                SELECT SUM(unidades) AS total
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT) - 1
                  AND t.mes <= (
                      SELECT MAX(t2.mes)
                      FROM mercado.fact_ventas v2
                      JOIN mercado.dim_tiempo t2 ON v2.fecha = t2.fecha
                      WHERE t2.anio = CAST(:anio AS INT)
                  )
            ),
            marcas AS (
                SELECT COUNT(DISTINCT v.marca_id) AS total
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT)
            ),
            ultimo AS (
                SELECT MAX(t.anio_mes) AS ultimo_mes
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            ),
            top_marca AS (
                SELECT marca AS nombre,
                       ROUND(SUM(unidades)::numeric
                             / NULLIF((SELECT total FROM ytd), 0) * 100, 2) AS share
                FROM mercado.mv_market_share
                WHERE anio = CAST(:anio AS INT)
                GROUP BY marca
                ORDER BY SUM(unidades) DESC
                LIMIT 1
            ),
            top_segmento AS (
                SELECT mo.segmento AS nombre,
                       ROUND(SUM(v.unidades)::numeric
                             / NULLIF((SELECT total FROM ytd), 0) * 100, 2) AS share
                FROM mercado.fact_ventas v
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT)
                GROUP BY mo.segmento
                ORDER BY SUM(v.unidades) DESC
                LIMIT 1
            ),
            origen AS (
                SELECT
                    ROUND(SUM(CASE WHEN v.origen = 'IMPORTADO' THEN v.unidades ELSE 0 END)::numeric
                          / NULLIF((SELECT total FROM ytd), 0) * 100, 2) AS pct_importado,
                    ROUND(SUM(CASE WHEN v.origen = 'NACIONAL' THEN v.unidades ELSE 0 END)::numeric
                          / NULLIF((SELECT total FROM ytd), 0) * 100, 2) AS pct_nacional
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT)
            )
            SELECT
                ytd.total AS total_unidades_ytd,
                CASE WHEN ytd_prev.total > 0
                     THEN ROUND((ytd.total - ytd_prev.total)::numeric
                                / ytd_prev.total * 100, 2)
                     ELSE NULL END AS variacion_yoy_pct,
                marcas.total AS total_marcas,
                ultimo.ultimo_mes,
                json_build_object('nombre', tm.nombre, 'share', tm.share) AS top_marca,
                json_build_object('nombre', ts.nombre, 'share', ts.share) AS top_segmento,
                o.pct_importado,
                o.pct_nacional
            FROM ytd, ytd_prev, marcas, ultimo, top_marca tm, top_segmento ts, origen o
        """),
        {"anio": anio},
    ).mappings().one()
    return dict(row)


@router.get("/trend")
def get_trend(meses: int = Query(24, ge=1, le=120), db: Session = Depends(get_db)):
    rows = db.execute(
        text("""
            SELECT t.anio_mes, SUM(v.unidades) AS unidades
            FROM mercado.fact_ventas v
            JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            GROUP BY t.anio_mes, t.fecha
            ORDER BY t.fecha DESC
            LIMIT CAST(:meses AS INT)
        """),
        {"meses": meses},
    ).mappings().all()
    return [dict(r) for r in reversed(rows)]
