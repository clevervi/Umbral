# UMBRAL-0010 — Versiones de Python soportadas y estrategia de extras

- Estado: Aceptada
- Fecha: 2026-12-10
- Issue: [#14](https://github.com/clevervi/Umbral/issues/14)

## Contexto
[UMBRAL-0003](UMBRAL-0003-toolchain-python.md) eligió uv y dejó pendiente la versión de Python; [UMBRAL-0004](UMBRAL-0004-motores-como-adaptadores-opcionales.md) define los motores como extras opcionales. La matriz de instalación de [#12](https://github.com/clevervi/Umbral/issues/12) ([run](https://github.com/clevervi/Umbral/actions/runs/48537576461)) instaló los 8 motores candidatos (cirq-core 1.7.0, qsimcirq 0.22.1, qiskit 2.6.3, qiskit-aer 0.18.4, stim 1.16.0, quimb 1.16.0, cotengra 0.8.4, cudaq 0.17.0) en `ubuntu-latest` con Python 3.12, 3.13 y 3.14: las 24 celdas terminaron en verde, incluido el GHZ de 3 qubits (ver [matriz tecnológica §5.1](../research/TECHNOLOGY_MATRIX.md#51-matriz-de-instalación-de-motores-12)).

## Alternativas consideradas
1. **Python 3.12 a 3.14, CI de PR en los extremos (3.12 y 3.14).**
2. Solo 3.12 y 3.13 (alcance inicial de #12): deja fuera 3.14 aunque todos los motores funcionan en él.
3. Mínimo 3.13: no aporta ninguna característica necesaria y excluye entornos con 3.12.

Para las dependencias de motores:
- a. Un único extra con todos los motores: arrastra dependencias pesadas a quien solo usa uno.
- b. **Un extra por familia de motores, resueltos juntos en un único `uv.lock`.**
- c. Entornos separados por motor con `uv` conflicts: innecesario mientras no haya conflictos.

## Decisión
- `requires-python = ">=3.12"`; se soportan 3.12, 3.13 y 3.14. `pyright` comprueba contra 3.12 (la mínima).
- CI de PR: job `package` en 3.12 y 3.14. La matriz completa de motores por versión queda en `install-matrix.yml` (manual).
- Extras (opción b), con cota inferior en la versión verificada por #12 y versiones exactas en `uv.lock`:

| Extra | Paquetes | Motores probados |
|---|---|---|
| `qsim` | cirq-core, qsimcirq | cirq, qsimcirq |
| `aer` | qiskit, qiskit-aer | qiskit, qiskit-aer |
| `stim` | stim | stim |
| `tn` | quimb, cotengra | quimb, cotengra |

- CUDA-Q no tiene extra: según UMBRAL-0004 solo se integra si [#36](https://github.com/clevervi/Umbral/issues/36) demuestra valor en CPU, y en Linux x86-64 arrastra 12 dependencias `cu*`/`nvidia-*` con licencia propietaria declarada (confirmado en los artefactos de [#12](https://github.com/clevervi/Umbral/issues/12); ver [TECHNOLOGY_MATRIX §5.1](../research/TECHNOLOGY_MATRIX.md#51-matriz-de-instalación-de-motores-12)).
- Combinaciones probadas en CI: el job `extras` de `install-matrix.yml` instala cada extra por separado desde `uv.lock` (`uv sync --locked --no-dev --extra X`) en un entorno limpio con 3.12 y 3.14 y ejecuta el GHZ de sus motores. No se prueban combinaciones de extras en CI; en local, `--all-extras` resuelve sin conflictos.

## Justificación
La evidencia de #12 no muestra ninguna incompatibilidad en el rango 3.12–3.14, así que restringirlo no aporta nada. Probar solo los extremos mantiene el CI de PR por debajo de 10 minutos; las versiones intermedias quedan cubiertas por la matriz manual. Un lock único es reproducible y basta mientras los extras no entren en conflicto.

## Consecuencias
- Si un motor deja de publicar wheels para alguna versión del rango, el job `extras` o la matriz lo detectan y se abre un registro que reemplace a este.
- Cuando salga Python 3.15, se evalúa con `install-matrix` antes de ampliar el rango.
- Si aparece un conflicto entre extras, se pasa a la opción c con `[tool.uv] conflicts`.
- [#19](https://github.com/clevervi/Umbral/issues/19) hereda esta matriz de Python.
