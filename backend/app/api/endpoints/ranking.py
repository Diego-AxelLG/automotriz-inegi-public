from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.queries import get_last_complete_year

router = APIRouter(prefix="/ranking", tags=["ranking"])


@router.get("/annual")
def get_annual(
    anio: int | None = Query(None),
    top: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    if anio is None:
        anio = get_last_complete_year(db)
    rows = db.execute(
        text("""
            SELECT ranking, marca, unidades_ytd, grupo, origen_empresa
            FROM mercado.mv_ranking_anual
            WHERE anio = CAST(:anio AS INT)
            ORDER BY ranking
            LIMIT CAST(:top AS INT)
        """),
        {"anio": anio, "top": top},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/history")
def get_history(marca: str = Query("KIA"), db: Session = Depends(get_db)):
    anio_max = get_last_complete_year(db)
    rows = db.execute(
        text("""
            SELECT anio, ranking, unidades_ytd
            FROM mercado.mv_ranking_anual
            WHERE marca = :marca
              AND anio <= CAST(:anio_max AS INT)
            ORDER BY anio
        """),
        {"marca": marca, "anio_max": anio_max},
    ).mappings().all()
    return [dict(r) for r in rows]
