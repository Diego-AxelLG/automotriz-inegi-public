from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

CHINESE_BRANDS = (
    "Changan", "Chirey", "Foton", "Geely", "Great Wall Motor",
    "JAC", "JETOUR", "Lynk&Co", "MG Motor", "Omoda", "Zeekr",
)

router = APIRouter(prefix="/china", tags=["china"])


@router.get("/overview")
def get_overview(db: Session = Depends(get_db)):
    row = db.execute(
        text("""
            WITH chinese AS (
                SELECT m.nombre AS marca, t.anio, t.mes, t.anio_mes,
                       v.fecha, SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.origen_empresa = 'China'
                GROUP BY m.nombre, t.anio, t.mes, t.anio_mes, v.fecha
            ),
            ultimo_mes AS (
                SELECT MAX(fecha) AS fecha FROM chinese
            ),
            anio_corte AS (
                SELECT t.anio
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                GROUP BY t.anio
                HAVING COUNT(DISTINCT t.mes) = 12
                ORDER BY t.anio DESC
                LIMIT 1
            ),
            stats AS (
                SELECT
                    COUNT(DISTINCT marca) AS total_marcas,
                    (SELECT SUM(unidades) FROM chinese
                     WHERE fecha = (SELECT fecha FROM ultimo_mes)) AS unidades_ultimo_mes
                FROM chinese
            ),
            share_actual AS (
                SELECT ROUND(
                    SUM(CASE WHEN m.origen_empresa = 'China' THEN ms.unidades ELSE 0 END)::numeric
                    / NULLIF(SUM(ms.unidades), 0) * 100, 2) AS share
                FROM mercado.mv_market_share ms
                JOIN mercado.dim_marca m ON ms.marca = m.nombre
                WHERE ms.anio = (SELECT anio FROM anio_corte)
            ),
            share_prev AS (
                SELECT ROUND(
                    SUM(CASE WHEN m.origen_empresa = 'China' THEN ms.unidades ELSE 0 END)::numeric
                    / NULLIF(SUM(ms.unidades), 0) * 100, 2) AS share
                FROM mercado.mv_market_share ms
                JOIN mercado.dim_marca m ON ms.marca = m.nombre
                WHERE ms.anio = (SELECT anio - 1 FROM anio_corte)
            ),
            primera AS (
                SELECT marca, MIN(anio_mes) AS fecha
                FROM chinese
                GROUP BY marca
                ORDER BY MIN(fecha)
                LIMIT 1
            ),
            ultima AS (
                SELECT marca, MIN(anio_mes) AS fecha
                FROM chinese
                GROUP BY marca
                ORDER BY MIN(fecha) DESC
                LIMIT 1
            ),
            superaron AS (
                SELECT ms.marca
                FROM mercado.mv_market_share ms
                JOIN mercado.dim_marca m ON ms.marca = m.nombre
                WHERE m.origen_empresa != 'China'
                  AND ms.anio = (SELECT anio FROM anio_corte)
                GROUP BY ms.marca
                HAVING ROUND(SUM(ms.unidades)::numeric
                       / NULLIF((SELECT SUM(unidades) FROM mercado.mv_market_share
                                 WHERE anio = (SELECT anio FROM anio_corte)), 0)
                       * 100, 2) < (SELECT share FROM share_actual)
            )
            SELECT s.total_marcas,
                   sa.share AS share_combinado,
                   s.unidades_ultimo_mes,
                   CASE WHEN sp.share > 0
                        THEN ROUND((sa.share - sp.share) / sp.share * 100, 2)
                        ELSE NULL END AS yoy_crecimiento_pct,
                   (SELECT array_agg(marca ORDER BY marca) FROM superaron) AS superaron,
                   json_build_object('nombre', p.marca, 'fecha', p.fecha) AS primera_marca,
                   json_build_object('nombre', u.marca, 'fecha', u.fecha) AS ultima_marca
            FROM stats s, share_actual sa, share_prev sp, primera p, ultima u
        """),
    ).mappings().one()
    return dict(row)


@router.get("/vs-incumbents")
def get_vs_incumbents(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH totales AS (
                SELECT SUM(unidades) AS total
                FROM mercado.mv_market_share
                WHERE anio = CAST(:anio AS INT)
            ),
            china_combined AS (
                SELECT 'Chinas combinadas' AS grupo,
                       SUM(ms.unidades) AS unidades,
                       ROUND(SUM(ms.unidades)::numeric
                             / NULLIF((SELECT total FROM totales), 0) * 100, 2) AS share
                FROM mercado.mv_market_share ms
                JOIN mercado.dim_marca m ON ms.marca = m.nombre
                WHERE m.origen_empresa = 'China'
                  AND ms.anio = CAST(:anio AS INT)
            ),
            no_china AS (
                SELECT ms.marca AS grupo,
                       SUM(ms.unidades) AS unidades,
                       ROUND(SUM(ms.unidades)::numeric
                             / NULLIF((SELECT total FROM totales), 0) * 100, 2) AS share
                FROM mercado.mv_market_share ms
                JOIN mercado.dim_marca m ON ms.marca = m.nombre
                WHERE m.origen_empresa != 'China'
                  AND ms.anio = CAST(:anio AS INT)
                GROUP BY ms.marca
                HAVING ROUND(SUM(ms.unidades)::numeric
                             / NULLIF((SELECT total FROM totales), 0) * 100, 2)
                       < (SELECT share FROM china_combined)
            )
            SELECT * FROM china_combined
            UNION ALL
            SELECT * FROM no_china
            ORDER BY share DESC
        """),
        {"anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/segments")
def get_china_segments(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH china_seg AS (
                SELECT mo.segmento, SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.origen_empresa = 'China'
                  AND t.anio = CAST(:anio AS INT)
                GROUP BY mo.segmento
            )
            SELECT segmento, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (), 0) * 100, 2) AS pct
            FROM china_seg
            ORDER BY unidades DESC
        """),
        {"anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/models")
def get_china_models(anio: int | None = Query(None), db: Session = Depends(get_db)):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH china_models AS (
                SELECT m.nombre AS marca, mo.nombre AS modelo,
                       mo.segmento, SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE m.origen_empresa = 'China'
                  AND t.anio = CAST(:anio AS INT)
                GROUP BY m.nombre, mo.nombre, mo.segmento
            ),
            total_chinas AS (
                SELECT SUM(unidades) AS total FROM china_models
            ),
            seg_rank AS (
                SELECT mo.segmento, m2.nombre AS marca, mo2.nombre AS modelo,
                       SUM(v.unidades) AS unidades,
                       RANK() OVER (PARTITION BY mo.segmento
                                    ORDER BY SUM(v.unidades) DESC) AS ranking_segmento
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m2 ON v.marca_id = m2.marca_id
                JOIN mercado.dim_modelo mo2 ON v.modelo_id = mo2.modelo_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT)
                GROUP BY mo.segmento, m2.nombre, mo2.nombre
            )
            SELECT cm.marca, cm.modelo, cm.segmento, cm.unidades,
                   ROUND(cm.unidades::numeric
                         / NULLIF((SELECT total FROM total_chinas), 0) * 100, 2) AS pct_chinas,
                   sr.ranking_segmento
            FROM china_models cm
            JOIN seg_rank sr ON cm.marca = sr.marca AND cm.modelo = sr.modelo
            ORDER BY cm.unidades DESC
        """),
        {"anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]
