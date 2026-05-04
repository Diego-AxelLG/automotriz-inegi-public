"""ETL INEGI RAIAVL — Ventas mensuales de vehiculos ligeros 2005-2026."""

import argparse
import datetime as dt
import time
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from etl.utils import DatabaseConnector, log_etl

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "inegi"
CSV_DIR = DATA_DIR / "conjunto_de_datos"
CAT_DIR = DATA_DIR / "catalogos"

CURRENT_YEAR = dt.date.today().year


def read_csv_safe(path: Path) -> pd.DataFrame:
    """Lee un CSV probando utf-8 primero, latin-1 como fallback."""
    for enc in ("utf-8", "latin-1"):
        try:
            return pd.read_csv(path, encoding=enc, dtype=str)
        except UnicodeDecodeError:
            continue
    raise RuntimeError(f"No se pudo leer {path} con utf-8 ni latin-1")


def load_paises(engine):
    """Paso 1: Cargar catalogo de paises."""
    cat = pd.read_csv(CAT_DIR / "tc_pais_origen.csv", dtype=str)
    with engine.connect() as conn:
        for _, row in cat.iterrows():
            conn.execute(
                text("""
                    INSERT INTO mercado.dim_pais_origen (pais_origen_id, nombre)
                    VALUES (:id, :nombre)
                    ON CONFLICT DO NOTHING
                """),
                {"id": int(row["ID_PAIS_ORIGEN"]), "nombre": row["DESC_PAIS_ORIGEN"].strip()},
            )
        conn.commit()
    print(f"  dim_pais_origen: {len(cat)} paises cargados")


def read_csvs(full: bool) -> pd.DataFrame:
    """Paso 2: Leer y concatenar CSVs."""
    if full:
        files = sorted(CSV_DIR.glob("raiavl_venta_mensual_tr_cifra_*.csv"))
    else:
        files = list(CSV_DIR.glob(f"raiavl_venta_mensual_tr_cifra_{CURRENT_YEAR}.csv"))
        if not files:
            raise FileNotFoundError(f"No se encontro CSV para {CURRENT_YEAR}")

    frames = []
    for f in files:
        df = read_csv_safe(f)
        frames.append(df)
        print(f"  Leido: {f.name} ({len(df):,} filas)")

    df = pd.concat(frames, ignore_index=True)

    # Strip whitespace en columnas string
    str_cols = df.select_dtypes(include="object").columns
    df.loc[:, str_cols] = df[str_cols].apply(lambda c: c.str.strip())

    # Convertir UNI_VEH a numerico y limpiar
    df.loc[:, "UNI_VEH"] = pd.to_numeric(df["UNI_VEH"], errors="coerce")
    before = len(df)
    df = df.dropna(subset=["UNI_VEH"])
    df = df[df["UNI_VEH"] > 0].copy()
    dropped = before - len(df)
    if dropped:
        print(f"  Filas eliminadas (UNI_VEH nulo o 0): {dropped:,}")

    df["ANIO"] = df["ANIO"].astype(int)
    df["ID_MES"] = df["ID_MES"].astype(int)
    df["ID_PAIS_ORIGEN"] = df["ID_PAIS_ORIGEN"].astype(int)
    df["UNI_VEH"] = df["UNI_VEH"].astype(int)

    print(f"  Total filas limpias: {len(df):,}")
    return df


def load_marcas(engine, df: pd.DataFrame) -> dict[str, int]:
    """Paso 3: Cargar dim_marca y retornar lookup {nombre: marca_id}."""
    marcas = df["MARCA"].unique()
    with engine.connect() as conn:
        for m in marcas:
            conn.execute(
                text("INSERT INTO mercado.dim_marca (nombre) VALUES (:n) ON CONFLICT DO NOTHING"),
                {"n": m},
            )
        conn.commit()
        rows = conn.execute(text("SELECT marca_id, nombre FROM mercado.dim_marca")).fetchall()
    lookup = {r[1]: r[0] for r in rows}
    print(f"  dim_marca: {len(marcas)} marcas ({len(lookup)} total en DB)")
    return lookup


