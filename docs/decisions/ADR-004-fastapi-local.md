# ADR-004: FastAPI como capa de iteracion local, no produccion

**Status:** aceptada
**Fecha:** 2026-05-04

## Contexto

Durante el desarrollo de las secciones del dashboard se necesita iterar queries SQL contra Postgres y validar el shape de la respuesta JSON antes de incluirlas en el pre-bake. Escribir queries crudas directamente en el script de pre-bake y re-ejecutarlo cada vez es lento (decenas de segundos por iteración, ya que el script escribe los ~29 JSONs en una sola pasada) y poco interactivo.

## Decision

Backend FastAPI con 26 endpoints en 9 routers (overview, market_share, ranking, segments, origin, brands, competition, china, timeline). Se corre localmente con uvicorn en puerto 8001. Durante desarrollo, el frontend Next.js puede apuntarse temporalmente al backend local vía variable de entorno para iteración rápida; las builds de producción siempre consumen los JSONs pre-bakeados.

## Consecuencias positivas

- Iteración rápida durante desarrollo: cambios en una query SQL se ven en el navegador en menos de un segundo gracias al hot reload de uvicorn.
- Swagger UI documenta automáticamente todos los endpoints, útil para validar el shape de la respuesta antes de migrarla al pre-bake.
- Las queries probadas en el backend se migran al pre-bake casi 1:1, con ajustes mínimos (parámetros estáticos en vez de query params).

## Consecuencias negativas

- Duplicación de queries: el backend y el script de pre-bake comparten cerca del 95% del SQL. Cualquier cambio en una query analítica debe replicarse en ambos lados.
- Mantener la sincronía es responsabilidad del desarrollador: no hay test que detecte divergencia entre el shape del endpoint y el shape del JSON pre-bakeado.

## Alternativas consideradas

- **Solo psql interactivo:** descartada por falta de validación pydantic y por no devolver JSON estructurado equivalente al que produce el pre-bake.
- **Jupyter notebooks:** descartada por la divergencia de formato entre la salida del notebook (DataFrame, dict de Python) y el JSON final que consume el frontend.
