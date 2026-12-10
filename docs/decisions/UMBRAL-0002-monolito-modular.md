# UMBRAL-0002 — Monolito modular con adaptadores

- Estado: Aceptada
- Fecha: 2026-12-10

## Contexto
Infraestructura efímera (runners), un único repositorio, equipo pequeño, requisito de facilidad de operación y prueba.

## Alternativas consideradas
1. Microservicios: requieren despliegue y servicios persistentes que no existen en runners efímeros y tendrían coste.
2. Varios paquetes en un monorepo (workspace): más fricción de versionado sin beneficio mientras haya un solo consumidor.
3. Un paquete Python con subpaquetes de responsabilidades claras y adaptadores para motores.

## Decisión
Opción 3: paquete `umbral` con `core`, `engines`, `research`, `benchmarking`, `optimization`, `automation`, `reporting` y reglas de importación verificadas por test ([ARCHITECTURE §2](../architecture/ARCHITECTURE.md#2-componentes)).

## Justificación
Una instalación, un lockfile, una CLI; los límites se imponen con contratos y tests de arquitectura en vez de con red.

## Consecuencias
Si en el futuro un componente necesita ciclo de release propio, se reevaluará con un nuevo registro.
