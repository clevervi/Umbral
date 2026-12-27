"""Predicción con ruido de un experimento antes de enviarlo a la QPU (#102).

``umbral qpu predict`` hace lo mismo que ``submit`` hasta compilar (barrera económica, elección
de backend, layout compartido) y, en vez de enviar, lee la calibración publicada del backend
para los qubits que usarían los circuitos y los simula con ese ruido
(:mod:`umbral.hardware.noise`). No crea ningún job ni gasta cuota.

El resultado es un registro ``noise_prediction`` (:mod:`umbral.core.prediction_record`) con la
distribución exacta predicha, las cuentas esperadas con los shots pedidos y el veredicto que
daría el criterio de validación de cada circuito con ellas (y el del experimento completo, si
define uno: ``analysis``). Su clase de evidencia es
``simulated``: sirve para decidir si un experimento dará señal, nunca como resultado de hardware.

Admite los experimentos enviables y los candidatos de etapas aún no aprobadas
(:data:`umbral.hardware.experiments.PREDICTABLE`); subir una etapa exige enlazar en su PR la
predicción del experimento que la usa.
"""

from __future__ import annotations

import os
import platform
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from umbral import __version__
from umbral.core.prediction_record import (
    NOISE_PREDICTION_SCHEMA_VERSION,
    dumps_noise_prediction,
    loads_noise_prediction,
)
from umbral.core.seeding import new_run_id
from umbral.engines.qasm import to_qasm3
from umbral.hardware import noise
from umbral.hardware.experiments import (
    REFERENCE_ENGINE,
    REFERENCE_ENGINE_VERSION,
    HardwareExperiment,
)
from umbral.hardware.ibm import OPTIMIZATION_LEVEL
from umbral.hardware.lifecycle import (
    Session,
    account_entry,
    backend_entry,
    compile_batch,
)
from umbral.hardware.limits import PREDICT_MAX_QUBITS, check_shots
from umbral.hardware.selection import select_backend_and_layout, subset_calibration

__all__ = [
    "SIMULATOR",
    "load_prediction",
    "predict",
    "prediction_path",
    "save_prediction",
]

SIMULATOR: Final = "qiskit-aer"

type Prediction = dict[str, Any]


def prediction_path(out_dir: Path, run_id: str) -> Path:
    return out_dir / f"noise-prediction-{run_id}.json"


def save_prediction(record: Mapping[str, Any], path: Path) -> Path:
    """Valida y escribe de forma atómica (archivo temporal + ``os.replace``)."""
    text = dumps_noise_prediction(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def load_prediction(path: Path) -> Prediction:
    return loads_noise_prediction(path.read_text(encoding="utf-8"))


def predict(
    session: Session,
    experiment: HardwareExperiment,
    *,
    shots: int,
    out_dir: Path,
    backend_name: str | None = None,
) -> tuple[Prediction, Path]:
    """Verifica la cuenta, elige backend, compila, lee la calibración y simula con ruido.

    Raises:
        ValueError: shots no admitidos.
        PlanNotAllowedError: los shots superan el máximo del experimento o la barrera económica
            no se cumple (código 4).
        NoisePredictionError: falta calibración o el circuito no se puede simular.
    """
    check_shots(shots, max_shots=experiment.max_shots)
    prepared = session.clock()
    provider = session.provider
    circuits = experiment.circuits()
    references = experiment.references()

    account = provider.verify_account()
    account_checked = session.clock()
    widest = max(circuit.num_qubits for circuit in circuits)
    backends = provider.list_backends(min_qubits=widest)
    opt_level = session.execution_options.get("optimization_level", OPTIMIZATION_LEVEL)
    level = (
        int(opt_level)
        if isinstance(opt_level, int) and not isinstance(opt_level, bool)
        else OPTIMIZATION_LEVEL
    )
    selection = select_backend_and_layout(
        provider,
        backends,
        circuits,
        backend_name=backend_name,
        optimization_level=level,
        reference_index=experiment.layout_reference,
    )
    backend = selection.backend
    compiled, initial_layout = compile_batch(
        provider,
        circuits,
        backend,
        selection.initial_layout or None,
        precompiled={selection.reference_index: selection.reference_compiled},
    )

    actives = [noise.active_qubits(item.transpiled_qasm3) for item in compiled]
    qubits = sorted({q for active in actives for q in active})
    calibration = subset_calibration(selection.calibration, qubits)
    calibrated = session.clock()

    entries: list[dict[str, Any]] = []
    notes: list[str] = []
    for item, circuit, built, active, reference in zip(
        experiment.batch, compiled, circuits, actives, references, strict=True
    ):
        distribution = noise.noisy_distribution(
            circuit.transpiled_qasm3, calibration, max_qubits=PREDICT_MAX_QUBITS
        )
        counts = noise.expected_counts(distribution.probabilities, shots)
        notes += [n for n in distribution.notes if n not in notes]
        entries.append(
            {
                "name": built.name,
                "num_qubits": built.num_qubits,
                "num_clbits": built.num_clbits,
                "original_qasm3": to_qasm3(built),
                "transpiled_qasm3": circuit.transpiled_qasm3,
                "layout": list(circuit.layout),
                "active_qubits": list(active),
                "depth": circuit.depth,
                "ops": dict(sorted(circuit.ops.items())),
                "reference": {
                    "evidence_class": "simulated",
                    "engine": REFERENCE_ENGINE,
                    "engine_version": REFERENCE_ENGINE_VERSION,
                    "probabilities": reference,
                },
                "predicted": {
                    "evidence_class": "simulated",
                    "probabilities": dict(distribution.probabilities),
                    "expected_counts": counts,
                    "validation": item.validator(counts, reference).to_dict(),
                },
            }
        )

    sdk: dict[str, str] = {**provider.software_versions(), **noise.versions()}
    record: Prediction = {
        "schema_version": NOISE_PREDICTION_SCHEMA_VERSION,
        "record_type": "noise_prediction",
        "run_id": new_run_id(),
        "experiment": experiment.key,
        "experiment_id": experiment.experiment_id,
        "params": dict(experiment.params),
        "timestamps": {
            "prepared": prepared,
            "account_checked": account_checked,
            "calibrated": calibrated,
            "predicted": session.clock(),
        },
        "software": {
            "umbral": __version__,
            "adapter": session.adapter_version,
            "python": platform.python_version(),
            "commit": session.commit,
            "sdk": dict(sorted(sdk.items())),
        },
        "provider": account_entry(account),
        "backend": backend_entry(backend),
        "execution": {
            "shots": shots,
            "max_qubits": experiment.max_qubits,
            "stage_approved": experiment.approved,
            "initial_layout": list(initial_layout) or list(compiled[0].layout),
            "options": dict(session.execution_options),
        },
        "model": {
            "simulator": SIMULATOR,
            "method": noise.PREDICTION_METHOD,
            "components": list(noise.NOISE_COMPONENTS),
            "notes": notes,
        },
        "calibration": calibration,
        "layout_selection": selection.to_dict(),
        "circuits": entries,
        "evidence": {"class": "simulated"},
    }
    analysis = experiment.analyze([entry["predicted"]["expected_counts"] for entry in entries])
    if analysis is not None:
        record["analysis"] = analysis.to_dict()
    path = save_prediction(record, prediction_path(out_dir, record["run_id"]))
    return record, path