def load_modelos(engine, df: pd.DataFrame, marca_lookup: dict[str, int]) -> dict[tuple, int]:
    """Paso 4: Cargar dim_modelo y retornar lookup {(marca_id, nombre): modelo_id}."""
    combos = df[["MARCA", "MODELO", "TIPO", "SEGMENTO"]].drop_duplicates()
    with engine.connect() as conn:
        for _, row in combos.iterrows():
            mid = marca_lookup[row["MARCA"]]
            conn.execute(
                text("""
                    INSERT INTO mercado.dim_modelo (marca_id, nombre, tipo, segmento)
                    VALUES (:marca_id, :nombre, :tipo, :segmento)
                    ON CONFLICT (marca_id, nombre) DO NOTHING
                """),
                {"marca_id": mid, "nombre": row["MODELO"], "tipo": row["TIPO"], "segmento": row["SEGMENTO"]},
            )
        conn.commit()
        rows = conn.execute(text("SELECT modelo_id, marca_id, nombre FROM mercado.dim_modelo")).fetchall()
    lookup = {(r[1], r[2]): r[0] for r in rows}
    print(f"  dim_modelo: {len(combos):,} combinaciones ({len(lookup)} total en DB)")
    return lookup


def load_fact_ventas(engine, df: pd.DataFrame, marca_lookup: dict, modelo_lookup: dict):
    """Paso 5: Cargar fact_ventas en batches por ano."""
    total = 0
    for anio, grp in df.groupby("ANIO"):
        t0 = time.perf_counter()
        rows_batch = []
        for _, r in grp.iterrows():
            mid = marca_lookup[r["MARCA"]]
            modelo_id = modelo_lookup[(mid, r["MODELO"])]
            fecha = dt.date(r["ANIO"], r["ID_MES"], 1)
            rows_batch.append({
                "fecha": fecha,
                "marca_id": mid,
                "modelo_id": modelo_id,
                "pais_origen_id": r["ID_PAIS_ORIGEN"],
                "origen": r["ORIGEN"],
                "unidades": r["UNI_VEH"],
                "estatus_cifra": r["ESTATUS"],
            })

            if len(rows_batch) >= 10_000:
                _insert_batch(engine, rows_batch)
                total += len(rows_batch)
                rows_batch = []

        if rows_batch:
            _insert_batch(engine, rows_batch)
            total += len(rows_batch)

        elapsed = time.perf_counter() - t0
        print(f"  Ano {anio}: {len(grp):,} filas cargadas ({elapsed:.1f}s)")

    print(f"  fact_ventas total insertadas: {total:,}")
    return total


def _insert_batch(engine, rows: list[dict]):
    with engine.connect() as conn:
        conn.execute(
            text("""
                INSERT INTO mercado.fact_ventas
                    (fecha, marca_id, modelo_id, pais_origen_id, origen, unidades, estatus_cifra)
                VALUES
                    (:fecha, :marca_id, :modelo_id, :pais_origen_id, :origen, :unidades, :estatus_cifra)
                ON CONFLICT (fecha, modelo_id, pais_origen_id, origen)
                DO UPDATE SET unidades = EXCLUDED.unidades,
                              estatus_cifra = EXCLUDED.estatus_cifra
            """),
            rows,
        )
        conn.commit()


def main():
    parser = argparse.ArgumentParser(description="ETL INEGI RAIAVL")
    parser.add_argument("--full", action="store_true", help="Procesar todos los CSVs (2005-2026)")
    args = parser.parse_args()

    mode = "full" if args.full else f"incremental ({CURRENT_YEAR})"
    print(f"=== ETL RAIAVL — modo {mode} ===\n")

    t_start = time.perf_counter()
    db = DatabaseConnector()
    engine = db.get_engine()

    print("[1/5] Cargando catalogo de paises...")
    load_paises(engine)

    print("[2/5] Leyendo CSVs...")
    df = read_csvs(args.full)

    print("[3/5] Cargando dim_marca...")
    marca_lookup = load_marcas(engine, df)

    print("[4/5] Cargando dim_modelo...")
    modelo_lookup = load_modelos(engine, df, marca_lookup)

    print("[5/5] Cargando fact_ventas...")
    total_rows = load_fact_ventas(engine, df, marca_lookup, modelo_lookup)

    duracion = time.perf_counter() - t_start

    log_etl(engine, "RAIAVL", total_rows, duracion,
            mensaje=f"modo={mode}, marcas={len(marca_lookup)}, modelos={len(modelo_lookup)}")

    print(f"\n=== Resumen ===")
    print(f"  Filas fact_ventas: {total_rows:,}")
    print(f"  Marcas: {len(marca_lookup)}")
    print(f"  Modelos: {len(modelo_lookup)}")
    print(f"  Duracion: {duracion:.1f}s")


if __name__ == "__main__":
    main()
