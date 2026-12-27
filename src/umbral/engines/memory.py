"""Memoria por estado base medida en la campaña del techo de qubits (#13, #204).

Los motores que devuelven la distribución completa gastan memoria proporcional a 2ⁿ, pero con un
factor que no sale de contar bytes del vector de estado: el modo exacto (``shots=None``) construye
un diccionario Python con una entrada por resultado, y cada biblioteca hace sus propias copias.
Las estimaciones analíticas anteriores se quedaban cortas hasta 8 veces en modo exacto.

:data:`BYTES_PER_STATE` guarda, para cada motor, método y modo, el máximo medido de
``(pico de RSS - RSS base del job) / 2ⁿ`` en
``docs/research/engine-limits-campaign/jobs/`` (run 51825216979), redondeado hacia arriba:

- **Pico menos base.** La base es el menor pico de cada job: el intérprete, UMBRAL y la
  biblioteca del motor ya importada. ``MemAvailable`` no cuenta lo que el proceso ya ocupa, así
  que el intérprete no forma parte de lo que el circuito pide.
- **Más el import del motor** (:data:`IMPORT_BYTES`). Los adaptadores importan su biblioteca al
  ejecutar, no al estimar: en un proceso que todavía no la ha cargado, esa memoria también sale
  de ``MemAvailable``. Se mide como la mayor base de los jobs del motor menos la del motor de
  referencia (63 MiB), que no importa nada al ejecutar. Si la biblioteca ya estaba importada,
  la estimación queda por encima de lo necesario en esa cantidad.
- **Desde 22 qubits** (20 en Stim exacto, su tope de código). Por debajo, las asignaciones fijas
  pesan más que el estado y el cociente no representa el crecimiento.
- **Sin margen extra.** El margen lo da :data:`~umbral.engines.base.MEMORY_SAFETY_FRACTION`.

``tests/unit/test_engine_memory.py`` comprueba que la estimación cubre cada medición de la
campaña. Con otra máquina, otras versiones de las bibliotecas u otro circuito los valores pueden
cambiar: hay que repetir la campaña (``scripts/engine_limits.py``) y actualizar esta tabla.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from umbral.core.contracts import EngineOptions

__all__ = ["BYTES_PER_STATE", "IMPORT_BYTES", "MEASURED_RUN_ID", "measured_dense_bytes"]

MEASURED_RUN_ID: Final = 51825216979
"""Run de GitHub Actions de la campaña de la que salen los valores."""

BYTES_PER_STATE: Final[Mapping[tuple[str, str, bool], int]] = MappingProxyType(
    {
        # (motor, método, exacto): bytes por estado base; entre paréntesis, el circuito y el
        # número de qubits que fijan el máximo.
        ("aer", "statevector", True): 198,  # capas de profundidad n, 24
        ("aer", "statevector", False): 34,  # capas de profundidad n, 22
        ("aer", "mps", True): 250,  # capas de profundidad n, 22
        ("aer", "mps", False): 215,  # capas de profundidad n, 22
        ("aer", "stabilizer", True): 104,  # capas de profundidad n, 22
        ("aer", "stabilizer", False): 33,  # capas de profundidad 8, 25
        ("qsim", "statevector", True): 206,  # capas de profundidad n, 24
        ("qsim", "statevector", False): 41,  # capas de profundidad n, 22
        ("reference", "statevector", True): 213,  # QFT, 24
        ("reference", "statevector", False): 48,  # QFT, 24
        ("tn", "mps", True): 227,  # capas de profundidad n, 22
        ("tn", "mps", False): 74,  # capas de profundidad n, 22
        ("tn", "tn-contract", True): 301,  # QFT, 24
        ("tn", "tn-contract", False): 303,  # QFT, 24
        ("stim", "stabilizer", True): 35,  # capas de profundidad n, 20
    }
)


_MIB: Final = 2**20

IMPORT_BYTES: Final[Mapping[str, int]] = MappingProxyType(
    {
        # Mayor base de los jobs del motor menos la base del motor de referencia, en MiB
        # enteros redondeados hacia arriba.
        "aer": 83 * _MIB,  # qiskit + qiskit-aer: 82,9 MiB
        "qsim": 146 * _MIB,  # cirq + qsimcirq: 145,1 MiB
        "reference": 0,  # no importa nada al ejecutar: usa NumPy, que UMBRAL ya ha cargado
        "stim": 0,  # su base queda dentro de la variación entre jobs (menos de 1 MiB)
        "tn": 136 * _MIB,  # quimb + cotengra: 135,0 MiB
    }
)
"""Memoria que ocupa importar la biblioteca de cada motor, medida en la misma campaña."""


def measured_dense_bytes(engine: str, num_qubits: int, opts: EngineOptions) -> int:
    """Memoria prevista de ``engine`` con las 2ⁿ probabilidades o amplitudes, según la campaña.

    Incluye el import de la biblioteca del motor (:data:`IMPORT_BYTES`).

    La precisión no cambia el factor: Aer midió lo mismo con ``complex64`` y ``complex128``, y en
    los demás motores se usa el valor de la precisión medida, que es la mayor.
    """
    key = (engine, opts.method, opts.shots is None)
    try:
        per_state = BYTES_PER_STATE[key]
    except KeyError:
        raise ValueError(f"sin medición de memoria para {key!r}") from None
    return per_state * (2**num_qubits) + IMPORT_BYTES[engine]
