# Schema mercado_automotriz

Schema dimensional estrella sobre PostgreSQL 15. Cuatro dimensiones, una tabla fact y cuatro materialized views, todo bajo el esquema `mercado`.

## ERD

```mermaid
erDiagram
    dim_tiempo ||--o{ fact_ventas : "fecha"
    dim_marca ||--o{ fact_ventas : "marca_id"
    dim_modelo ||--o{ fact_ventas : "modelo_id"
    dim_pais_origen ||--o{ fact_ventas : "pais_origen_id"
    dim_marca ||--o{ dim_modelo : "marca_id"

    dim_tiempo {
        date fecha PK
        smallint anio
        smallint mes
        smallint trimestre
        varchar nombre_mes
        varchar anio_mes
    }

    dim_marca {
        serial marca_id PK
        varchar nombre UK
        varchar grupo
        varchar origen_empresa
        boolean activa
    }

    dim_modelo {
        serial modelo_id PK
        int marca_id FK
        varchar nombre
        varchar tipo
        varchar segmento
    }

    dim_pais_origen {
        int pais_origen_id PK
        varchar nombre
    }

    fact_ventas {
        bigserial id PK
        date fecha FK
        int marca_id FK
        int modelo_id FK
        int pais_origen_id FK
        varchar origen
        int unidades
        varchar estatus_cifra
    }
```

`fact_ventas` referencia a las cuatro dimensiones. `dim_modelo` referencia a `dim_marca`, lo que permite navegar marca → modelo → ventas sin pasar por la fact.

## Tablas

### dim_tiempo

Calendario mensual desde 2005 hasta 2027. Pre-poblada por el DDL con `generate_series`. La PK es la `fecha` del primer día de cada mes.

| Columna | Tipo | Descripcion |
|---|---|---|
| `fecha` | DATE PK | Primer día del mes (ej. 2026-01-01) |
| `anio` | SMALLINT | Año extraído de `fecha` |
| `mes` | SMALLINT | Mes (1-12) |
| `trimestre` | SMALLINT | Trimestre (1-4) |
| `nombre_mes` | VARCHAR(20) | Nombre del mes en español (`TMMonth`) |
| `anio_mes` | VARCHAR(7) | Formato `YYYY-MM` para joins string |

Cardinalidad: 276 filas (enero 2005 a diciembre 2027).
Constraint: `UNIQUE (anio, mes)`.

### dim_marca

Marcas automotrices presentes en el dataset INEGI. Se carga inicialmente desde el ETL extrayendo `MARCA` distintas; después el script `enriquecer_marcas.py` actualiza `grupo` y `origen_empresa` desde un dict manual (ver ADR-003).

| Columna | Tipo | Descripcion |
|---|---|---|
| `marca_id` | SERIAL PK | Identificador interno autogenerado |
| `nombre` | VARCHAR(100) NOT NULL UNIQUE | Nombre de la marca tal como aparece en RAIAVL |
| `grupo` | VARCHAR(100) | Grupo corporativo (ej. Grupo VW, Stellantis, Hyundai-Kia) |
| `origen_empresa` | VARCHAR(50) | Origen del fabricante: China, Japonesa, Alemana, etc. |
| `activa` | BOOLEAN | Default TRUE; se baja a FALSE para marcas extintas |

Cardinalidad: 48 marcas. Distribución por `origen_empresa`: 12 China, 11 Japonesa, 8 Alemana, 4 Británica, 4 Americana, 2 Coreana, 2 Francesa, 2 Italiana, 2 Otra, 1 Sueca.

### dim_modelo

Modelos vendidos en México, identificados por la dupla `(marca_id, nombre)`. `tipo` y `segmento` se cargan desde el CSV durante el ETL (vienen ya clasificados por INEGI).

| Columna | Tipo | Descripcion |
|---|---|---|
| `modelo_id` | SERIAL PK | Identificador interno autogenerado |
| `marca_id` | INT NOT NULL FK | Referencia a `dim_marca` |
| `nombre` | VARCHAR(150) NOT NULL | Nombre del modelo (ej. Versa, CX-5, Tucson) |
| `tipo` | VARCHAR(50) | Automóviles, Camiones ligeros, No Especificado |
| `segmento` | VARCHAR(80) | Compactos, SUV's, Subcompactos, Pick Ups, etc. |

