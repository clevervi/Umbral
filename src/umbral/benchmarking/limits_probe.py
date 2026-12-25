"""Una prueba de límite (#13): lo que ejecuta el subproceso vigilado.

``exact`` y ``shots`` pasan por el adaptador de UMBRAL. ``native`` llama a la biblioteca y pide la
salida mínima: la amplitud de ``|0…0⟩`` o unas muestras. Para construir el circuito nativo se
reutilizan los traductores privados de los adaptadores: así ambos caminos ejecutan las mismas
puertas. Las bibliotecas se importan al usarlas, porque sus extras son opcionales.
"""

from __future__ import annotations

import cmath
import importlib
import json
import math
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final, cast

import numpy as np

from umbral.benchmarking._worker import current_peak_rss_bytes
from umbral.benchmarking.limits import (
    NATIVE_SAMPLES,
    SHOTS,
    Cause,
    Combo,
    Family,
    build_circuit,
    combo_from_key,
    mentions_memory,
)
from umbral.core.contracts import EngineOptions
from umbral.engines.aer import (
    _PRECISION,  # pyright: ignore[reportPrivateUsage]
    AER_METHODS,
    _to_qiskit,  # pyright: ignore[reportPrivateUsage]
)
from umbral.engines.base import CapacityExceededError, default_registry
from umbral.engines.conformance import chi_square_pvalue
from umbral.engines.ir import Circuit
from umbral.engines.qsim import (
    QsimEngine,
    _to_cirq,  # pyright: ignore[reportPrivateUsage]
)
from umbral.engines.reference import statevector
from umbral.engines.stim import (
    STIM_EXACT_MAX_QUBITS,
    _counts_from_samples,  # pyright: ignore[reportPrivateUsage]
    to_stim_circuit,
)
from umbral.engines.tn import (
    TensorNetworkEngine,
    _build_quimb_circuit,  # pyright: ignore[reportPrivateUsage]
    _import_tn,  # pyright: ignore[reportPrivateUsage]
    _resolve_optimizer,  # pyright: ignore[reportPrivateUsage]
    decompose_to_2q,
)
from umbral.engines.unitary import gate_matrix

__all__ = [
    "TOLERANCE",
    "ProbeValue",
    "check_finite",
    "child_main",
    "classify_error",
    "execute",
    "tolerance",
    "validate",
]

type ProbeValue = complex | Mapping[str, float] | Mapping[str, int]
"""Amplitud de ``|0…0⟩``, probabilidades o cuentas, según la salida de la combinación."""

TOLERANCE: Final = {"complex128": 1e-9, "complex64": 1e-6}
_MIN_PVALUE: Final = 1e-3

_DETAIL_CHARS: Final = 500
_MAX_GATES_FOR_DEPTH: Final = 1_000_000
"""Con más puertas no se calcula la profundidad: gastaría tiempo de la prueba."""


# --------------------------------------------------------------------------------------------
# Ejecución
# --------------------------------------------------------------------------------------------


def _aer_native(
    combo: Combo, circuit: Circuit, seed: int, samples: int, on_translated: Callable[[], None]
) -> ProbeValue:
    aer: Any = importlib.import_module("qiskit_aer")
    qc = _to_qiskit(circuit)
    if combo.sampled:
        qc.measure_all()
    else:
        qc.save_amplitudes([0])
    on_translated()
    simulator: Any = aer.AerSimulator(
        method=AER_METHODS[combo.method],
        precision=_PRECISION[combo.precision],
        # Aer admite semillas de hasta 63 bits con signo.
        seed_simulator=seed % (1 << 63),
    )
    # Sin transpile: rechaza circuitos mayores que el tamaño nominal del simulador (63 qubits en
    # MPS), que no es un límite del método. Aer ya admite todas las puertas de estas familias.
    result: Any = simulator.run(qc, shots=samples if combo.sampled else 1).result()
    if not result.success:
        raise RuntimeError(str(result.status))
    if combo.sampled:
        # _to_qiskit invierte los qubits: la cadena de Qiskit ya queda en big-endian.
        return {str(k): int(v) for k, v in result.get_counts().items()}
    return complex(result.data(0)["amplitudes"][0])


def _qsim_native(circuit: Circuit, on_translated: Callable[[], None]) -> complex:
    cirq: Any = importlib.import_module("cirq")
    qsimcirq: Any = importlib.import_module("qsimcirq")
    program, qubits = _to_cirq(cirq, circuit)
    on_translated()
    engine = QsimEngine()
    options = qsimcirq.QSimOptions(
        max_fused_gate_size=engine.max_fused_gate_size, cpu_threads=engine.cpu_threads
    )
    simulator: Any = qsimcirq.QSimSimulator(qsim_options=options)
    amplitudes: Any = simulator.compute_amplitudes(program, [0], qubit_order=qubits)
    if len(amplitudes) == 0:
        raise MemoryError("qsim no pudo reservar el estado: devolvió una lista vacía")
    return complex(amplitudes[0])


