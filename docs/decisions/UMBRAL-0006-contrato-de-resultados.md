# UMBRAL-0006 — Contrato de resultados con JSON Schema versionado

- Estado: Aceptada (enmendada parcialmente por [UMBRAL-0012](UMBRAL-0012-hardware-fisico-como-objetivo.md): los resultados de hardware físico usan `hardware_run.v1`, no `Result`)
- Fecha: 2026-12-10

## Contexto
Resultados de motores, benchmarks, optimizador e informes deben ser comparables, validables y legibles fuera de Python.

## Alternativas consideradas
1. Modelos pydantic como contrato: acoplan el formato a Python y a una dependencia.
2. CSV libre: sin tipos ni anidamiento (entorno, semillas).
3. JSON Schema 2020-12 versionado (`result.vN.schema.json`) + dataclasses tipadas en Python.

## Decisión
Opción 3. Campos obligatorios: `schema_version`, `run_id`, `experiment_id`, `result_kind` (simulated/theoretical/hardware), `evidence_class`, parámetros, árbol de semillas, entorno, motor y razón de selección, métricas por repetición, resumen, veredicto de corrección. CSV solo como exportación derivada.

## Justificación
Validación independiente del lenguaje, evolución explícita por versión, base para informes y dashboard.

## Consecuencias
Cambios incompatibles requieren `vN+1` y migrador. Todo resultado persistido se valida antes de escribirse.
