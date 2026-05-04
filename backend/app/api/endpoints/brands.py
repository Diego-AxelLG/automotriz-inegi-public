from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

router = APIRouter(prefix="/brands", tags=["brands"])


@router.get("/list")
def get_brands_list(db: Session = Depends(get_db)):
    """Lista todas las marcas con metadata enriquecida."""
    rows = db.execute(
        text("""
            WITH ultimo_mes AS (
                SELECT MAX(fecha) AS fecha FROM mercado.fact_ventas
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
            share_ultimo AS (
                SELECT marca, unidades,
                       ROUND(pct_mercado, 2) AS pct_mercado,
                       RANK() OVER (ORDER BY unidades DESC) AS ranking
                FROM mercado.mv_market_share
                WHERE fecha = (SELECT fecha FROM ultimo_mes)
            ),
            modelos_activos AS (
                SELECT v.marca_id,
                       COUNT(DISTINCT v.modelo_id) AS modelos_activos
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = (SELECT anio FROM ultimo_anio)
                GROUP BY v.marca_id
            )
            SELECT
                m.nombre AS marca,
                m.grupo,
                m.origen_empresa,
                TO_CHAR(MIN(v.fecha), 'YYYY-MM') AS primera_venta,
                TO_CHAR(MAX(v.fecha), 'YYYY-MM') AS ultima_venta,
                SUM(v.unidades) AS total_historico,
                COALESCE(su.ranking, NULL)::int AS ranking_actual,
                COALESCE(su.pct_mercado, 0) AS share_actual,
                COALESCE(ma.modelos_activos, 0)::int AS modelos_activos
            FROM mercado.fact_ventas v
            JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
            LEFT JOIN share_ultimo su ON su.marca = m.nombre
            LEFT JOIN modelos_activos ma ON ma.marca_id = m.marca_id
            GROUP BY m.nombre, m.grupo, m.origen_empresa,
                     su.ranking, su.pct_mercado, ma.modelos_activos
            ORDER BY total_historico DESC
        """)
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/profile")
def get_brand_profile(
    marca: str = Query(..., description="Nombre exacto de la marca"),
    db: Session = Depends(get_db),
):
    """Perfil completo de una marca con todas sus dimensiones cruzadas."""

    # --- Datos básicos ---
    basic = db.execute(
        text("""
            WITH ultimo_mes AS (
                SELECT MAX(fecha) AS fecha FROM mercado.fact_ventas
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
            share_ultimo AS (
                SELECT marca, unidades,
                       ROUND(pct_mercado, 2) AS pct_mercado,
                       RANK() OVER (ORDER BY unidades DESC) AS ranking
                FROM mercado.mv_market_share
                WHERE fecha = (SELECT fecha FROM ultimo_mes)
            )
            SELECT
                m.nombre AS marca,
                m.grupo,
                m.origen_empresa,
                TO_CHAR(MIN(v.fecha), 'YYYY-MM') AS primera_venta,
                SUM(v.unidades) AS total_historico,
                COALESCE(su.ranking, NULL)::int AS ranking_actual,
                COALESCE(su.pct_mercado, 0) AS share_actual
            FROM mercado.fact_ventas v
            JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
            LEFT JOIN share_ultimo su ON su.marca = m.nombre
            WHERE m.nombre = :marca
            GROUP BY m.nombre, m.grupo, m.origen_empresa,
                     su.ranking, su.pct_mercado
        """),
        {"marca": marca},
    ).mappings().first()

    if not basic:
        raise HTTPException(status_code=404, detail=f"Marca '{marca}' no encontrada")

    # --- Trend últimos 36 meses ---
    trend = db.execute(
        text("""
            WITH total_mes AS (
                SELECT fecha, SUM(unidades) AS total
                FROM mercado.fact_ventas
                GROUP BY fecha
            )
            SELECT t.anio_mes,
                   SUM(v.unidades) AS unidades,
                   ROUND(
                       SUM(v.unidades)::numeric
                       / NULLIF(tm.total, 0) * 100, 2
                   ) AS share
            FROM mercado.fact_ventas v
            JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
            JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            JOIN total_mes tm ON tm.fecha = v.fecha
            WHERE m.nombre = :marca
            GROUP BY v.fecha, t.anio_mes, tm.total
            ORDER BY v.fecha DESC
            LIMIT 36
        """),
        {"marca": marca},
    ).mappings().all()

    # --- Modelos top (último año) ---
    modelos_top = db.execute(
        text("""
            WITH ultimo_anio AS (
                SELECT EXTRACT(YEAR FROM MAX(fecha))::int AS anio
                FROM mercado.fact_ventas
            ),
            totales AS (
                SELECT mo.nombre AS modelo,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.nombre = :marca
                  AND t.anio = (SELECT anio FROM ultimo_anio)
                GROUP BY mo.nombre
            )
            SELECT modelo, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (), 0) * 100, 1) AS pct
            FROM totales
            ORDER BY unidades DESC
            LIMIT 10
        """),
        {"marca": marca},
    ).mappings().all()

    # --- Segmentos (último año) ---
    segmentos = db.execute(
        text("""
            WITH ultimo_anio AS (
                SELECT EXTRACT(YEAR FROM MAX(fecha))::int AS anio
                FROM mercado.fact_ventas
            ),
            totales AS (
                SELECT mo.segmento,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.nombre = :marca
                  AND t.anio = (SELECT anio FROM ultimo_anio)
                GROUP BY mo.segmento
            )
            SELECT segmento, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (), 0) * 100, 1) AS pct
            FROM totales
            ORDER BY unidades DESC
        """),
        {"marca": marca},
    ).mappings().all()

    # --- Países de origen (último año) ---
    paises_origen = db.execute(
        text("""
            WITH ultimo_anio AS (
                SELECT EXTRACT(YEAR FROM MAX(fecha))::int AS anio
                FROM mercado.fact_ventas
            ),
            totales AS (
                SELECT p.nombre AS pais,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.nombre = :marca
                  AND t.anio = (SELECT anio FROM ultimo_anio)
                GROUP BY p.nombre
            )
            SELECT pais, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (), 0) * 100, 1) AS pct
            FROM totales
            ORDER BY unidades DESC
        """),
        {"marca": marca},
    ).mappings().all()

    # --- Ranking histórico ---
    ranking_historico = db.execute(
        text("""
            SELECT anio, ranking::int, unidades_ytd AS unidades
            FROM mercado.mv_ranking_anual
            WHERE marca = :marca
            ORDER BY anio
        """),
        {"marca": marca},
    ).mappings().all()

    return {
        **dict(basic),
        "trend": [dict(r) for r in reversed(trend)],
        "modelos_top": [dict(r) for r in modelos_top],
        "segmentos": [dict(r) for r in segmentos],
        "paises_origen": [dict(r) for r in paises_origen],
        "ranking_historico": [dict(r) for r in ranking_historico],
    }


@router.get("/models")
def get_brand_models(
    marca: str = Query(..., description="Nombre exacto de la marca"),
    anio: int | None = Query(None),
    db: Session = Depends(get_db),
):
    """Todos los modelos de una marca con lifecycle."""
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH ventas_anio AS (
                SELECT v.modelo_id,
                       SUM(v.unidades) AS unidades,
                       MODE() WITHIN GROUP (ORDER BY v.origen) AS origen_principal
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.nombre = :marca
                  AND t.anio = CAST(:anio AS INT)
                GROUP BY v.modelo_id
            ),
            lifecycle AS (
                SELECT v.modelo_id,
                       TO_CHAR(MIN(v.fecha), 'YYYY-MM') AS primera_venta,
                       TO_CHAR(MAX(v.fecha), 'YYYY-MM') AS ultima_venta
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE m.nombre = :marca
                GROUP BY v.modelo_id
            )
            SELECT
                mo.nombre AS modelo,
                mo.segmento,
                mo.tipo,
                va.unidades,
                ROUND(va.unidades::numeric
                      / NULLIF(SUM(va.unidades) OVER (), 0) * 100, 1) AS pct_marca,
                va.origen_principal,
                lc.primera_venta,
                lc.ultima_venta
            FROM ventas_anio va
            JOIN mercado.dim_modelo mo ON va.modelo_id = mo.modelo_id
            JOIN lifecycle lc ON lc.modelo_id = va.modelo_id
            ORDER BY va.unidades DESC
        """),
        {"marca": marca, "anio": anio},
    ).mappings().all()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"Sin datos para marca '{marca}' en {anio}",
        )

    return [dict(r) for r in rows]
