from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db

router = APIRouter(prefix="/market-share", tags=["market-share"])


@router.get("/monthly")
def get_monthly(
    anio_mes: str = Query("2026-01", pattern=r"^\d{4}-\d{2}$"),
    top: int = Query(15, ge=1, le=50),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text("""
            SELECT marca, unidades,
                   ROUND(pct_mercado, 2) AS pct_mercado,
                   grupo, origen_empresa
            FROM mercado.mv_market_share
            WHERE anio_mes = :anio_mes
            ORDER BY unidades DESC
            LIMIT CAST(:top AS INT)
        """),
        {"anio_mes": anio_mes, "top": top},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/trend")
def get_trend(
    marca: str = Query("Nissan"),
    meses: int = Query(36, ge=1, le=120),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text("""
            SELECT anio_mes, ROUND(pct_mercado, 2) AS pct_mercado
            FROM mercado.mv_market_share
            WHERE marca = :marca
            ORDER BY fecha DESC
            LIMIT CAST(:meses AS INT)
        """),
        {"marca": marca, "meses": meses},
    ).mappings().all()
    return [dict(r) for r in reversed(rows)]
