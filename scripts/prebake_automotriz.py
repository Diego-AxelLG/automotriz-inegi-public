#!/usr/bin/env python3
"""
Pre-bake SQL data to static JSON files consumed by the portfolio dashboard.

Usage:
    python scripts/prebake_automotriz.py
    python scripts/prebake_automotriz.py --out /custom/path

Reads DB credentials from .env at project root.
Outputs JSON files to ~/proyectos/portfolio-landing/public/data/automotriz/ by default.
"""

import argparse
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
DEFAULT_OUTPUT_DIR = Path("./output/automotriz")
OUTPUT_DIR = DEFAULT_OUTPUT_DIR  # rebound in main() if --out is passed

load_dotenv(ENV_PATH)

PG_HOST = os.getenv("PG_HOST", "localhost")
PG_PORT = os.getenv("PG_PORT", "5432")
PG_USER = os.getenv("PG_USER", "postgres")
PG_PASSWORD = os.getenv("PG_PASSWORD", "")
PG_DATABASE = os.getenv("PG_DATABASE", "mercado_automotriz")

DATABASE_URL = (
    f"postgresql+psycopg2://{PG_USER}:{PG_PASSWORD}"
    f"@{PG_HOST}:{PG_PORT}/{PG_DATABASE}"
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)


# ---------------------------------------------------------------------------
# Custom JSON encoder
# ---------------------------------------------------------------------------

class CustomEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        return super().default(obj)


def save(filename: str, data, label: str | None = None):
    """Write data to OUTPUT_DIR/filename as JSON and print record count."""
    path = OUTPUT_DIR / filename
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, cls=CustomEncoder, ensure_ascii=False, indent=2)

    # Count records
    if isinstance(data, list):
        count = len(data)
    elif isinstance(data, dict):
        count = len(data)
    else:
        count = 1
    print(f"  {filename}: {count} records")


# ---------------------------------------------------------------------------
# Timeline helper (replicated from backend)
# ---------------------------------------------------------------------------

def get_last_complete_year(db: Session) -> int:
    """Most recent year with all 12 months loaded in fact_ventas."""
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


# ===========================================================================
# Export functions
# ===========================================================================

# --- Overview --------------------------------------------------------------

def export_overview_kpis(db: Session, anio: int):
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
    save("overview-kpis.json", dict(row))


def export_overview_trend(db: Session):
    meses = 120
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
    save("overview-trend.json", [dict(r) for r in reversed(rows)])


# --- Origin ----------------------------------------------------------------

def export_origin_summary(db: Session, anio: int):
    rows = db.execute(
        text("""
            WITH anual AS (
                SELECT origen, pais_origen, SUM(unidades) AS unidades
                FROM mercado.mv_origen_fabricacion
                WHERE fecha >= (CAST(:anio AS TEXT) || '-01-01')::date
                  AND fecha < ((CAST(:anio AS INT) + 1)::text || '-01-01')::date
                GROUP BY origen, pais_origen
            )
            SELECT origen, pais_origen, unidades,
                   ROUND(unidades::numeric / NULLIF(SUM(unidades) OVER (), 0) * 100, 2)
                       AS pct_origen
            FROM anual
            ORDER BY unidades DESC
        """),
        {"anio": anio},
    ).mappings().all()
    save("origin-summary.json", [dict(r) for r in rows])


def export_origin_trend(db: Session):
    meses = 120
    rows = db.execute(
        text("""
            WITH meses_top AS (
                SELECT DISTINCT fecha, anio_mes
                FROM mercado.mv_origen_fabricacion
                ORDER BY fecha DESC
                LIMIT CAST(:meses AS INT)
            )
            SELECT m.anio_mes, o.origen,
                   ROUND(SUM(o.unidades)::numeric
                         / NULLIF(SUM(SUM(o.unidades)) OVER (PARTITION BY m.fecha), 0)
                         * 100, 2) AS pct_origen
            FROM mercado.mv_origen_fabricacion o
            JOIN meses_top m ON o.fecha = m.fecha
            GROUP BY m.anio_mes, m.fecha, o.origen
            ORDER BY m.fecha, o.origen
        """),
        {"meses": meses},
    ).mappings().all()
    save("origin-trend.json", [dict(r) for r in reversed(rows)])


