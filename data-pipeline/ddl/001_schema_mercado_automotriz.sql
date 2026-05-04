-- ============================================================
-- Mercado Automotriz México — Portfolio Dashboard
-- Star Schema DDL · PostgreSQL 15+
-- Fase 1: INEGI RAIAVL (ventas nacionales 2005-2026)
-- ============================================================

CREATE SCHEMA IF NOT EXISTS mercado;

-- ============================================================
-- DIMENSIONES
-- ============================================================

CREATE TABLE mercado.dim_marca (
    marca_id        SERIAL PRIMARY KEY,
    nombre          VARCHAR(100) NOT NULL UNIQUE,
    grupo           VARCHAR(100),          -- Grupo VW, Stellantis, BMW Group, etc.
    origen_empresa  VARCHAR(50),           -- Japonesa, Coreana, China, Americana, Alemana, etc.
    activa          BOOLEAN DEFAULT TRUE
);

COMMENT ON TABLE mercado.dim_marca IS 'Marcas automotrices del mercado mexicano. Fuente: INEGI RAIAVL campo MARCA.';

CREATE TABLE mercado.dim_modelo (
    modelo_id       SERIAL PRIMARY KEY,
    marca_id        INT NOT NULL REFERENCES mercado.dim_marca(marca_id),
    nombre          VARCHAR(150) NOT NULL,
    tipo            VARCHAR(50),           -- Automóviles, Camiones ligeros (RAIAVL: TIPO)
    segmento        VARCHAR(80),           -- SUV's, Sedanes, Pick Up's, etc. (RAIAVL: SEGMENTO)
    UNIQUE (marca_id, nombre)
);

COMMENT ON TABLE mercado.dim_modelo IS 'Modelos de vehículos. tipo y segmento del CSV RAIAVL.';

CREATE TABLE mercado.dim_pais_origen (
    pais_origen_id  INT PRIMARY KEY,       -- RAIAVL: ID_PAIS_ORIGEN
    nombre          VARCHAR(100) NOT NULL
);

COMMENT ON TABLE mercado.dim_pais_origen IS 'País de fabricación. Fuente: catálogo tc_pais_origen.csv INEGI.';

CREATE TABLE mercado.dim_tiempo (
    fecha           DATE PRIMARY KEY,      -- Primer día del mes (2005-01-01, etc.)
    anio            SMALLINT NOT NULL,
    mes             SMALLINT NOT NULL,
    trimestre       SMALLINT NOT NULL,
    nombre_mes      VARCHAR(20) NOT NULL,
    anio_mes        VARCHAR(7) NOT NULL,   -- '2026-01'
    UNIQUE (anio, mes)
);

COMMENT ON TABLE mercado.dim_tiempo IS 'Dimensión calendario mensual 2005-2027.';

-- Poblar dim_tiempo
INSERT INTO mercado.dim_tiempo (fecha, anio, mes, trimestre, nombre_mes, anio_mes)
SELECT
    d::date,
    EXTRACT(YEAR FROM d)::smallint,
    EXTRACT(MONTH FROM d)::smallint,
    EXTRACT(QUARTER FROM d)::smallint,
    TO_CHAR(d, 'TMMonth'),
    TO_CHAR(d, 'YYYY-MM')
FROM generate_series('2005-01-01'::date, '2027-12-01'::date, '1 month') AS d
ON CONFLICT DO NOTHING;


-- ============================================================
-- FACT TABLE — Ventas RAIAVL
-- ============================================================

-- Mapeo de columnas CSV → schema:
--   ANIO + ID_MES       → fecha (FK dim_tiempo)
--   MARCA               → marca_id (FK dim_marca, lookup por nombre)
--   MODELO              → modelo_id (FK dim_modelo, lookup por marca+nombre)
--   TIPO                → dim_modelo.tipo (se carga al crear el modelo)
--   SEGMENTO            → dim_modelo.segmento (se carga al crear el modelo)
--   ORIGEN              → origen (NACIONAL / IMPORTADO)
--   ID_PAIS_ORIGEN      → pais_origen_id (FK dim_pais_origen)
--   UNI_VEH             → unidades
--   ESTATUS             → estatus_cifra
--   PROD_EST, COBERTURA → descartados (constantes)

CREATE TABLE mercado.fact_ventas (
    id              BIGSERIAL PRIMARY KEY,
    fecha           DATE NOT NULL REFERENCES mercado.dim_tiempo(fecha),
    marca_id        INT NOT NULL REFERENCES mercado.dim_marca(marca_id),
    modelo_id       INT NOT NULL REFERENCES mercado.dim_modelo(modelo_id),
    pais_origen_id  INT NOT NULL REFERENCES mercado.dim_pais_origen(pais_origen_id),
    origen          VARCHAR(20) NOT NULL,  -- NACIONAL / IMPORTADO
    unidades        INT NOT NULL DEFAULT 0,
    estatus_cifra   VARCHAR(30),           -- Cifras Definitivas / Revisadas / Preliminares
    UNIQUE (fecha, modelo_id, pais_origen_id, origen)
);

