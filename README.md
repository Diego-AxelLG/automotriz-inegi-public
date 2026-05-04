# Mercado automotriz Mexico — pipeline de datos publicos

Pipeline ETL del registro INEGI RAIAVL (vehiculos ligeros) que alimenta un dashboard publico estatico, con 21 años de ventas mensuales (2005-2026).

Este repo contiene la capa de datos: ETL, schema dimensional, vistas materializadas, backend FastAPI local y el script de pre-bake. El frontend que consume estos datos es un proyecto separado (Next.js, export estatico).

## Hallazgos

Cinco lecturas del mercado mexicano automotriz que el pipeline ayuda a documentar.

### 1. La concentracion del mercado bajo a la mitad

En 2005 el HHI del mercado mexicano era 1531 (concentración moderada según el umbral DOJ); para 2025 cayó a 836 (baja). Las tres marcas más grandes pasaron de capturar ~60% del mercado a ~40%. El cálculo vive en el endpoint `/competition/concentration`, que deriva HHI año por año desde `fact_ventas` agregando los cuadrados de los market shares de cada marca.

### 2. Mas marcas compitiendo

Las marcas activas (con al menos una unidad vendida en el año) crecieron de 25 en 2005 a 44 en 2025. El mercado no solo se desconcentró: incorporó actores nuevos. La materialized view `mv_ranking_anual` permite reconstruir esto con un `COUNT(DISTINCT marca)` por año, y el endpoint `/competition/entrants` lista específicamente las marcas con primera venta posterior a 2015.

### 3. El bloque chino entro al mercado en una decada

Doce marcas chinas aparecen en el dataset (Changan, Chirey, Foton, Geely, Great Wall Motor, JAC, JETOUR, Jetour Soueast, Lynk&Co, MG Motor, Omoda, Zeekr). Varias entraron al top 10 en años recientes. El campo `dim_marca.origen_empresa = 'China'` permite agregarlas como bloque; los endpoints en `/china/*` (overview, vs-incumbents, segments, models) atacan este corte y se apoyan principalmente en `mv_market_share`.

### 4. La muerte del sedan

Los segmentos SUV crecieron a costa de subcompactos y compactos. La evolución de 21 años muestra el cruce: SUV pasa por encima de subcompactos en una transición visible mes a mes. El endpoint `/segments/evolution` consulta directamente `fact_ventas` cruzado con `dim_modelo.segmento`, y la materialized view `mv_mix_segmento` cachea el corte mensual.

### 5. Reordenamiento del top 10

KIA y Hyundai consolidaron presencia desde mediados de la década de 2010, empujando hacia abajo a fabricantes históricos como Ford, Chrysler y Volkswagen en el ranking anual. La materialized view `mv_ranking_anual` aplica `RANK()` por año sobre `SUM(unidades)` y deja el reordenamiento explícito.

## Stack

| Capa | Tecnologia | Rol |
|---|---|---|
| ETL | Python 3.14, pandas, SQLAlchemy, psycopg2 | Cargar CSVs INEGI a Postgres |
| Almacen | PostgreSQL 15 | Schema dimensional estrella |
| Enriquecimiento | Python script con dict manual | Grupo corporativo y origen por marca |
| Vistas | Materialized views Postgres | Agregaciones pre-calculadas |
| API local | FastAPI, uvicorn, pydantic-settings | Iteracion de queries (no produccion) |
| Pre-bake | Script Python que escribe JSONs | Materializa analitica para frontend |
| Frontend | Next.js 14 (proyecto separado) | Consume los JSONs estaticos |

## Arquitectura

```mermaid
flowchart LR
    A[CSVs INEGI<br/>22 archivos anuales] --> B[ETL Python<br/>etl_raiavl.py]
    B --> C[(Postgres<br/>4 dim + 1 fact)]
    C --> D[Enriquecimiento<br/>enriquecer_marcas.py]
    D --> E[4 materialized views<br/>refresh_views.py]
    E --> F[Pre-bake<br/>prebake_automotriz.py]
    F --> G[~29 JSONs estaticos]
    G --> H[Frontend Next.js<br/>export estatico]
```