def export_origin_flows(db: Session, anio: int):
    rows = db.execute(
        text("""
            WITH base AS (
                SELECT p.nombre AS pais,
                       v.marca_id,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
                WHERE t.anio = CAST(:anio AS INT)
                GROUP BY p.nombre, v.marca_id
            ),
            por_pais AS (
                SELECT pais, SUM(unidades) AS unidades
                FROM base
                GROUP BY pais
            ),
            top_marcas AS (
                SELECT b.pais,
                       array_agg(m.nombre ORDER BY b.unidades DESC) AS marcas
                FROM (
                    SELECT pais, marca_id, unidades,
                           ROW_NUMBER() OVER (PARTITION BY pais ORDER BY unidades DESC) AS rn
                    FROM base
                ) b
                JOIN mercado.dim_marca m ON b.marca_id = m.marca_id
                WHERE b.rn <= 3
                GROUP BY b.pais
            )
            SELECT pp.pais, pp.unidades,
                   ROUND(pp.unidades::numeric
                         / NULLIF(SUM(pp.unidades) OVER (), 0) * 100, 2) AS pct,
                   COALESCE(tm.marcas, ARRAY[]::text[]) AS marcas_principales
            FROM por_pais pp
            LEFT JOIN top_marcas tm ON pp.pais = tm.pais
            ORDER BY pp.unidades DESC
        """),
        {"anio": anio},
    ).mappings().all()
    save("origin-flows.json", [dict(r) for r in rows])


def export_origin_brand_origin(db: Session, anio: int):
    rows = db.execute(
        text("""
            WITH base AS (
                SELECT m.nombre AS marca, v.origen,
                       p.nombre AS pais,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
                WHERE t.anio = CAST(:anio AS INT)
                GROUP BY m.nombre, v.origen, p.nombre
            ),
            por_marca AS (
                SELECT marca, SUM(unidades) AS total
                FROM base
                GROUP BY marca
            ),
            origen_pct AS (
                SELECT b.marca,
                       ROUND(SUM(CASE WHEN b.origen = 'NACIONAL' THEN b.unidades ELSE 0 END)::numeric
                             / NULLIF(pm.total, 0) * 100, 2) AS pct_nacional,
                       ROUND(SUM(CASE WHEN b.origen = 'IMPORTADO' THEN b.unidades ELSE 0 END)::numeric
                             / NULLIF(pm.total, 0) * 100, 2) AS pct_importado
                FROM base b
                JOIN por_marca pm ON b.marca = pm.marca
                GROUP BY b.marca, pm.total
            ),
            paises AS (
                SELECT b.marca, b.pais,
                       ROUND(b.unidades::numeric / NULLIF(pm.total, 0) * 100, 2) AS pct
                FROM base b
                JOIN por_marca pm ON b.marca = pm.marca
                ORDER BY b.marca, b.unidades DESC
            )
            SELECT op.marca, op.pct_nacional, op.pct_importado,
                   (SELECT json_agg(json_build_object('pais', p.pais, 'pct', p.pct)
                                    ORDER BY p.pct DESC)
                    FROM paises p WHERE p.marca = op.marca
                   ) AS paises
            FROM origen_pct op
            ORDER BY (op.pct_nacional + op.pct_importado) DESC, op.marca
        """),
        {"anio": anio},
    ).mappings().all()
    save("origin-brand-origin.json", [dict(r) for r in rows])