CREATE INDEX idx_fact_ventas_fecha ON mercado.fact_ventas(fecha);
CREATE INDEX idx_fact_ventas_marca ON mercado.fact_ventas(marca_id);

COMMENT ON TABLE mercado.fact_ventas IS
'Ventas mensuales de vehículos ligeros nuevos. Granularidad: modelo + país_origen + origen por mes. Fuente: INEGI RAIAVL (22 CSVs, 2005-2026).';


-- ============================================================
-- VISTAS MATERIALIZADAS
-- ============================================================

-- Market share mensual por marca
CREATE MATERIALIZED VIEW mercado.mv_market_share AS
SELECT
    v.fecha,
    t.anio,
    t.mes,
    t.anio_mes,
    m.nombre AS marca,
    m.grupo,
    m.origen_empresa,
    SUM(v.unidades) AS unidades,
    SUM(v.unidades)::numeric / NULLIF(SUM(SUM(v.unidades)) OVER (PARTITION BY v.fecha), 0) * 100
        AS pct_mercado
FROM mercado.fact_ventas v
JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
GROUP BY v.fecha, t.anio, t.mes, t.anio_mes, m.nombre, m.grupo, m.origen_empresa
ORDER BY v.fecha DESC, unidades DESC
WITH NO DATA;

CREATE UNIQUE INDEX ON mercado.mv_market_share(fecha, marca);

-- Ranking anual acumulado
CREATE MATERIALIZED VIEW mercado.mv_ranking_anual AS
SELECT
    t.anio,
    m.nombre AS marca,
    m.grupo,
    m.origen_empresa,
    SUM(v.unidades) AS unidades_ytd,
    RANK() OVER (PARTITION BY t.anio ORDER BY SUM(v.unidades) DESC) AS ranking
FROM mercado.fact_ventas v
JOIN mercado.dim_marca m ON v.marca_id = m.marca_id
JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
GROUP BY t.anio, m.nombre, m.grupo, m.origen_empresa
ORDER BY t.anio DESC, unidades_ytd DESC
WITH NO DATA;

CREATE UNIQUE INDEX ON mercado.mv_ranking_anual(anio, marca);

-- Mix de segmentos mensual
CREATE MATERIALIZED VIEW mercado.mv_mix_segmento AS
SELECT
    v.fecha,
    t.anio_mes,
    mo.tipo,
    mo.segmento,
    SUM(v.unidades) AS unidades,
    SUM(v.unidades)::numeric / NULLIF(SUM(SUM(v.unidades)) OVER (PARTITION BY v.fecha), 0) * 100
        AS pct_mix
FROM mercado.fact_ventas v
JOIN mercado.dim_modelo mo ON v.modelo_id = mo.modelo_id
JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
GROUP BY v.fecha, t.anio_mes, mo.tipo, mo.segmento
ORDER BY v.fecha DESC, unidades DESC
WITH NO DATA;

CREATE UNIQUE INDEX ON mercado.mv_mix_segmento(fecha, tipo, segmento);

-- Origen de fabricación mensual (Nacional vs Importado por país)
CREATE MATERIALIZED VIEW mercado.mv_origen_fabricacion AS
SELECT
    v.fecha,
    t.anio_mes,
    v.origen,
    p.nombre AS pais_origen,
    SUM(v.unidades) AS unidades,
    SUM(v.unidades)::numeric / NULLIF(SUM(SUM(v.unidades)) OVER (PARTITION BY v.fecha), 0) * 100
        AS pct_origen
FROM mercado.fact_ventas v
JOIN mercado.dim_pais_origen p ON v.pais_origen_id = p.pais_origen_id
JOIN mercado.dim_tiempo t ON v.fecha = t.fecha
GROUP BY v.fecha, t.anio_mes, v.origen, p.nombre
ORDER BY v.fecha DESC, unidades DESC
WITH NO DATA;

CREATE UNIQUE INDEX ON mercado.mv_origen_fabricacion(fecha, origen, pais_origen);


-- ============================================================
-- METADATA
-- ============================================================

CREATE TABLE mercado.etl_log (
    id              SERIAL PRIMARY KEY,
    fuente          VARCHAR(50) NOT NULL,
    registros       INT,
    duracion_seg    NUMERIC(8, 2),
    status          VARCHAR(20) DEFAULT 'success',
    mensaje         TEXT,
    ejecutado_at    TIMESTAMPTZ DEFAULT NOW()
);


-- ============================================================
-- ROADMAP — Fase 2+ (nuevas fuentes, nuevas tablas)
-- ============================================================
-- Al integrar cada fuente, agregar DDL incremental:
--
-- 002_dim_entidad_poblacion.sql
--   mercado.dim_entidad (estados + población INEGI SCITEL)
--
-- 003_comercio_exterior.sql
--   mercado.fact_comercio_ext (DataMéxico API — import/export HS 87 por estado)
--
-- 004_ied_automotriz.sql
--   mercado.fact_ied (DataMéxico API — inversión extranjera directa)
--
-- 005_parque_vehicular.sql
--   mercado.fact_parque_vehicular (INEGI VMRC — vehículos en circulación)
--
-- 006_electricos.sql
--   mercado.fact_electricos (RAIAVL sección EV — ventas por entidad federativa)
