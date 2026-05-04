from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

router = APIRouter(prefix="/competition", tags=["competition"])


@router.get("/concentration")
def get_concentration(db: Session = Depends(get_db)):
    """Concentración de mercado año por año (HHI, top3/5/10 share)."""
    anio_max = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH ventas_anio AS (
                SELECT t.anio,
                       m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE t.anio <= CAST(:anio_max AS INT)
                GROUP BY t.anio, m.nombre
            ),
            total_anio AS (
                SELECT anio, SUM(unidades) AS total
                FROM ventas_anio
                GROUP BY anio
            ),
            shares AS (
                SELECT va.anio,
                       va.marca,
                       va.unidades,
                       ROUND(va.unidades::numeric / ta.total * 100, 4) AS share,
                       RANK() OVER (PARTITION BY va.anio ORDER BY va.unidades DESC) AS rk
                FROM ventas_anio va
                JOIN total_anio ta ON ta.anio = va.anio
            )
            SELECT
                s.anio,
                ROUND(SUM(s.share * s.share)::numeric, 0)::int AS hhi,
                ROUND(SUM(CASE WHEN s.rk <= 3 THEN s.share ELSE 0 END)::numeric, 2) AS top3_share,
                ROUND(SUM(CASE WHEN s.rk <= 5 THEN s.share ELSE 0 END)::numeric, 2) AS top5_share,
                ROUND(SUM(CASE WHEN s.rk <= 10 THEN s.share ELSE 0 END)::numeric, 2) AS top10_share,
                COUNT(DISTINCT s.marca)::int AS total_marcas
            FROM shares s
            GROUP BY s.anio
            ORDER BY s.anio
        """),
        {"anio_max": anio_max},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/movers")
def get_movers(
    anio: int | None = Query(None),
    db: Session = Depends(get_db),
):
    """Top 5 marcas que más ganaron y perdieron share YoY."""
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH ventas AS (
                SELECT t.anio,
                       m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE t.anio IN (CAST(:anio AS INT), CAST(:anio AS INT) - 1)
                GROUP BY t.anio, m.nombre
            ),
            total AS (
                SELECT anio, SUM(unidades) AS total
                FROM ventas
                GROUP BY anio
            ),
            shares AS (
                SELECT v.anio, v.marca,
                       ROUND(v.unidades::numeric / t.total * 100, 2) AS share
                FROM ventas v
                JOIN total t ON t.anio = v.anio
            ),
            cambios AS (
                SELECT
                    a.marca,
                    a.share AS share_actual,
                    p.share AS share_prev,
                    ROUND((a.share - p.share)::numeric, 2) AS cambio_pp
                FROM shares a
                JOIN shares p ON a.marca = p.marca
                    AND a.anio = CAST(:anio AS INT)
                    AND p.anio = CAST(:anio AS INT) - 1
            )
            SELECT marca, share_actual, share_prev, cambio_pp
            FROM cambios
            ORDER BY cambio_pp DESC
        """),
        {"anio": anio},
    ).mappings().all()

    all_rows = [dict(r) for r in rows]
    return {
        "gainers": all_rows[:5],
        "losers": list(reversed(all_rows[-5:])),
    }