def _tn_native(combo: Combo, circuit: Circuit, on_translated: Callable[[], None]) -> complex:
    engine = TensorNetworkEngine()
    qtn, ctg = _import_tn()
    zeros = "0" * circuit.num_qubits
    if combo.method == "tn-contract":
        network = _build_quimb_circuit(qtn, circuit, combo.precision)
        on_translated()
        return complex(network.amplitude(zeros, optimize=_resolve_optimizer(ctg, engine.optimizer)))
    gates = [
        (np.asarray(gate_matrix(op), dtype=combo.precision), op.qubits)
        for op in decompose_to_2q(circuit)
    ]
    on_translated()
    mps: Any = qtn.CircuitMPS(
        circuit.num_qubits, max_bond=engine.max_bond, cutoff=engine.cutoff, dtype=combo.precision
    )
    for matrix, qubits in gates:
        mps.apply_gate_raw(matrix, where=qubits)
    return complex(mps.amplitude(zeros))


def _stim_native(
    circuit: Circuit, seed: int, samples: int, on_translated: Callable[[], None]
) -> dict[str, int]:
    program, clbit_to_record = to_stim_circuit(circuit, measure_all_if_unmeasured=True)
    on_translated()
    sampler: Any = program.compile_sampler(seed=seed)
    drawn = np.asarray(sampler.sample(shots=samples), dtype=np.bool_)
    return _counts_from_samples(drawn, circuit.num_qubits, clbit_to_record)


def _ignore() -> None:
    return


def execute(
    combo: Combo,
    circuit: Circuit,
    *,
    seed: int,
    samples: int | None = None,
    on_translated: Callable[[], None] = _ignore,
) -> ProbeValue:
    """Ejecuta ``circuit`` por la vía de ``combo``. ``samples`` cambia el número de muestras.

    En ``native``, ``on_translated`` se llama al acabar la conversión al formato de la biblioteca
    (Python de UMBRAL) y antes de simular. En el uso actual, la conversión es parte del motor.
    """
    if combo.output == "native":
        drawn = NATIVE_SAMPLES if samples is None else samples
        if combo.engine == "aer":
            return _aer_native(combo, circuit, seed, drawn, on_translated)
        if combo.engine == "qsim":
            return _qsim_native(circuit, on_translated)
        if combo.engine == "tn":
            return _tn_native(combo, circuit, on_translated)
        if combo.engine == "stim":
            return _stim_native(circuit, seed, drawn, on_translated)
        raise ValueError(f"sin salida nativa: {combo.key}")
    shots = None if combo.output == "exact" else (SHOTS if samples is None else samples)
    options = EngineOptions(method=combo.method, precision=combo.precision, shots=shots)
    output = default_registry().create(combo.engine).run(circuit, options, seed)
    value = output.probabilities if shots is None else output.counts
    if value is None:
        raise RuntimeError(f"{combo.key}: el motor no devolvió la salida pedida")
    return value


def check_finite(value: ProbeValue) -> None:
    """Rechaza un resultado sin sentido. Una amplitud 0 es válida: con muchos qubits se redondea.

    Raises:
        ValueError: si la amplitud no es finita o la distribución está vacía.
    """
    if isinstance(value, Mapping):
        if not value:
            raise ValueError("salida vacía: ninguna probabilidad es finita y positiva")
    elif not cmath.isfinite(value):
        raise ValueError(f"amplitud no finita: {value!r}")


def classify_error(exc: BaseException, combo: Combo, n: int) -> Cause:
    """Causa de un fallo: tope del código, estimación de UMBRAL, memoria u otro error."""
    if isinstance(exc, CapacityExceededError):
        if combo.engine == "stim" and combo.output == "exact":
            cap: int | None = STIM_EXACT_MAX_QUBITS
        else:
            cap = getattr(_adapter_class(combo.engine), "max_qubits", None)
        return "code_cap" if cap is not None and n > cap else "estimate"
    if isinstance(exc, MemoryError) or mentions_memory(str(exc)):
        return "memory"
    return "engine_error"


def _adapter_class(engine: str) -> type[Any]:
    # Las clases se importan sin sus extras; el registro no crea motores no instalados.
    names = {
        "aer": ("umbral.engines.aer", "AerEngine"),
        "qsim": ("umbral.engines.qsim", "QsimEngine"),
        "stim": ("umbral.engines.stim", "StimEngine"),
        "tn": ("umbral.engines.tn", "TensorNetworkEngine"),
        "reference": ("umbral.engines.reference", "ReferenceEngine"),
    }
    module, name = names[engine]
    return cast("type[Any]", getattr(importlib.import_module(module), name))


