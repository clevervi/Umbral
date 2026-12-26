# UMBRAL-0017 — No integrar CUDA-Q con el target `qpp-cpu`

- Estado: Aceptada
- Fecha: 2026-12-26
- Issue: [#36](https://github.com/clevervi/Umbral/issues/36) (clave de plan `N37`)

## Contexto

[UMBRAL-0004](UMBRAL-0004-motores-como-adaptadores-opcionales.md) solo admite CUDA-Q si [#36](https://github.com/clevervi/Umbral/issues/36) demuestra que aporta valor en CPU. Los runners estándar de GitHub Actions no tienen GPU, y la GPU de pago queda fuera ([UMBRAL-0005](UMBRAL-0005-github-actions-y-permisos.md)). En CPU, CUDA-Q ofrece el target `qpp-cpu` (vector de estado con OpenMP).

Lo ya verificado en [#12](https://github.com/clevervi/Umbral/issues/12) ([`TECHNOLOGY_MATRIX.md` §5.1](../research/TECHNOLOGY_MATRIX.md#51-matriz-de-instalación-de-motores-12)):

- `cudaq` `0.17.0` se instala y ejecuta GHZ en `qpp-cpu` con Python 3.12–3.14.
- El entorno ocupa entre 2,3 y 2,5 GiB.
- Arrastra 12 dependencias binarias propietarias de NVIDIA (cuQuantum, cuTENSOR y CUDA Toolkit), incluso para usarlo solo en CPU. Las licencias de cuTENSOR y del CUDA Toolkit limitan su uso a sistemas con GPU NVIDIA; su alcance jurídico quedó como «no determinado».

Faltaba el rendimiento. La campaña de [`docs/research/cudaq-cpu.md`](../research/cudaq-cpu.md) ([run #51977734344](https://github.com/clevervi/Umbral/actions/runs/51977734344)) lo midió con los circuitos y el protocolo de [#13](https://github.com/clevervi/Umbral/issues/13):

- **Techo de qubits en 90 segundos:** CUDA-Q llega a 19–24 qubits; Aer, a 26–29; qsim, a 29–30. El límite de CUDA-Q es siempre el tiempo.
- **A/B intercalado:** CUDA-Q pierde en las 12 comparaciones contra qsim y Aer (veredicto «regresión», p ≤ 0,004). Con 20 qubits tarda entre 104 y 152 veces lo que Aer y entre 417 y 849 veces lo que qsim.
- **Resultados:** coinciden con la referencia (error de amplitud de 1e-16). El problema es solo el rendimiento.

## Alternativas consideradas

1. **Adaptador y extra `cudaq`.** Añadiría un motor más lento que los dos de vector de estado que ya hay, más unos 2,4 GiB de entorno y 12 dependencias propietarias, sin ningún caso en el que gane.
2. **Adaptador sin extra**, instalado aparte por quien lo quiera. Mantener la traducción de la IR sin un uso que lo justifique es el coste que UMBRAL-0004 pide evitar.
3. **No integrar, y conservar la herramienta de evaluación para repetirla (elegida).**

## Decisión

- CUDA-Q **no** se integra en UMBRAL para CPU: no hay adaptador, ni extra, ni entrada en `uv.lock`.
- Se conservan [`scripts/cudaq_eval.py`](../../scripts/cudaq_eval.py) y [`cudaq-eval.yml`](../../.github/workflows/cudaq-eval.yml) para repetir la evaluación sin cambiar UMBRAL.

## Justificación

El criterio de #36 es si CUDA-Q aporta valor en runners sin GPU. Los datos dicen que no: en el mismo job es más lento que qsim y Aer en todos los circuitos y tamaños medidos, y resuelve menos qubits en el mismo tiempo.

**Alcance.** La decisión vale para CUDA-Q `0.17.0` con el target `qpp-cpu`, en runners estándar de 4 vCPU y con los circuitos de #13 (GHZ, QFT y capas aleatorias de hasta 24 qubits). No dice nada de sus targets de GPU, que esta campaña no mide, ni de otras versiones.

## Consecuencias

- UMBRAL-0004 y UMBRAL-0010 siguen como están: CUDA-Q sin extra.
- **Hay que reevaluar si:**
  - GitHub ofrece runners con GPU gratuitos para repositorios públicos;
  - una versión nueva de CUDA-Q cambia el rendimiento de `qpp-cpu` (basta con relanzar `cudaq-eval.yml` con otra `CUDAQ_VERSION`);
  - aparece un experimento que necesite una función que solo tiene CUDA-Q.
- Dependabot no vigila `cudaq`, porque no es una dependencia: la reevaluación es manual.
