# ADR-002: pre-bake a JSONs estaticos en lugar de API en produccion

**Status:** aceptada
**Fecha:** 2026-05-04

## Contexto

El dashboard frontend tiene 7 secciones que consumen aproximadamente 29 cortes analíticos distintos (KPIs, rankings, evolución de segmentos, mix por origen, etc.). Servir esos cortes vía un API en producción requeriría hosting permanente del backend FastAPI más Postgres más procesamiento de queries por request, con costo operativo continuo y latencia adicional frente a archivos estáticos cacheados en CDN.

## Decision

Pre-bake. Un script Python (`scripts/prebake_automotriz.py`) corre las queries contra Postgres después de cada refresh de datos y escribe ~29 archivos JSON en `output/automotriz/`. El frontend Next.js los consume con `fetch` directo desde `public/data/`, sin backend intermedio.

## Consecuencias positivas

- Hosting cero: el frontend es un static export servible desde Cloudflare Pages u otro CDN, sin servidor de aplicación.
- Latencia trivial: cada JSON pesa menos de 100 KB y queda cacheado en el CDN.
- Sin operaciones de DB en runtime: no hay pool de conexiones que dimensionar ni queries lentas que monitorear en producción.
- Reproducibilidad: el JSON es el snapshot exacto del dataset en el momento del bake; queda en git como artefacto versionado.

## Consecuencias negativas

- Datos fijos al momento del bake. No hay filtros dinámicos del lado del servidor; el frontend filtra en cliente sobre los JSONs ya descargados.
- Refresh manual: actualizar los datos requiere correr ETL, refresh de views, pre-bake y commit en el repo del frontend.
- Cualquier corte analítico nuevo necesita una query nueva en el pre-bake y un re-deploy del frontend.

## Alternativas consideradas

- **Postgres con FastAPI en producción:** descartada por costo y complejidad operativa para un proyecto de portafolio con tráfico bajo y predecible.
- **Supabase o PlanetScale como backend gestionado:** descartada por overkill — el dataset es pequeño (~21 MB raw) y los cortes analíticos están acotados, no se justifica un servicio gestionado.