El frontend consume los JSONs vía `fetch` directo desde `public/data/`. No hay backend en producción: el pre-bake convierte cada query analítica en un archivo JSON pequeño (<100 KB) que el navegador descarga sin intermediarios. El razonamiento detrás de esa decisión está en `docs/decisions/ADR-002-prebake-json.md`.

El almacén es Postgres con schema dimensional (estrella) en lugar de DuckDB sobre los CSVs raw, principalmente para soportar enriquecimiento manual de `dim_marca` con grupo corporativo y origen del fabricante. El detalle del trade-off está en `docs/decisions/ADR-001-schema-dimensional.md`.

## Datos

- **Fuente:** INEGI RAIAVL — Registro Administrativo de la Industria Automotriz de Vehículos Ligeros. Portal oficial: <https://www.inegi.org.mx/datosprimarios/iavl/>
- **Cobertura:** enero 2005 a febrero 2026, granularidad mensual.
- **Volumen:** 22 CSVs anuales, ~21 MB en total, 103,118 registros raw que terminan en 91,148 filas en `fact_ventas` tras descartar registros con `UNI_VEH` nulo o cero y colapsar duplicados.
- **Granularidad por fila:** marca + modelo + mes + país de origen + origen (NACIONAL/IMPORTADO).
- **Cardinalidad:** 48 marcas, 1,299 modelos, 252 países de origen en el catálogo.

Los CSVs raw no están en el repo (gitignored — son 21 MB descargables del portal INEGI). Para correr el ETL, descargar el dataset RAIAVL desde INEGI y colocarlo bajo `data-pipeline/data/inegi/`, manteniendo la estructura del portal:

```
data-pipeline/data/inegi/
├── catalogos/
│   ├── tc_mes.csv
│   └── tc_pais_origen.csv
├── conjunto_de_datos/
│   └── raiavl_venta_mensual_tr_cifra_{2005..2026}.csv
├── diccionario_de_datos/
└── metadatos/
```

## Schema

Schema dimensional estrella con cuatro tablas dimension (`dim_marca`, `dim_modelo`, `dim_pais_origen`, `dim_tiempo`), una fact (`fact_ventas`) y cuatro materialized views (`mv_market_share`, `mv_ranking_anual`, `mv_mix_segmento`, `mv_origen_fabricacion`). El ERD completo y la descripción de cada tabla está en [`docs/schema.md`](docs/schema.md).

## API local

El backend FastAPI vive en `backend/` y se usa **localmente** para iterar queries SQL contra Postgres durante el desarrollo de nuevas secciones del dashboard. **No se despliega en producción**: las builds del frontend siempre consumen los JSONs pre-bakeados (ver `docs/decisions/ADR-004-fastapi-local.md`).

Routers:

| Router | Que cubre |
|---|---|
| `/overview` | KPIs anuales y trend mensual general |
| `/market_share` | Market share mensual por marca y serie histórica |
| `/ranking` | Ranking anual y trayectoria histórica de marcas |
| `/segments` | Mix mensual, evolución 21 años, winners/losers, marcas por segmento |
| `/origin` | Nacional vs Importado, flujos por país, cruce marca × origen |
| `/brands` | Lista completa, perfil detallado, modelos con lifecycle |
| `/competition` | Concentración HHI, movers YoY, entrantes desde 2015, estacionalidad |
| `/china` | Bloque chino: overview, vs incumbentes, segmentos, modelos |
| `/timeline` | Snapshot anual completo con insight generado |

Documentación interactiva (Swagger) en `http://localhost:8001/docs` cuando el backend está corriendo.

## Setup

