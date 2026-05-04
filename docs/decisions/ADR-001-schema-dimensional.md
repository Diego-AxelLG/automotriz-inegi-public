# ADR-001: schema dimensional estrella sobre tabla wide

**Status:** aceptada
**Fecha:** 2026-05-04

## Contexto

El dataset RAIAVL tiene 91,148 filas (post-ETL) con dimensiones repetidas en cada fila: marca, modelo, segmento, origen, mes. Una tabla wide denormalizada repetiría las mismas dimensiones en cada fila, dificultaría el enriquecimiento posterior (asignar grupo corporativo y origen del fabricante a cada marca) y complicaría agregaciones por dimensión.

## Decision

Schema dimensional estrella con cuatro dimensiones (`dim_tiempo`, `dim_marca`, `dim_modelo`, `dim_pais_origen`) y una fact (`fact_ventas`). El ETL hace lookup por nombre y asigna las FK; el enriquecimiento posterior se aplica solo sobre `dim_marca` sin tocar la fact.

## Consecuencias positivas

- Queries más limpias: filtros y agregaciones por marca, segmento o país son joins simples contra dimensiones.
- Enriquecimiento aislado: actualizar `grupo` y `origen_empresa` en `dim_marca` propaga automáticamente a todas las queries vía join.
- Joins explícitos: el shape del análisis queda visible en el SQL.

## Consecuencias negativas

- Más complejidad de schema: 5 tablas en lugar de 1.
- ETL escribe en 5 tablas en orden (dimensiones primero, fact después) en vez de un solo INSERT.
- Sincronía de FK obligatoria: si llega una marca nueva en el CSV, el ETL debe insertarla en `dim_marca` antes de poder referenciarla desde `fact_ventas`.

## Alternativas consideradas

- **DuckDB sobre los CSVs raw:** descartada porque el enriquecimiento manual de marcas (asignar grupo y origen) requeriría mantener una capa adicional encima de los CSVs sin beneficios concretos sobre tener Postgres como almacén con dimensiones explícitas.
- **Tabla wide en Postgres:** descartada por duplicación de información dimensional en cada fila y por dificultar las queries de agregación cuando se navega por jerarquías (marca → grupo, modelo → segmento).
