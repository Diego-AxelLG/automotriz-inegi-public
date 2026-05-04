from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db

router = APIRouter(prefix="/timeline", tags=["timeline"])


def _generate_insight(top10, segmentos, china_share):
    parts = []
    if top10 and top10[0]["share"] > 25:
        parts.append(f"{top10[0]['marca']} domina con {top10[0]['share']}%")
    elif top10:
        top3_share = sum(r["share"] for r in top10[:3])
        if top3_share < 45:
            parts.append(f"Mercado fragmentado — top 3 solo controlan {top3_share:.1f}%")
        else:
            parts.append(f"{top10[0]['marca']} lidera con {top10[0]['share']}%")
    if segmentos:
        top_seg = segmentos[0]
        parts.append(f"Las {top_seg['segmento']} representan el {top_seg['pct']}% del mercado")
    if china_share and china_share > 3:
        parts.append(f"Marcas chinas alcanzan {china_share}% combinado")
    return ". ".join(parts) + "." if parts else ""


@router.get("/snapshot")
def get_snapshot(anio: int = Query(2015), db: Session = Depends(get_db)):
    total_row = db.execute(
        text("""
            SELECT SUM(v.unidades) AS total,
                   COUNT(DISTINCT v.marca_id) AS marcas_activas
            FROM mercado.fact_ventas v
            JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            WHERE t.anio = CAST(:anio AS INT)
        """),
        {"anio": anio},
    ).mappings().one()
    total = total_row["total"] or 0
    marcas_activas = total_row["marcas_activas"] or 0

    top10_rows = db.execute(
        text("""
            SELECT marca, unidades_ytd AS unidades,
                   ROUND(unidades_ytd::numeric / NULLIF(:total, 0) * 100, 2) AS share
            FROM mercado.mv_ranking_anual
            WHERE anio = CAST(:anio AS INT)
            ORDER BY ranking
            LIMIT 10
        """),
        {"anio": anio, "total": total},
    ).mappings().all()
    top10 = [dict(r) for r in top10_rows]

    seg_rows = db.execute(
        text("""
            SELECT mo.segmento,
                   ROUND(SUM(v.unidades)::numeric / NULLIF(:total, 0) * 100, 2) AS pct
            FROM mercado.fact_ventas v
            JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
            JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            WHERE t.anio = CAST(:anio AS INT)
            GROUP BY mo.segmento
            ORDER BY SUM(v.unidades) DESC
        """),
        {"anio": anio, "total": total},
    ).mappings().all()
    segmentos = [dict(r) for r in seg_rows]

    origen_row = db.execute(
        text("""
            WITH imp AS (
                SELECT v.origen,
                       SUM(v.unidades) AS unidades,
                       p.nombre AS pais
                FROM mercado.fact_ventas v
                JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio = CAST(:anio AS INT)
                  AND v.origen = 'IMPORTADO'
                GROUP BY v.origen, p.nombre
                ORDER BY SUM(v.unidades) DESC
                LIMIT 1
            )
            SELECT ROUND(SUM(CASE WHEN v.origen = 'NACIONAL' THEN v.unidades ELSE 0 END)::numeric
                         / NULLIF(:total, 0) * 100, 2) AS pct_nacional,
                   (SELECT pais FROM imp) AS top_importador
            FROM mercado.fact_ventas v
            JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            WHERE t.anio = CAST(:anio AS INT)
        """),
        {"anio": anio, "total": total},
    ).mappings().one()

    china_row = db.execute(
        text("""
            SELECT ROUND(SUM(ms.unidades)::numeric / NULLIF(:total, 0) * 100, 2) AS share
            FROM mercado.mv_market_share ms
            JOIN mercado.dim_marca m ON ms.marca = m.nombre
            WHERE m.origen_empresa = 'China'
              AND ms.anio = CAST(:anio AS INT)
        """),
        {"anio": anio, "total": total},
    ).mappings().one()
    china_share = float(china_row["share"]) if china_row["share"] else 0

    insight = _generate_insight(top10, segmentos, china_share)

    return {
        "anio": anio,
        "total_unidades": total,
        "top10": top10,
        "segmentos": segmentos,
        "origen": {
            "pct_nacional": float(origen_row["pct_nacional"]) if origen_row["pct_nacional"] else 0,
            "top_importador": origen_row["top_importador"],
        },
        "marcas_activas": marcas_activas,
        "insight": insight,
    }