# --------------------------------------------------------------------------------------------
# Validación
# --------------------------------------------------------------------------------------------


def tolerance(combo: Combo) -> float:
    """Error máximo admitido en probabilidades y amplitudes.

    El MPS de quimb descarta en cada corte un peso de hasta ``cutoff`` (1e-12 por defecto en
    UMBRAL), que en amplitud equivale a su raíz cuadrada.
    """
    base = TOLERANCE[combo.precision]
    if combo.engine == "tn" and combo.method == "mps":
        return max(base, math.sqrt(TensorNetworkEngine().cutoff))
    return base


def validate(combo: Combo, family: Family, n: int, *, seed: int) -> tuple[bool, float]:
    """Compara con el motor de referencia: ``(correcto, error máximo o p-valor)``.

    Las cuentas usan siempre 1024 muestras y χ² con ``p > 1e-3``; ``n`` debe ser pequeño para que
    cada resultado posible espere al menos cinco.
    """
    circuit = build_circuit(family, n, clifford=combo.method == "stabilizer", seed=seed)
    value = execute(combo, circuit, seed=seed, samples=SHOTS)
    check_finite(value)
    state = statevector(circuit)
    if not isinstance(value, Mapping):
        error = abs(value - complex(state[0]))
        return error <= tolerance(combo), error
    expected = {format(i, f"0{n}b"): float(p) for i, p in enumerate(np.abs(state) ** 2)}
    if combo.sampled:
        counts = {key: int(count) for key, count in value.items()}
        # El redondeo deja probabilidades de 1e-33 donde el valor exacto es 0.
        support = {key: p if p > 1e-12 else 0.0 for key, p in expected.items()}
        pvalue = chi_square_pvalue(counts, support)
        return pvalue > _MIN_PVALUE, pvalue
    error = max(abs(value.get(key, 0.0) - p) for key, p in expected.items())
    return error <= tolerance(combo), error


# --------------------------------------------------------------------------------------------
# Subproceso
# --------------------------------------------------------------------------------------------


def _prefer_as_oom_victim() -> None:
    """Si el vigilante llega tarde, el sistema mata esta prueba y no el runner."""
    try:
        Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")
    except OSError:
        return  # fuera de Linux no existe


def child_main(payload: Mapping[str, object], result_path: Path) -> None:
    """Ejecuta la prueba descrita en ``payload`` y deja el resultado en ``result_path``.

    El archivo se reescribe al entrar en cada fase, para saber en cuál estaba si lo matan.
    """
    _prefer_as_oom_victim()
    combo = combo_from_key(str(payload["combo"]))
    family = cast("Family", payload["family"])
    n = int(cast("int", payload["n"]))
    seed = int(cast("int", payload["seed"]))
    record: dict[str, object] = {}

    def save(**fields: object) -> None:
        record.update(fields)
        tmp = result_path.with_name(result_path.name + ".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, result_path)

    started = time.perf_counter()
    try:
        save(phase="import")
        default_registry().create(combo.engine)  # falla con un mensaje claro si falta el extra
        for module in _adapter_class(combo.engine).requires:
            importlib.import_module(module)
        if payload["mode"] == "validate":
            save(phase="run")
            valid, metric = validate(combo, family, n, seed=seed)
            save(cause="ok", valid=valid, metric=metric)
            return
        save(phase="build")
        started = time.perf_counter()
        circuit = build_circuit(family, n, clifford=combo.method == "stabilizer", seed=seed)
        gates = len(circuit.instructions)
        depth = circuit.depth() if gates <= _MAX_GATES_FOR_DEPTH else None
        native = combo.output == "native"
        save(
            phase="translate" if native else "run",
            build_s=time.perf_counter() - started,
            translate_s=None,  # en el uso actual va incluida en wall_s
            gates=gates,
            depth=depth,
        )
        started = time.perf_counter()

        def on_translated() -> None:
            nonlocal started
            save(phase="run", translate_s=time.perf_counter() - started)
            started = time.perf_counter()

        check_finite(execute(combo, circuit, seed=seed, on_translated=on_translated))
        save(cause="ok", wall_s=time.perf_counter() - started)
    except Exception as exc:  # toda causa de fallo es un resultado de la medición
        detail = f"{type(exc).__name__}: {exc}"[:_DETAIL_CHARS]
        save(
            cause=classify_error(exc, combo, n),
            detail=detail,
            wall_s=time.perf_counter() - started,
        )
    finally:
        save(peak_rss_bytes=current_peak_rss_bytes())