def export_origin_national_production(db: Session, anio_to: int):
    rows = db.execute(
        text("""
            WITH anual AS (
                SELECT t.anio,
                       SUM(v.unidades) AS total,
                       SUM(CASE WHEN v.origen = 'NACIONAL' THEN v.unidades ELSE 0 END) AS nacional
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio <= CAST(:anio_to AS INT)
                GROUP BY t.anio
            ),
            top_prod AS (
                SELECT t.anio, m.nombre AS marca,
                       SUM(v.unidades) AS unidades,
                       ROW_NUMBER() OVER (PARTITION BY t.anio
                                          ORDER BY SUM(v.unidades) DESC) AS rn
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE v.origen = 'NACIONAL'
                  AND t.anio <= CAST(:anio_to AS INT)
                GROUP BY t.anio, m.nombre
            )
            SELECT a.anio,
                   ROUND(a.nacional::numeric / NULLIF(a.total, 0) * 100, 2) AS pct_nacional,
                   (SELECT json_agg(json_build_object(
                               'marca', tp.marca,
                               'pct_produccion', ROUND(tp.unidades::numeric
                                                       / NULLIF(a.nacional, 0) * 100, 2))
                            ORDER BY tp.unidades DESC)
                    FROM top_prod tp
                    WHERE tp.anio = a.anio AND tp.rn <= 5
                   ) AS top_productores
            FROM anual a
            ORDER BY a.anio
        """),
        {"anio_to": anio_to},
    ).mappings().all()
    save("origin-national-production.json", [dict(r) for r in rows])


# --- Brands ----------------------------------------------------------------

def export_brands_list(db: Session):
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
    data = [dict(r) for r in rows]
    save("brands-list.json", data)
    return data  # reuse brand names for keyed exports


