"""Refresh de vistas materializadas del schema mercado."""

import time

from sqlalchemy import text

from etl.utils import DatabaseConnector, log_etl

VIEWS = [
    "mercado.mv_market_share",
    "mercado.mv_ranking_anual",
    "mercado.mv_mix_segmento",
    "mercado.mv_origen_fabricacion",
]


def main():
    print("=== Refresh Materialized Views ===\n")
    t_start = time.perf_counter()
    db = DatabaseConnector()
    engine = db.get_engine()

    for view in VIEWS:
        t0 = time.perf_counter()
        with engine.connect() as conn:
            conn.execute(text(f"REFRESH MATERIALIZED VIEW {view}"))
            conn.commit()
        elapsed = time.perf_counter() - t0
        print(f"  {view}: {elapsed:.1f}s")

    duracion = time.perf_counter() - t_start
    log_etl(engine, "refresh_views", len(VIEWS), duracion,
            mensaje=f"Refreshed: {', '.join(v.split('.')[1] for v in VIEWS)}")
    print(f"\n  Total: {duracion:.1f}s")


if __name__ == "__main__":
    main()
