# UMBRAL-0001 — Registrar decisiones como UMBRAL-NNNN

- Estado: Aceptada
- Fecha: 2026-12-10

## Contexto
El proyecto exige trazabilidad de cada decisión técnica y una única fuente de verdad.

## Alternativas consideradas
1. Decisiones dentro de Issues o Discussions: se pierden al cerrar y no se versionan con el código.
2. Un único documento de decisiones: crece sin límite y mezcla decisiones vigentes y obsoletas.
3. Un archivo por decisión, versionado en `docs/decisions/`.

## Decisión
Opción 3, con identificadores `UMBRAL-NNNN` (nombre del proyecto en lugar del genérico "ADR", por preferencia del propietario). Formato: contexto, alternativas, decisión, justificación, consecuencias.

## Justificación
Se revisan en PR como el código, son inmutables una vez aceptadas y se enlazan desde Issues.

## Consecuencias
Toda decisión relevante requiere un PR con su registro. Los Issues de tipo `architecture` producen uno.