def export_brands_profiles(db: Session, brand_names: list[str]):
    result = {}
    for marca in brand_names:
        # --- basic ---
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
            continue

        # --- trend ---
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

        # --- modelos top ---
        modelos_top = db.execute(
            text("""
                WITH ultimo_anio AS (
                    SELECT t.anio
                    FROM mercado.fact_ventas v
                    JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                    GROUP BY t.anio
                    HAVING COUNT(DISTINCT t.mes) = 12
                    ORDER BY t.anio DESC
                    LIMIT 1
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

        # --- segmentos ---
        segmentos = db.execute(
            text("""
                WITH ultimo_anio AS (
                    SELECT t.anio
                    FROM mercado.fact_ventas v
                    JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                    GROUP BY t.anio
                    HAVING COUNT(DISTINCT t.mes) = 12
                    ORDER BY t.anio DESC
                    LIMIT 1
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

        # --- paises origen ---
        paises_origen = db.execute(
            text("""
                WITH ultimo_anio AS (
                    SELECT t.anio
                    FROM mercado.fact_ventas v
                    JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                    GROUP BY t.anio
                    HAVING COUNT(DISTINCT t.mes) = 12
                    ORDER BY t.anio DESC
                    LIMIT 1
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

        # --- ranking historico ---
        ranking_historico = db.execute(
            text("""
                SELECT anio, ranking::int, unidades_ytd AS unidades
                FROM mercado.mv_ranking_anual
                WHERE marca = :marca
                ORDER BY anio
            """),
            {"marca": marca},
        ).mappings().all()

        result[marca] = {
            **dict(basic),
            "trend": [dict(r) for r in reversed(trend)],
            "modelos_top": [dict(r) for r in modelos_top],
            "segmentos": [dict(r) for r in segmentos],
            "paises_origen": [dict(r) for r in paises_origen],
            "ranking_historico": [dict(r) for r in ranking_historico],
        }

    save("brands-profiles.json", result)


def export_brands_models(db: Session, brand_names: list[str], anio: int):
    result = {}
    for marca in brand_names:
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

        if rows:
            result[marca] = [dict(r) for r in rows]

    save("brands-models.json", result)


# --- Market share ----------------------------------------------------------

def export_market_share_monthly(db: Session):
    # Get all available anio_mes values
    months = db.execute(
        text("SELECT DISTINCT anio_mes FROM mercado.mv_market_share ORDER BY anio_mes")
    ).mappings().all()

    result = {}
    for m in months:
        anio_mes = m["anio_mes"]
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
            {"anio_mes": anio_mes, "top": 15},
        ).mappings().all()
        result[anio_mes] = [dict(r) for r in rows]

    save("market-share-monthly.json", result)


def export_market_share_trend(db: Session, brand_names: list[str]):
    result = {}
    for marca in brand_names:
        rows = db.execute(
            text("""
                SELECT anio_mes, ROUND(pct_mercado, 2) AS pct_mercado
                FROM mercado.mv_market_share
                WHERE marca = :marca
                ORDER BY fecha DESC
                LIMIT CAST(:meses AS INT)
            """),
            {"marca": marca, "meses": 120},
        ).mappings().all()
        if rows:
            result[marca] = [dict(r) for r in reversed(rows)]

    save("market-share-trend.json", result)


# --- Segments --------------------------------------------------------------

def export_segments_evolution(db: Session, anio_to: int):
    rows = db.execute(
        text("""
            WITH anual AS (
                SELECT t.anio, mo.segmento,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                WHERE t.anio <= CAST(:anio_to AS INT)
                GROUP BY t.anio, mo.segmento
            )
            SELECT anio, segmento, unidades,
                   ROUND(unidades::numeric
                         / NULLIF(SUM(unidades) OVER (PARTITION BY anio), 0) * 100, 2) AS pct
            FROM anual
            ORDER BY anio, segmento
        """),
        {"anio_to": anio_to},
    ).mappings().all()
    save("segments-evolution.json", [dict(r) for r in rows])


def export_segments_trend(db: Session):
    meses = 120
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
    save("segments-trend.json", [dict(r) for r in rows])


def export_segments_mix(db: Session):
    # Get all available anio_mes values
    months = db.execute(
        text("SELECT DISTINCT anio_mes FROM mercado.mv_mix_segmento ORDER BY anio_mes")
    ).mappings().all()

    result = {}
    for m in months:
        anio_mes = m["anio_mes"]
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
        result[anio_mes] = [dict(r) for r in rows]

    save("segments-mix.json", result)


def export_segments_brands(db: Session, anio: int):
    segmentos = ["SUV's", "Subcompactos", "Compactos", "Pick Ups", "De Lujo", "Minivans", "Deportivos"]
    result = {}
    for segmento in segmentos:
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
        result[segmento] = [dict(r) for r in rows]

    save("segments-brands.json", result)


def export_segments_winners_losers(db: Session, anio_to: int):
    segmentos = ["SUV's", "Subcompactos", "Compactos", "Pick Ups", "De Lujo", "Minivans", "Deportivos"]
    anio_from = 2015

    result = {}
    for segmento in segmentos:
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
        result[segmento] = {"winners": winners, "losers": losers}

    save("segments-winners-losers.json", result)


# --- Ranking ---------------------------------------------------------------

def export_ranking_annual(db: Session):
    # Get all available years
    years = db.execute(
        text("SELECT DISTINCT anio FROM mercado.mv_ranking_anual ORDER BY anio")
    ).mappings().all()

    result = {}
    for y in years:
        anio = y["anio"]
        rows = db.execute(
            text("""
                SELECT ranking, marca, unidades_ytd, grupo, origen_empresa
                FROM mercado.mv_ranking_anual
                WHERE anio = CAST(:anio AS INT)
                ORDER BY ranking
                LIMIT CAST(:top AS INT)
            """),
            {"anio": anio, "top": 20},
        ).mappings().all()
        result[str(anio)] = [dict(r) for r in rows]

    save("ranking-annual.json", result)


def export_ranking_history(db: Session, brand_names: list[str], anio_to: int):
    result = {}
    for marca in brand_names:
        rows = db.execute(
            text("""
                SELECT anio, ranking, unidades_ytd
                FROM mercado.mv_ranking_anual
                WHERE marca = :marca
                  AND anio <= CAST(:anio_to AS INT)
                ORDER BY anio
            """),
            {"marca": marca, "anio_to": anio_to},
        ).mappings().all()
        if rows:
            result[marca] = [dict(r) for r in rows]

    save("ranking-history.json", result)


# --- Competition -----------------------------------------------------------

def export_competition_concentration(db: Session, anio_to: int):
    rows = db.execute(
        text("""
            WITH ventas_anio AS (
                SELECT t.anio,
                       m.nombre AS marca,
                       SUM(v.unidades) AS unidades
                FROM mercado.fact_ventas v
                JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
                JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
                WHERE t.anio <= CAST(:anio_to AS INT)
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
        {"anio_to": anio_to},
    ).mappings().all()
    save("competition-concentration.json", [dict(r) for r in rows])


def export_competition_movers(db: Session, anio: int):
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
    data = {
        "gainers": all_rows[:5],
        "losers": list(reversed(all_rows[-5:])),
    }
    save("competition-movers.json", data)


def export_competition_entrants(db: Session):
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
    save("competition-entrants.json", [dict(r) for r in rows])


def export_competition_seasonality(db: Session):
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
    save("competition-seasonality.json", [dict(r) for r in rows])


def export_competition_yoy_growth(db: Session, anio: int):
    top = 50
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
    save("competition-yoy-growth.json", [dict(r) for r in rows])


# --- China -----------------------------------------------------------------

def export_china_overview(db: Session):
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
    save("china-overview.json", dict(row))


def export_china_vs_incumbents(db: Session, anio: int):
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
    save("china-vs-incumbents.json", [dict(r) for r in rows])


def export_china_segments(db: Session, anio: int):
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
    save("china-segments.json", [dict(r) for r in rows])


def export_china_models(db: Session, anio: int):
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
    save("china-models.json", [dict(r) for r in rows])


# --- Timeline --------------------------------------------------------------

def export_timeline_snapshots(db: Session, anio_to: int):
    # Only emit snapshots for complete years (skip partial year-to-date data).
    years = db.execute(
        text(
            "SELECT DISTINCT anio FROM mercado.mv_ranking_anual "
            "WHERE anio <= CAST(:anio_to AS INT) ORDER BY anio"
        ),
        {"anio_to": anio_to},
    ).mappings().all()

    result = {}
    for y in years:
        anio = y["anio"]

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

        result[str(anio)] = {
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

    save("timeline-snapshots.json", result)


# ===========================================================================
# Main
# ===========================================================================

def main():
    global OUTPUT_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Output directory for JSON files (default: %(default)s)",
    )
    args = parser.parse_args()
    OUTPUT_DIR = args.out
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Writing to: {OUTPUT_DIR}")

    print("Connecting to database...")
    db = SessionLocal()

    try:
        last_year = get_last_complete_year(db)
        print(f"Last complete year: {last_year}")

        print("\n=== Simple exports ===")

        print("\n-- Overview --")
        export_overview_kpis(db, last_year)
        export_overview_trend(db)

        print("\n-- Origin --")
        export_origin_summary(db, last_year)
        export_origin_trend(db)
        export_origin_flows(db, last_year)
        export_origin_brand_origin(db, last_year)
        export_origin_national_production(db, last_year)

        print("\n-- Brands --")
        brands_data = export_brands_list(db)
        brand_names = [b["marca"] for b in brands_data]

        print("\n-- Segments --")
        export_segments_evolution(db, last_year)
        export_segments_trend(db)

        print("\n-- Competition --")
        export_competition_concentration(db, last_year)
        export_competition_movers(db, last_year)
        export_competition_entrants(db)
        export_competition_seasonality(db)
        export_competition_yoy_growth(db, last_year)

        print("\n-- China --")
        export_china_overview(db)
        export_china_vs_incumbents(db, last_year)
        export_china_segments(db, last_year)
        export_china_models(db, last_year)

        print("\n=== Keyed exports ===")

        print("\n-- Brands (keyed) --")
        export_brands_profiles(db, brand_names)
        export_brands_models(db, brand_names, last_year)

        print("\n-- Market share (keyed) --")
        export_market_share_monthly(db)
        export_market_share_trend(db, brand_names)

        print("\n-- Segments (keyed) --")
        export_segments_mix(db)
        export_segments_brands(db, last_year)
        export_segments_winners_losers(db, last_year)

        print("\n-- Ranking (keyed) --")
        export_ranking_annual(db)
        export_ranking_history(db, brand_names, last_year)

        print("\n-- Timeline (keyed) --")
        export_timeline_snapshots(db, last_year)

        print("\nDone! All files written to:", OUTPUT_DIR)

    finally:
        db.close()


if __name__ == "__main__":
    main()
