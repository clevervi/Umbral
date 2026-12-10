# UMBRAL-0004 — Motores como adaptadores y extras opcionales

- Estado: Aceptada
- Fecha: 2026-12-10

## Contexto
Los motores (Cirq/qsim, Qiskit Aer, Stim, quimb/cotengra, CUDA-Q) son pesados, tienen dependencias que pueden entrar en conflicto y su ventaja depende del tipo de circuito. El Core debe funcionar sin ellos.

## Alternativas consideradas
1. Dependencias obligatorias: instalación lenta, conflictos, acoplamiento.
2. Elegir un único motor: contradice el objetivo de comparar motores.
3. Adaptadores con import perezoso, cada motor como extra (`umbral[qsim]`, `umbral[aer]`, `umbral[stim]`, `umbral[tn]`), más un motor de referencia NumPy sin extras.

## Decisión
Opción 3. Cada adaptador declara capacidades, comprueba memoria antes de ejecutar, normaliza salidas y debe pasar la suite de conformidad ([#31](https://github.com/clevervi/Umbral/issues/31)). Los experimentos se expresan en una IR propia ([#29](https://github.com/clevervi/Umbral/issues/29)).

## Justificación
Aísla fallos y licencias, permite probar el Core en CI rápido y añadir o retirar motores sin tocar experimentos.

## Consecuencias
Hay que mantener la conversión IR → motor. CUDA-Q solo se integra si [#36](https://github.com/clevervi/Umbral/issues/36) demuestra valor en CPU.