Cardinalidad: 1,299 modelos.
Constraint: `UNIQUE (marca_id, nombre)`.

### dim_pais_origen

Catálogo de países de fabricación. La PK es el `ID_PAIS_ORIGEN` directo del catálogo INEGI (`tc_pais_origen.csv`), no un SERIAL.

| Columna | Tipo | Descripcion |
|---|---|---|
| `pais_origen_id` | INT PK | Código del catálogo INEGI |
| `nombre` | VARCHAR(100) NOT NULL | Nombre del país |

Cardinalidad: 252 países (rangos 1-241 + 500 + 990-999 según el catálogo INEGI).

### fact_ventas

Tabla central. Una fila representa unidades vendidas para una combinación única de mes + modelo + país de origen + origen (NACIONAL/IMPORTADO).

| Columna | Tipo | Descripcion |
|---|---|---|
| `id` | BIGSERIAL PK | Identificador interno |
| `fecha` | DATE NOT NULL FK | Referencia a `dim_tiempo` |
| `marca_id` | INT NOT NULL FK | Referencia a `dim_marca` (denormalizado para queries rápidas) |
| `modelo_id` | INT NOT NULL FK | Referencia a `dim_modelo` |
| `pais_origen_id` | INT NOT NULL FK | Referencia a `dim_pais_origen` |
| `origen` | VARCHAR(20) NOT NULL | NACIONAL o IMPORTADO |
| `unidades` | INT NOT NULL DEFAULT 0 | Unidades vendidas (`UNI_VEH` del CSV) |
| `estatus_cifra` | VARCHAR(30) | Cifras Definitivas, Revisadas o Preliminares |

Cardinalidad: 91,148 filas. Cubre enero 2005 a febrero 2026.
Constraint: `UNIQUE (fecha, modelo_id, pais_origen_id, origen)` — colapsa duplicados durante el ETL vía `ON CONFLICT`.
Indices: `idx_fact_ventas_fecha`, `idx_fact_ventas_marca`.

`marca_id` está denormalizado en la fact (también se podría obtener vía `dim_modelo.marca_id`) para acelerar agregaciones por marca sin join extra.

## Materialized views

Las cuatro views agregan combinaciones de uso frecuente. Cada query del backend o del pre-bake las consulta en lugar de re-agregar la fact en runtime.

### mv_market_share

Market share mensual por marca, con `pct_mercado` calculado como `unidades / SUM(unidades) OVER (PARTITION BY fecha)`. Incluye las columnas enriquecidas (`grupo`, `origen_empresa`) para evitar joins en consultas posteriores.

- Granularidad: una fila por `(fecha, marca)`.
- Index único: `(fecha, marca)`.
- Endpoints que la consumen: `/overview`, `/market_share`, `/brands`, `/china`, `/competition` (sub-query de entrantes), `/timeline`.

### mv_ranking_anual

Ranking anual acumulado de marcas con `RANK() OVER (PARTITION BY anio ORDER BY SUM(unidades) DESC)`. Permite reconstruir trayectorias de marca a lo largo del tiempo.

- Granularidad: una fila por `(anio, marca)`.
- Index único: `(anio, marca)`.
- Endpoints que la consumen: `/ranking`, `/brands`, `/timeline`.

### mv_mix_segmento

Distribución mensual de unidades por `(tipo, segmento)`, con `pct_mix` sobre el total del mes. Es la fuente principal del corte "muerte del sedán".

- Granularidad: una fila por `(fecha, tipo, segmento)`.
- Index único: `(fecha, tipo, segmento)`.
- Endpoints que la consumen: `/segments`.

### mv_origen_fabricacion

Distribución mensual Nacional vs Importado, desglosada por país de fabricación.

- Granularidad: una fila por `(fecha, origen, pais_origen)`.
- Index único: `(fecha, origen, pais_origen)`.
- Endpoints que la consumen: `/origin`.

## Refresh

Las cuatro materialized views se crean `WITH NO DATA` y se pueblan vía `REFRESH MATERIALIZED VIEW`. El script `data-pipeline/etl/scripts/refresh_views.py` ejecuta el refresh en orden para las cuatro views, y debe correrse después de cada ETL incremental antes del pre-bake. El refresh completo toma segundos sobre el dataset actual.