@router.get("/entrants")
def get_entrants(db: Session = Depends(get_db)):
    """Marcas que entraron al mercado desde 2015."""
    rows = db.execute(
        text("""
            WITH primera AS (
                SELECT m.nombre AS marca,
                       m.origen_empresa,
                       MIN(v.fecha) AS primera_fecha
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                GROUP BY m.nombre, m.origen_empresa
                HAVING MIN(v.fecha) >= '2015-01-01'
            ),
            ultimo_anio AS (
                SELECT t.anio
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                GROUP BY t.anio
                HAVING COUNT(DISTINCT t.mes) = 12
                ORDER BY t.anio DESC
                LIMIT 1
            ),
            ultimo_mes AS (
                SELECT MAX(fecha) AS fecha FROM mercado.fact_ventas
            ),
            share_actual AS (
                SELECT marca, ROUND(pct_mercado, 2) AS pct_mercado
                FROM mercado.mv_market_share
                WHERE fecha = (SELECT fecha FROM ultimo_mes)
            ),
            primer_anio_ventas AS (
                SELECT m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN primera p ON p.marca = m.nombre
                    AND t.anio = EXTRACT(YEAR FROM p.primera_fecha)::int
                GROUP BY m.nombre
            ),
            ultimo_anio_ventas AS (
                SELECT m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = (SELECT anio FROM ultimo_anio)
                GROUP BY m.nombre
            )
            SELECT
                p.marca,
                p.origen_empresa,
                TO_CHAR(p.primera_fecha, 'YYYY-MM') AS primera_venta,
                (EXTRACT(YEAR FROM (SELECT fecha FROM ultimo_mes)) * 12
                 + EXTRACT(MONTH FROM (SELECT fecha FROM ultimo_mes))
                 - EXTRACT(YEAR FROM p.primera_fecha) * 12
                 - EXTRACT(MONTH FROM p.primera_fecha)
                )::int AS meses_activa,
                COALESCE(pav.unidades, 0) AS unidades_primer_anio,
                COALESCE(uav.unidades, 0) AS unidades_ultimo_anio,
                COALESCE(sa.pct_mercado, 0) AS share_actual
            FROM primera p
            LEFT JOIN primer_anio_ventas pav ON pav.marca = p.marca
            LEFT JOIN ultimo_anio_ventas uav ON uav.marca = p.marca
            LEFT JOIN share_actual sa ON sa.marca = p.marca
            ORDER BY share_actual DESC, unidades_ultimo_anio DESC
        """)
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/seasonality")
def get_seasonality(db: Session = Depends(get_db)):
    """Patrón estacional promedio de todo el histórico."""
    rows = db.execute(
        text("""
            WITH mensual AS (
                SELECT t.mes, t.anio, t.nombre_mes,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                GROUP BY t.mes, t.anio, t.nombre_mes
            ),
            stats AS (
                SELECT mes,
                       nombre_mes,
                       ROUND(AVG(unidades))::int AS promedio,
                       MIN(unidades)::int AS minimo,
                       MAX(unidades)::int AS maximo
                FROM mensual
                GROUP BY mes, nombre_mes
            ),
            anio_min AS (
                SELECT DISTINCT ON (m.mes)
                       m.mes, m.anio AS anio_min
                FROM mensual m
                JOIN stats s ON s.mes = m.mes AND m.unidades = s.minimo
                ORDER BY m.mes, m.anio
            ),
            anio_max AS (
                SELECT DISTINCT ON (m.mes)
                       m.mes, m.anio AS anio_max
                FROM mensual m
                JOIN stats s ON s.mes = m.mes AND m.unidades = s.maximo
                ORDER BY m.mes, m.anio
            )
            SELECT
                s.mes,
                s.nombre_mes,
                s.promedio,
                s.minimo,
                s.maximo,
                amin.anio_min::int,
                amax.anio_max::int
            FROM stats s
            JOIN anio_min amin ON amin.mes = s.mes
            JOIN anio_max amax ON amax.mes = s.mes
            ORDER BY s.mes
        """)
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/yoy-growth")
def get_yoy_growth(
    anio: int | None = Query(None),
    top: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """Crecimiento YoY por marca (excluye marcas con <100 unidades)."""
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH ventas AS (
                SELECT t.anio,
                       m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE t.anio IN (CAST(:anio AS INT), CAST(:anio AS INT) - 1)
                GROUP BY t.anio, m.nombre
            ),
            pares AS (
                SELECT
                    a.marca,
                    a.unidades AS unidades_actual,
                    p.unidades AS unidades_prev,
                    ROUND(
                        (a.unidades - p.unidades)::numeric
                        / NULLIF(p.unidades, 0) * 100, 2
                    ) AS crecimiento_pct
                FROM ventas a
                JOIN ventas p ON a.marca = p.marca
                    AND a.anio = CAST(:anio AS INT)
                    AND p.anio = CAST(:anio AS INT) - 1
                WHERE a.unidades >= 100
                  AND p.unidades >= 100
            )
            SELECT marca, unidades_actual, unidades_prev, crecimiento_pct
            FROM pares
            ORDER BY crecimiento_pct DESC
            LIMIT CAST(:top AS INT)
        """),
        {"anio": anio, "top": top},
    ).mappings().all()
    return [dict(r) for r in rows]
