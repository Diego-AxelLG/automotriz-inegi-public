"""Cross-endpoint helpers that consult dim_tiempo / fact_ventas."""

from sqlalchemy import text
from sqlalchemy.orm import Session


def get_last_complete_year(db: Session) -> int:
    """Most recent year with all 12 months loaded in fact_ventas.

    The dashboard cuts year-over-year comparisons at this boundary, so partial
    years (e.g. 2 months loaded so far) never appear as "the current year"
    against a full prior year.
    """
    return db.execute(
        text(
            """
            SELECT t.anio
            FROM mercado.fact_ventas v
            JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
            GROUP BY t.anio
            HAVING COUNT(DISTINCT t.mes) = 12
            ORDER BY t.anio DESC
            LIMIT 1
            """
        )
    ).scalar()
