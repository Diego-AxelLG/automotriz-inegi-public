# ADR-003: enriquecimiento de dim_marca via dict manual en codigo

**Status:** aceptada
**Fecha:** 2026-05-04

## Contexto

INEGI RAIAVL no provee atributos como grupo corporativo (Grupo VW, Stellantis, Hyundai-Kia, etc.) ni origen del fabricante (China, Japonesa, Alemana, etc.). Estos atributos son necesarios para los análisis de competencia (consolidar marcas bajo el mismo grupo) y para el corte del bloque chino (filtrar todas las marcas de origen China en agregado).

## Decision

Dict Python manual en `data-pipeline/etl/scripts/enriquecer_marcas.py` con mapeo `marca → {grupo, origen_empresa}`. El script corre después del ETL y aplica `UPDATE` sobre `dim_marca`. Marcas ambiguas o de clasificación dudosa se documentan con comentarios inline en el dict.

## Consecuencias positivas

- Control total de la taxonomía: las clases de origen y los grupos corporativos los define este repo, no una fuente externa.
- Documentación inline: marcas ambiguas (ej. Auteco como distribuidor colombiano de marcas terceras, MOTORNATION sin información pública clara) se anotan donde se clasifican.
- Sin dependencia de scraping ni de APIs externas que puedan romper o cambiar.
- Audit trail: el dict vive en git, así que cualquier reclasificación queda en el historial del repo.

## Consecuencias negativas

- Mantenimiento manual: cuando INEGI publica una marca nueva en el dataset, el dict debe actualizarse antes del próximo refresh, o la marca quedará con `grupo` y `origen_empresa` en NULL.
- Sin auto-discovery: el script no detecta marcas faltantes; hay que revisarlas periódicamente con una query del estilo `SELECT nombre FROM dim_marca WHERE origen_empresa IS NULL`.

## Alternativas consideradas

- **Scraping de Wikipedia o sitios corporativos:** descartada por fragilidad. Los layouts cambian y un catálogo de 48 marcas no justifica el costo de mantener parsers HTML.
- **API comercial de datos de marcas automotrices:** descartada por costo y por overkill para 48 entradas.
- **Dejar `dim_marca` sin enriquecer y resolver la clasificación en cada query:** descartada porque obligaría a duplicar la lógica en cada endpoint del backend y en cada query del pre-bake.
