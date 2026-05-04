"""Enriquecer dim_marca con grupo corporativo y origen_empresa."""

import time

from sqlalchemy import text

from etl.utils import DatabaseConnector, log_etl

# ── Grupo corporativo ───────────────────────────────────────────────
GRUPO = {
    # Grupo VW
    "Volkswagen": "Grupo VW",
    "Audi": "Grupo VW",
    "SEAT": "Grupo VW",
    "Porsche": "Grupo VW",
    "Bentley": "Grupo VW",
    # Stellantis
    "Chrysler": "Stellantis",
    "Fiat": "Stellantis",
    "Peugeot": "Stellantis",
    "Alfa Romeo": "Stellantis",
    # Toyota Group
    "Toyota": "Toyota Group",
    "Lexus": "Toyota Group",
    # Honda Group
    "Honda": "Honda Group",
    "Acura": "Honda Group",
    # Hyundai Group
    "Hyundai": "Hyundai Group",
    "KIA": "Hyundai Group",
    # BMW Group
    "BMW": "BMW Group",
    "Mini": "BMW Group",
    # General Motors (ya es nombre de grupo)
    "General Motors": "General Motors",
    # Renault-Nissan
    "Nissan": "Renault-Nissan",
    "Renault": "Renault-Nissan",
    "Infiniti": "Renault-Nissan",
    # Ford Motor
    "Ford Motor": "Ford Motor",
    "Lincoln": "Ford Motor",
    # Tata Motors
    "Jaguar": "Tata Motors",
    "Land Rover": "Tata Motors",
    # Geely
    "Volvo": "Geely",
    "Geely": "Geely",
    "Lynk&Co": "Geely",
    "Zeekr": "Geely",
    # SAIC
    "MG Motor": "SAIC",
    # Mercedes-Benz Group
    "Mercedes Benz": "Mercedes-Benz Group",
    "Smart": "Mercedes-Benz Group",
}

# ── Origen empresa ──────────────────────────────────────────────────
ORIGEN = {
    # Japonesa
    "Toyota": "Japonesa",
    "Honda": "Japonesa",
    "Nissan": "Japonesa",
    "Mazda": "Japonesa",
    "Suzuki": "Japonesa",
    "Subaru": "Japonesa",
    "Mitsubishi": "Japonesa",
    "Acura": "Japonesa",
    "Lexus": "Japonesa",
    "Infiniti": "Japonesa",
    "Isuzu": "Japonesa",
    # Coreana
    "Hyundai": "Coreana",
    "KIA": "Coreana",
    # Alemana
    "Volkswagen": "Alemana",
    "Audi": "Alemana",
    "BMW": "Alemana",
    "Mercedes Benz": "Alemana",
    "Porsche": "Alemana",
    "Mini": "Alemana",
    "SEAT": "Alemana",
    "Smart": "Alemana",
    # Americana
    "Ford Motor": "Americana",
    "General Motors": "Americana",
    "Lincoln": "Americana",
    "Chrysler": "Americana",
    # China
    "MG Motor": "China",
    "Changan": "China",
    "Chirey": "China",
    "JAC": "China",
    "Omoda": "China",
    "JETOUR": "China",
    "Jetour Soueast": "China",
    "Foton": "China",
    "Geely": "China",
    "Great Wall Motor": "China",
    "Lynk&Co": "China",
    "Zeekr": "China",
    # Francesa
    "Peugeot": "Francesa",
    "Renault": "Francesa",
    # Italiana
    "Fiat": "Italiana",
    "Alfa Romeo": "Italiana",
    # Britanica
    "Jaguar": "Británica",
    "Land Rover": "Británica",
    "Bentley": "Británica",
    "MG ROVER": "Británica",
    # Sueca
    "Volvo": "Sueca",
}

# Marcas que caen al default "Otra" por decisión consciente:
# - Auteco: distribuidor colombiano de marcas terceras. No es
#   fabricante; no encaja en ninguna categoría de país de origen.
# - MOTORNATION: marca menor sin información pública clara sobre
#   fabricante u origen. Se mantiene en "Otra" hasta tener fuente
#   verificable.


def main():
    print("=== Enriquecer dim_marca ===\n")
    t_start = time.perf_counter()

    db = DatabaseConnector()
    engine = db.get_engine()

    # Leer marcas actuales
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT marca_id, nombre FROM mercado.dim_marca ORDER BY nombre")
        ).fetchall()

    print(f"Marcas en DB: {len(rows)}\n")

    updates = []
    sin_clasificar = []

    for marca_id, nombre in rows:
        grupo = GRUPO.get(nombre, nombre)  # default: grupo = nombre
        origen = ORIGEN.get(nombre, "Otra")
        updates.append({"marca_id": marca_id, "grupo": grupo, "origen": origen})
        if origen == "Otra":
            sin_clasificar.append(nombre)

    # Ejecutar UPDATEs
    with engine.connect() as conn:
        for u in updates:
            conn.execute(
                text("""
                    UPDATE mercado.dim_marca
                    SET grupo = :grupo, origen_empresa = :origen
                    WHERE marca_id = :marca_id
                """),
                u,
            )
        conn.commit()

    duracion = time.perf_counter() - t_start

    print(f"Actualizadas: {len(updates)} marcas")
    if sin_clasificar:
        print(f"Sin clasificar (origen='Otra'): {sin_clasificar}")
    else:
        print("Todas las marcas clasificadas.")

    log_etl(engine, "enriquecer_marcas", len(updates), duracion,
            mensaje=f"grupo y origen_empresa actualizados para {len(updates)} marcas")

    print(f"Duracion: {duracion:.1f}s")


if __name__ == "__main__":
    main()
