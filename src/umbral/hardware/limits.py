"""Barrera económica y límites de ejecución física (UMBRAL-0012).

Valores únicos para todo el proyecto: el workflow ``qpu.yml``, la CLI y los adaptadores los leen
de aquí. Cambiarlos exige un PR revisado; ningún input de un workflow puede ampliarlos.
"""

from __future__ import annotations

from typing import Final

from umbral.core.hardware import AccountCheck, ExecutionLimits, PlanNotAllowedError, QuotaError

__all__ = [
    "ALLOWED_PLANS",
    "ALLOWED_PRICING_TYPES",
    "ALLOWED_SHOTS",
    "DEFAULT_SHOTS",
    "EXTENDED_SHOTS",
    "MAX_CIRCUITS",
    "MAX_EXECUTIONS_PER_JOB",
    "MAX_EXECUTION_TIME_S",
    "MAX_QUBITS",
    "MIN_REMAINING_SECONDS",
    "PREDICT_MAX_QUBITS",
    "QUBIT_STAGES",
    "REQUIRED_REGION",
    "SHOT_CHOICES",
    "check_quota",
    "check_shots",
    "execution_limits",
]

ALLOWED_PLANS: Final[frozenset[str]] = frozenset({"open"})
"""Planes admitidos, tal como los nombra ``QiskitRuntimeService.instances()`` (en minúsculas).
Pay-As-You-Go, Flex, Premium, trial o un plan desconocido abortan el envío."""

ALLOWED_PRICING_TYPES: Final[frozenset[str]] = frozenset({"free"})
"""Tipos de precio admitidos (``pricing_type`` de ``instances()``): solo gratuito."""

REQUIRED_REGION: Final = "us-east"
"""Las instancias Open Plan solo existen en ``us-east``."""

ALLOWED_SHOTS: Final[tuple[int, ...]] = (256, 512, 1024, 2048, 4096)
"""Shots por circuito que admite cualquier experimento (#97)."""

EXTENDED_SHOTS: Final[tuple[int, ...]] = (8192, 16384)
"""Shots que solo admite un experimento cuyos circuitos lo permiten todos
(``BatchCircuit.max_shots`` en :mod:`umbral.hardware.experiments`)."""

SHOT_CHOICES: Final[tuple[int, ...]] = ALLOWED_SHOTS + EXTENDED_SHOTS
"""Valores de ``--shots`` en la CLI; cada experimento admite los que no superan su máximo."""

DEFAULT_SHOTS: Final = 1024

MAX_EXECUTION_TIME_S: Final = 30
"""Tope de tiempo de QPU por job completo, con todos sus circuitos (``max_execution_time`` del
Sampler); el proveedor cancela el job si lo supera."""

MAX_CIRCUITS: Final = 48
"""Circuitos (PUB) por job (#96), calibración de lectura incluida. Todos se envían en un solo
``Sampler.run`` para pagar una vez el coste fijo por job; el tope de tiempo y la cuota se aplican
al job completo. IBM no limita el número de PUB por job, sino las ejecuciones y los bits de
salida (https://quantum.cloud.ibm.com/docs/en/guides/job-limits); lo que manda aquí es
:data:`MAX_EXECUTIONS_PER_JOB`. Se subió de 24 a 48 para ``ghz_parity`` (#104): 28 circuitos y,
con M3 en 8 qubits, 16 de calibración."""

MAX_EXECUTIONS_PER_JOB: Final = 65_536
"""Ejecuciones (PUB · shots) por job (#97), p. ej. 16 circuitos de 4096 shots. Con la fórmula de
IBM son 2 s + 65 536 · 350 µs ≈ 24,9 s: deja unos 5 s de margen bajo el tope de 30 s por si los
circuitos duran más que los 100 µs que supone la fórmula. Si IBM cancela un job al llegar al
tope, se pierde el tiempo consumido hasta entonces."""

MAX_JOB_TAGS: Final = 8
"""Etiquetas por job que admite IBM Quantum. Con más, la API rechaza el job al crearlo (error
1204, sin crear el job ni gastar cuota; visto en el run 48614930718). La documentación de la API
no lo indica."""

MAX_QUBITS: Final = 5
"""Tope de qubits de un experimento que no declara otro: la primera etapa (#102)."""