```bash
git clone git@github.com:Diego-AxelLG/automotriz-inegi-public.git
cd automotriz-inegi-public
python3 -m venv venv
source venv/bin/activate
pip install -r data-pipeline/requirements.txt
pip install -r backend/requirements.txt
cp .env.example .env
# editar .env con credenciales locales de Postgres
```

## Ejecutar el pipeline

```bash
# 1. Crear la base
createdb mercado_automotriz

# 2. Aplicar schema (4 dim + 1 fact + 4 mat views)
psql -d mercado_automotriz -f data-pipeline/ddl/001_schema_mercado_automotriz.sql

# 3. ETL completo (22 CSVs, ~11s)
PYTHONPATH=data-pipeline python3 data-pipeline/etl/scripts/etl_raiavl.py --full

# 4. Enriquecer dim_marca con grupo y origen_empresa
PYTHONPATH=data-pipeline python3 data-pipeline/etl/scripts/enriquecer_marcas.py

# 5. Refresh de las materialized views
PYTHONPATH=data-pipeline python3 data-pipeline/etl/scripts/refresh_views.py

# 6. Pre-bake de los JSONs (default: ./output/automotriz/)
python3 scripts/prebake_automotriz.py
```

## Iterar con FastAPI (opcional)

```bash
uvicorn backend.app.main:app --reload --port 8001
# abrir http://localhost:8001/docs
```

## Estructura

```
mercado_automotriz/
├── backend/
│   ├── app/
│   │   ├── api/endpoints/      # 9 routers FastAPI
│   │   ├── core/               # config, database, queries comunes
│   │   └── main.py
│   └── requirements.txt
├── data-pipeline/
│   ├── ddl/                    # Schema SQL (4 dim + 1 fact + 4 mat views)
│   ├── etl/
│   │   ├── scripts/            # ETL, enriquecimiento, refresh
│   │   └── utils.py
│   ├── data/inegi/             # CSVs raw (gitignored, descargar de INEGI)
│   └── requirements.txt
├── scripts/
│   └── prebake_automotriz.py   # Genera ~29 JSONs estaticos
├── docs/
│   ├── schema.md               # ERD y descripcion de tablas
│   └── decisions/              # 4 ADRs
├── .env.example
└── README.md
```

## Decisiones de arquitectura

- [ADR-001: schema dimensional estrella sobre tabla wide](docs/decisions/ADR-001-schema-dimensional.md)
- [ADR-002: pre-bake a JSONs estaticos en lugar de API en produccion](docs/decisions/ADR-002-prebake-json.md)
- [ADR-003: enriquecimiento de dim_marca via dict manual en codigo](docs/decisions/ADR-003-enriquecimiento-marcas.md)
- [ADR-004: FastAPI como capa de iteracion local, no produccion](docs/decisions/ADR-004-fastapi-local.md)

## Limitaciones

- Los CSVs INEGI 2026 cubren solo dos meses (enero-febrero). Los KPIs anuales se cortan al último año completo (2025) hasta que INEGI publique más meses; las series mensuales sí incluyen el año parcial.
- El enriquecimiento de `dim_marca` con grupo corporativo y origen es un dict manual en `enriquecer_marcas.py`. Marcas nuevas que entren al dataset (ej. Auteco, MOTORNATION) requieren actualizar el dict para clasificarlas.
- El pipeline no tiene tests automatizados ni CI. La validación post-ETL es manual: queries de chequeo contra `fact_ventas` y comparación de totales contra reportes mensuales de INEGI.
- El array `CHINESE_BRANDS` hardcoded en `backend/app/api/endpoints/china.py` lista 11 marcas y omite "Jetour Soueast", que sí existe en `dim_marca` con `origen_empresa = 'China'`. La fuente de verdad es `dim_marca`; los endpoints que usan el array hardcoded subreportan ligeramente el bloque chino. Pendiente de corrección.

## Licencia

Datos públicos de INEGI bajo los términos de uso del propio INEGI. Código de este repo bajo licencia MIT (ver `LICENSE`).
