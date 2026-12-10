# UMBRAL-0012 — Hardware cuántico físico como objetivo principal

- Estado: Aceptada
- Fecha: 2026-12-10
- Issue: [#82](https://github.com/clevervi/Umbral/issues/82) · Epic [#81](https://github.com/clevervi/Umbral/issues/81)
- Enmienda parcial de: [UMBRAL-0005](UMBRAL-0005-github-actions-y-permisos.md) (credenciales) y [UMBRAL-0006](UMBRAL-0006-contrato-de-resultados.md) (resultados de hardware)

## Contexto
Hasta esta decisión UMBRAL era un laboratorio de simulación: los motores de M3 producían toda la evidencia y UMBRAL-0005 excluía cualquier credencial personal. El propietario reorientó el proyecto el 2026-12-10: la evidencia principal debe proceder de **procesadores cuánticos físicos** (QPU), manteniendo coste cero y los límites éticos de [UMBRAL-0008](UMBRAL-0008-alcance-cientifico-y-etica.md).

Hechos que condicionan el diseño (consultados el 2026-12-10, clase **publicado**):

- IBM Quantum Open Plan da acceso gratuito a QPU de IBM con un límite de hasta 10 minutos de QPU por ventana móvil de 28 días; sus instancias solo existen en la región `us-east` y no admiten sesiones ([planes](https://quantum.cloud.ibm.com/docs/en/ibm-quantum-platform/plans-overview), [modos de ejecución](https://quantum.cloud.ibm.com/docs/en/guides/execution-modes)).
- La misma cuenta de IBM Cloud puede tener instancias de pago (Pay-As-You-Go, Flex, Premium). El SDK `qiskit-ibm-runtime` (0.52.1) puede elegir instancia automáticamente (`instance="auto"`) y lee credenciales de `QISKIT_IBM_*` y de `~/.qiskit` si no se le pasan explícitas (comprobado en su código).
- Un trabajo en una QPU remota es asíncrono, espera en cola (a veces más que un job de GitHub Actions), consume cuota y no es reproducible por semilla. Su resultado solo es evidencia de hardware si el proveedor demuestra dónde se ejecutó.

## Alternativas consideradas
1. **Seguir solo con simulación.** Cumple coste cero pero no responde a la pregunta del proyecto: cómo se comportan los algoritmos en hardware real.
2. **Tratar la QPU como un motor más (`EngineAdapter`).** Mezcla dos naturalezas incompatibles: el contrato de motor es síncrono, determinista por semilla y sin coste; una QPU no lo es, y un simulador con la misma interfaz podría pasar por hardware.
3. **Contrato de proveedor de QPU independiente, registro propio y barrera económica explícita**, con IBM Quantum Open Plan como primer proveedor y los simuladores como herramientas auxiliares.

## Decisión
Opción 3.

1. **Objetivo.** La evidencia principal de UMBRAL procede de QPU físicas. Los simuladores (referencia NumPy, qsim, Aer, Stim, quimb/cotengra) se usan para validar circuitos, calcular la distribución ideal, depurar antes de gastar tiempo de QPU y estimar recursos. Nunca cuentan como ejecución física.
2. **Arquitectura.** `umbral.core.hardware` define el Protocol `QPUProvider` (identificar procesador, compilar para él, enviar el job remoto, consultar su estado, recuperar resultado y metadatos), independiente de cualquier proveedor. Los proveedores viven en `umbral.hardware.<proveedor>` con import perezoso de su SDK. `BackendDescriptor` no puede representar un simulador.
3. **Registro.** Cada ejecución en hardware se guarda como `hardware_run.v1` (JSON Schema 2020-12), no como `Result`: proveedor, backend físico, ID remoto, fechas, circuito original y transpilado, qubits, shots, configuración, cuentas, calibración, versiones de SDK y adaptador, estado final, referencia ideal y validación. `Result` rechaza `result_kind="hardware"`. Desde [#96](https://github.com/clevervi/Umbral/issues/96) el formato vigente es `hardware_run.v2`, con varios circuitos por job; los registros v1 siguen siendo válidos.
4. **Evidencia.** Nueva clase `hardware_measured` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)), asignada solo si se cumplen las 7 comprobaciones de procedencia de `umbral.core.hardware.EVIDENCE_CHECKS`: plan verificado, instancia del job = instancia verificada, job terminado, backend del job = backend pedido, backend no simulador ni local, marca de ejecución del proveedor y uso de QPU mayor que cero. Si falla una, el registro es `unverified`.
5. **Barrera económica** (sin fallback, aborta antes de enviar):
   - Credenciales solo desde el entorno (`IBM_QUANTUM_API_KEY`, `IBM_QUANTUM_INSTANCE`); el servicio se crea con canal, clave e instancia explícitos, nunca con `instance="auto"` ni cuentas guardadas.
   - El CRN de la instancia debe ser de `us-east`; la instancia activa debe ser la configurada; su plan debe ser `open` y su `pricing_type` `free`. Cualquier otro valor (Pay-As-You-Go, Flex, Premium, trial, desconocido) aborta.
   - Cuota restante comprobada antes de enviar y `max_execution_time` acotado por job; sin sesiones.
   - Sin credenciales, el estado es `not_configured` y nada se simula en su lugar.
6. **Credenciales** (enmienda de UMBRAL-0005). Se admite **una** credencial personal, la API key de IBM Quantum, solo como secreto de un GitHub Environment protegido (`ibm-quantum-open`, solo rama `main`, revisor obligatorio) y solo en el workflow manual `qpu.yml`. Nunca en código, archivos de configuración, logs, resultados ni artefactos; el CRN de la instancia se registra solo como huella SHA-256 truncada. El CI ordinario funciona sin ella.
7. **Ejecución.** Solo manual (`workflow_dispatch`), con lista cerrada de experimentos, límite de shots, confirmación literal y comprobación del plan antes de enviar. Prohibidas las ejecuciones programadas de QPU y el autotune físico. El ID del job se persiste antes de esperar para poder recuperarlo si el job de Actions expira.
8. **Progresión científica.** Aritmética modular → QFT/QPE pequeñas → logaritmo discreto sintético → ECDLP de curvas de juguete → ejecución física de circuitos pequeños → comparación con estimaciones publicadas para secp256k1 → recursos lógicos, físicos y de QEC. Siempre con datos sintéticos verificables por un algoritmo clásico independiente (UMBRAL-0008 sin cambios).

## Justificación
Es la única opción que permite afirmar algo sobre hardware real sin riesgo de gasto ni de confundir simulación con medida. Separar el contrato evita que un simulador se presente como QPU por error; exigir la procedencia del proveedor hace la etiqueta `hardware_measured` comprobable por un tercero.

## Consecuencias
- Nuevos paquetes `umbral.hardware` y `umbral.research`, extra `ibm` (`qiskit-ibm-runtime`) y esquema `hardware_run.v1` ([#83](https://github.com/clevervi/Umbral/issues/83)–[#87](https://github.com/clevervi/Umbral/issues/87)).
- El propietario debe crear el Environment y sus secretos y autorizar cada ejecución ([docs/operations/qpu-activation.md](../operations/qpu-activation.md), [#88](https://github.com/clevervi/Umbral/issues/88)). Ningún proceso automático lanza trabajos de QPU ni pide la clave.
- Con ~10 minutos al mes, cada envío cuenta: sin reintentos automáticos, experimentos pequeños y shots limitados (256/512/1024).
- La optimización de simuladores (M5–M7) pasa a ser trabajo auxiliar y baja de prioridad; el nuevo camino crítico es el de M10 ([RESEARCH_ROADMAP §2](../roadmap/RESEARCH_ROADMAP.md#2-dependencias-entre-epics)).
- Los resultados de hardware nunca se mezclan con los simulados en una tabla sin columnas etiquetadas.
- Si IBM cambia el Open Plan o la API, la barrera aborta (falla cerrada) hasta revisar esta decisión.