QUBIT_STAGES: Final[tuple[int, ...]] = (MAX_QUBITS, 8)
"""Topes de qubits aprobados para enviar a la QPU, por etapas (#102). Cada experimento declara
el suyo (``HardwareExperiment.max_qubits``) y solo puede enviarse si está en esta lista. Una
etapa nueva entra en su propio PR, con la predicción con ruido (``umbral qpu predict``) del
experimento que la usa publicada en ``docs/research/noise-predictions/``; un test exige que cada
etapa por encima de la primera tenga la suya. La etapa de 8 qubits se aprobó con la predicción
de ``ghz8`` del run 48648764998 en ``ibm_marrakesh``; ``ghz_parity`` la usa desde la del run
48702537154."""

PREDICT_MAX_QUBITS: Final = 12
"""Qubits que puede tener un experimento para predecirlo con ruido (:mod:`umbral.hardware.noise`):
la matriz densidad de 12 qubits ocupa 4^12 · 16 B = 256 MiB. Un candidato puede superar las
etapas aprobadas, pero no este tope."""

MIN_REMAINING_SECONDS: Final = 60
"""Cuota mínima restante para enviar un job: nunca se gasta el último minuto de la ventana."""


def check_shots(shots: int, *, max_shots: int = ALLOWED_SHOTS[-1]) -> None:
    """Comprueba ``shots`` para un experimento que admite como mucho ``max_shots`` (4096 salvo
    que todos sus circuitos estén marcados para más).

    Raises:
        ValueError: ``shots`` o ``max_shots`` no están en :data:`SHOT_CHOICES`.
        PlanNotAllowedError: ``shots`` supera el máximo del experimento (código de salida 4).
    """
    if shots not in SHOT_CHOICES:
        raise ValueError(f"shots={shots} no permitido; valores admitidos: {SHOT_CHOICES}")
    if max_shots not in SHOT_CHOICES or max_shots < ALLOWED_SHOTS[-1]:
        raise ValueError(f"max_shots={max_shots} no es un máximo válido")
    if shots > max_shots:
        raise PlanNotAllowedError(
            "umbral",
            f"{shots} shots superan el máximo de este experimento ({max_shots}); "
            f"{' y '.join(map(str, EXTENDED_SHOTS))} solo para circuitos marcados",
        )


def execution_limits(
    shots: int = DEFAULT_SHOTS,
    *,
    max_shots: int = ALLOWED_SHOTS[-1],
    max_qubits: int = MAX_QUBITS,
) -> ExecutionLimits:
    """Límites de un job con ``shots`` por circuito, para un experimento que admite como mucho
    ``max_shots`` shots y ``max_qubits`` qubits.

    Raises:
        ValueError: ``shots`` o ``max_shots`` no están en :data:`SHOT_CHOICES`.
        PlanNotAllowedError: ``shots`` supera el máximo del experimento, o ``max_qubits`` no es
            una etapa aprobada (:data:`QUBIT_STAGES`); código de salida 4.
    """
    check_shots(shots, max_shots=max_shots)
    if max_qubits not in QUBIT_STAGES:
        stages = ", ".join(map(str, QUBIT_STAGES))
        raise PlanNotAllowedError(
            "umbral",
            f"un tope de {max_qubits} qubits no es una etapa aprobada ({stages}); hasta "
            "aprobarla, el experimento solo admite 'predict'",
        )
    return ExecutionLimits(
        shots=shots,
        max_execution_time_s=MAX_EXECUTION_TIME_S,
        max_qubits=max_qubits,
        max_circuits=MAX_CIRCUITS,
        max_executions=MAX_EXECUTIONS_PER_JOB,
    )


def check_quota(account: AccountCheck, limits: ExecutionLimits) -> None:
    """Aborta si la cuota restante no cubre el peor caso del job más el margen mínimo.

    Raises:
        QuotaError: queda menos de ``max(MIN_REMAINING_SECONDS, limits.max_execution_time_s)``.
    """
    needed = max(MIN_REMAINING_SECONDS, limits.max_execution_time_s)
    if account.usage_remaining_seconds < needed:
        raise QuotaError(
            account.provider,
            f"cuota restante {account.usage_remaining_seconds:.0f} s < {needed} s necesarios",
        )
