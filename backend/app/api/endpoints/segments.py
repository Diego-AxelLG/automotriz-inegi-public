from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

router = APIRouter(prefix="/segments", tags=["segments"])


@router.get("/mix")
def get_mix(
    anio_mes: str = Query("2026-01", pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text("""
            SELECT tipo, segmento, unidades,
                   ROUND(pct_mix, 2) AS pct_mix
            FROM mercado.mv_mix_segmento
            WHERE anio_mes = :anio_mes
            ORDER BY unidades DESC
        """),
        {"anio_mes": anio_mes},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/trend")
def get_trend(meses: int = Query(36, ge=1, le=120), db: Session = Depends(get_db)):
    rows = db.execute(
        text("""
            WITH meses_top AS (
                SELECT DISTINCT fecha, anio_mes
                FROM mercado.mv_mix_segmento
                ORDER BY fecha DESC
                LIMIT CAST(:meses AS INT)
            )
            SELECT m.anio_mes, s.segmento,
                   ROUND(s.pct_mix, 2) AS pct_mix
            FROM mercado.mv_mix_segmento s
            JOIN meses_top m ON s.fecha = m.fecha
            ORDER BY m.fecha, s.segmento
        """),
        {"meses": meses},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/evolution")
def get_evolution(db: Session = Depends(get_db)):
    anio_max = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH anual AS (
                SELECT t.anio, mo.segmento,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio <= CAST(:anio_max AS INT)
                GROUP BY t.anio, mo.segmento
            )
            SELECT anio, segmento, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (PARTITION BY anio), 0) * 100, 2) AS pct
            FROM anual
            ORDER BY anio, segmento
        """),
        {"anio_max": anio_max},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/winners-losers")
def get_winners_losers(
    segmento: str = Query("SUV's"),
    anio_from: int = Query(2015, alias="from"),
    anio_to: int | None = Query(None, alias="to"),
    db: Session = Depends(get_db),
):
    if anio_to is None:
        anio_to = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH marca_seg AS (
                SELECT m.nombre AS marca, t.anio,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE mo.segmento = :segmento
                  AND t.anio IN (CAST(:anio_from AS INT), CAST(:anio_to AS INT))
                GROUP BY m.nombre, t.anio
            ),
            pivoted AS (
                SELECT marca,
                       MAX(CASE WHEN anio = CAST(:anio_from AS INT) THEN unidades END) AS unidades_from,
                       MAX(CASE WHEN anio = CAST(:anio_to AS INT) THEN unidades END) AS unidades_to
                FROM marca_seg
                GROUP BY marca
                HAVING MAX(CASE WHEN anio = CAST(:anio_from AS INT) THEN unidades END) IS NOT NULL
                   AND MAX(CASE WHEN anio = CAST(:anio_to AS INT) THEN unidades END) IS NOT NULL
            )
            SELECT marca, unidades_from, unidades_to,
                   ROUND((unidades_to - unidades_from)::numeric
                         / NULLIF(unidades_from, 0) * 100, 2) AS crecimiento_pct
            FROM pivoted
            ORDER BY crecimiento_pct DESC
        """),
        {"segmento": segmento, "anio_from": anio_from, "anio_to": anio_to},
    ).mappings().all()

    all_rows = [dict(r) for r in rows]
    winners = [r for r in all_rows if r["crecimiento_pct"] is not None and r["crecimiento_pct"] > 0][:5]
    losers = [r for r in all_rows if r["crecimiento_pct"] is not None and r["crecimiento_pct"] < 0]
    losers = losers[-5:][::-1] if len(losers) > 5 else losers[::-1]
    return {"winners": winners, "losers": losers}


@router.get("/brands")
def get_segment_brands(
    segmento: str = Query("SUV's"),
    anio: int | None = Query(None),
    db: Session = Depends(get_db),
):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            WITH seg AS (
                SELECT m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE mo.segmento = :segmento
                  AND t.anio = CAST(:anio AS INT)
                GROUP BY m.nombre
            )
            SELECT marca, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (), 0) * 100, 2) AS pct_segmento
            FROM seg
            ORDER BY unidades DESC
        """),
        {"segmento": segmento, "anio": anio},
    ).mappings().all()
    return [dict(r) for r in rows]
