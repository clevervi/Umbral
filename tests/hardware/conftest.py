"""Fixtures compartidas por las pruebas de hardware (sin red ni credenciales reales)."""

from __future__ import annotations

import copy
import itertools
import re
from collections.abc import Callable
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from umbral.engines.ir import Measure
from umbral.engines.qasm import to_qasm3
from umbral.hardware import cli, experiments
from umbral.hardware.experiments import BatchCircuit, HardwareExperiment
from umbral.hardware.ibm import Transpiled
from umbral.hardware.validation import validate_ghz
from umbral.research.entanglement import EXPERIMENT_ID as GHZ_ID
from umbral.research.entanglement import ghz_circuit

type RecordFactory = Callable[..., dict[str, Any]]

BELL_QASM3 = (
    'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n'
    "h q[0];\ncx q[0], q[1];\nc[0] = measure q[0];\nc[1] = measure q[1];\n"
)
FINGERPRINT = "0123456789abcdef"


def _measured_record_v1() -> dict[str, Any]:
    """Registro ``hardware_run.v1`` (un solo circuito), como los ya publicados."""
    return {
        "schema_version": "1",
        "record_type": "hardware_run",
        "run_id": "01938a2b-0000-7000-8000-000000000001",
        "experiment_id": "ghz.v1",
        "params": {"n": 2},
        "status": "done",
        "timestamps": {
            "prepared": "2026-12-10T12:00:00Z",
            "account_checked": "2026-12-10T12:00:01Z",
            "submitted": "2026-12-10T12:00:02Z",
            "finished": "2026-12-10T12:05:00.250Z",
            "validated": "2026-12-10T12:05:01Z",
        },
        "software": {
            "umbral": "0.0.0",
            "adapter": "ibm.v1",
            "python": "3.12.0",
            "commit": "abc1234",
            "sdk": {"qiskit": "2.3.0", "qiskit-ibm-runtime": "0.52.1"},
        },
        "provider": {
            "name": "ibm_quantum",
            "plan": "open",
            "pricing_type": "free",
            "region": "us-east",
            "instance_fingerprint": FINGERPRINT,
            "usage_remaining_seconds": 540.0,
            "usage_limit_seconds": 600.0,
        },
        "backend": {
            "name": "ibm_fake_heron",
            "num_qubits": 133,
            "version": "1.2.3",
            "processor_type": "Heron r2",
            "simulator": False,
        },
        "execution": {
            "shots": 1024,
            "max_execution_time_s": 30,
            "max_qubits": 5,
            "options": {"optimization_level": 1},
        },
        "circuit": {
            "name": "ghz2",
            "num_qubits": 2,
            "num_clbits": 2,
            "original_qasm3": BELL_QASM3,
            "transpiled_qasm3": BELL_QASM3,
            "layout": [5, 6],
            "depth": 4,
            "ops": {"cz": 1, "measure": 2, "rz": 2, "sx": 1},
        },
        "job": {
            "id": "d1abcdef0123456789",
            "provider_status": "DONE",
            "error": None,
            "timestamps": {
                "created": "2026-12-10T12:00:02Z",
                "running": "2026-12-10T12:04:50Z",
                "finished": "2026-12-10T12:05:00Z",
            },
            "qpu_seconds": 2.0,
            "tags": ["umbral-exp-bell"],
        },
        "calibration": {"qubits": {"5": {"t1_s": 1e-4}}},
        "result": {"counts": {"00": 500, "11": 480, "01": 20, "10": 24}},
        "reference": {
            "evidence_class": "simulated",
            "engine": "reference",
            "engine_version": "1",
            "probabilities": {"00": 0.5, "11": 0.5},
        },
        "validation": {
            "criterion": "P(0...0 o 1...1) con IC de Wilson 95 % por encima de 0.5",
            "metrics": {"tvd": 0.043, "hellinger_fidelity": 0.957},
            "verdict": {"status": "pass", "detail": "ok", "max_error": 0.043},
        },
        "evidence": {
            "class": "hardware_measured",
            "checks": {
                "plan_verified": True,
                "instance_matches": True,
                "job_done": True,
                "backend_matches": True,
                "backend_physical": True,
                "executed_timestamp": True,
                "qpu_usage_positive": True,
            },
        },
    }


def _measured_record() -> dict[str, Any]:
    """Registro ``hardware_run.v2`` medido con un solo circuito (Bell)."""
    record = _measured_record_v1()
    circuit = record.pop("circuit")
    circuit.update(
        reference=record.pop("reference"),
        result=record.pop("result"),
        validation=record.pop("validation"),
    )
    record["schema_version"] = "2"
    record["circuits"] = [circuit]
    record["execution"].update(max_circuits=24, initial_layout=[5, 6])
    record["analysis"] = None
    return record


def _set(record: dict[str, Any], path: str, value: Any) -> None:
    node: Any = record
    keys = path.split(".")
    for key in keys[:-1]:
        node = node[int(key)] if isinstance(node, list) else node[key]
    if value is _DELETE:
        del node[keys[-1]]
    else:
        node[keys[-1]] = value


_DELETE = object()


def _factory(base: Callable[[], dict[str, Any]]) -> RecordFactory:
    def factory(**changes: Any) -> dict[str, Any]:
        record = copy.deepcopy(base())
        for path, value in changes.items():
            _set(record, path, value)
        return record

    return factory


@pytest.fixture
def make_record() -> RecordFactory:
    """Devuelve un registro v2 ``hardware_measured`` válido con cambios por ruta punteada.

    ``make_record(**{"backend.simulator": True})`` cambia un campo y
    ``make_record(**{"circuits.0.layout": None})`` uno del primer circuito; el valor ``DELETE``
    lo borra.
    """
    return _factory(_measured_record)


@pytest.fixture
def make_record_v1() -> RecordFactory:
    """Como :func:`make_record`, pero con un registro v1 (formato de los ya publicados)."""
    return _factory(_measured_record_v1)


@pytest.fixture
def delete() -> object:
    return _DELETE


# --------------------------------------------------------------------------------------------
# Doble del SDK de IBM con las formas de qiskit-ibm-runtime 0.52.1 (sin red).
# --------------------------------------------------------------------------------------------

API_KEY = "fake-api-key-0123456789abcdef"
CRN = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc0123:inst-4567-89ab::"
IBM_ENV = {"IBM_QUANTUM_API_KEY": API_KEY, "IBM_QUANTUM_INSTANCE": CRN}


def _param(name: str, value: Any, unit: str = "") -> dict[str, Any]:
    return {"date": "2026-12-10T11:00:00Z", "name": name, "unit": unit, "value": value}


def fake_properties(num_qubits: int) -> dict[str, Any]:
    """Calibración falsa con el formato de ``BackendProperties.to_dict()`` de IBM: T1, T2 y
    lectura asimétrica por qubit, ``h``, ``sx``, ``x`` y ``rz`` por qubit y ``cx`` y ``cz`` entre
    vecinos de una cadena (en los dos sentidos)."""
    qubits = [
        [
            _param("T1", 100.0 + q, "us"),
            _param("T2", 80.0, "us"),
            _param("readout_error", 0.02),
            _param("prob_meas1_prep0", 0.01),
            _param("prob_meas0_prep1", 0.03),
            _param("readout_length", 1200, "ns"),
        ]
        for q in range(num_qubits)
    ]
    gates: list[dict[str, Any]] = []
    for q in range(num_qubits):
        for gate, error, length in (
            ("h", 3e-4, 36),
            ("sx", 2e-4, 36),
            ("x", 2e-4, 36),
            ("rz", 0, 0),
        ):
            gates.append(
                {
                    "gate": gate,
                    "qubits": [q],
                    "parameters": [
                        _param("gate_error", error),
                        _param("gate_length", length, "ns"),
                    ],
                }
            )
    for a in range(num_qubits - 1):
        for pair in ([a, a + 1], [a + 1, a]):
            for gate, error in (("cx", 5e-3), ("cz", 4e-3)):
                gates.append(
                    {
                        "gate": gate,
                        "qubits": pair,
                        "parameters": [
                            _param("gate_error", error),
                            _param("gate_length", 68, "ns"),
                        ],
                    }
                )
    gates.append({"gate": "reset", "qubits": [0], "parameters": [_param("gate_length", 1, "us")]})
    return {
        "backend_name": "fake",
        "last_update_date": "2026-12-10T11:00:00Z",
        "qubits": qubits,
        "gates": gates,
    }


_FAKE_NATIVE_GATES = frozenset({"h", "sx", "x", "rz", "cx", "cz"})


def physical_qasm3(circuit: Any, layout: tuple[int, ...]) -> str:
    """QASM 3 del circuito con qubits físicos ``$n``, como el que transpila IBM.

    Si el circuito IR contiene puertas no nativas para :func:`fake_properties` (p. ej. ``cp``,
    ``swap`` o ``mcx`` en pruebas sin Qiskit), sintetiza un QASM 3 físico con puertas ``sx`` y
    ``cz`` sobre los vecinos de ``layout`` y las medidas originales del circuito.
    """
    if all(op.gate in _FAKE_NATIVE_GATES for op in circuit.operations):
        lines = [line for line in to_qasm3(circuit).splitlines() if not line.startswith("qubit[")]
        return re.sub(
            r"\bq\[(\d+)\]", lambda m: f"${layout[int(m.group(1))]}", "\n".join(lines) + "\n"
        )
    lines = ["OPENQASM 3.0;", 'include "stdgates.inc";', f"bit[{circuit.num_clbits}] c;"]
    lines += [f"sx ${q};" for q in layout]
    lines += [f"cz ${a}, ${b};" for a, b in itertools.pairwise(sorted(layout))]
    for inst in circuit.instructions:
        if isinstance(inst, Measure):
            lines.append(f"c[{inst.clbit}] = measure ${layout[inst.qubit]};")
    return "\n".join(lines) + "\n"


class FakeBackend:
    """Backend remoto. ``configuration().simulator`` y ``is_mock`` como en ``IBMBackend``.

    ``props``: ``"ok"`` (calibración de :func:`fake_properties`), ``"none"`` (el backend no la
    publica) o ``"error"`` (la consulta falla).
    """

    def __init__(
        self,
        name: str,
        num_qubits: int = 127,
        *,
        simulator: bool = False,
        pending: int | None = 0,
        is_mock: bool = False,
        broken_config: bool = False,
        processor: Any = None,
        props: str = "ok",
        properties_data: dict[str, Any] | None = None,
        rep_delay_range: tuple[float, float] | None = (0.0, 0.0005),
        dynamic_reprate_enabled: bool = True,
    ) -> None:
        self.name = name
        self.props = props
        self.properties_data = properties_data
        self.properties_calls: list[bool] = []
        self.num_qubits = num_qubits
        self.backend_version = "1.2.3"
        self.is_mock = is_mock
        self._simulator = simulator
        self._pending = pending
        self._broken = broken_config
        self._processor = {"family": "Eagle", "revision": "3"} if processor is None else processor
        self._rep_delay_range = rep_delay_range
        self._dynamic_reprate = dynamic_reprate_enabled

    def configuration(self) -> Any:
        if self._broken:
            raise RuntimeError("sin configuración")
        return SimpleNamespace(
            simulator=self._simulator,
            processor_type=self._processor,
            rep_delay_range=self._rep_delay_range,
            dynamic_reprate_enabled=self._dynamic_reprate,
        )

    def status(self) -> Any:
        if self._pending is None:
            raise RuntimeError("sin estado")
        return SimpleNamespace(pending_jobs=self._pending)

    def properties(self, refresh: bool = False) -> Any:
        self.properties_calls.append(refresh)
        if self.props == "error":
            raise RuntimeError("sin propiedades")
        if self.props == "none":
            return None
        data = (
            fake_properties(self.num_qubits)
            if self.properties_data is None
            else self.properties_data
        )
        return SimpleNamespace(to_dict=lambda: data)


class FakeSdkBackend(FakeBackend):
    """Simula un backend falso del SDK (``qiskit_ibm_runtime.fake_provider``)."""


FakeSdkBackend.__module__ = "qiskit_ibm_runtime.fake_provider.backends.fake_x"


class FakeProps:
    last_update_date = "2026-12-10T11:00:00Z"

    def __init__(self) -> None:
        self.gates = [
            SimpleNamespace(
                gate="cz",
                qubits=[10, 11],
                parameters=[SimpleNamespace(name="gate_error", value=0.004)],
            ),
            SimpleNamespace(
                gate="cz",
                qubits=[11, 12],
                parameters=[SimpleNamespace(name="gate_error", value=0.006)],
            ),
            SimpleNamespace(
                gate="sx", qubits=[10], parameters=[SimpleNamespace(name="gate_error", value=1e-4)]
            ),
        ]

    def t1(self, q: int) -> float:
        return 1e-4 + q * 1e-6

    def t2(self, q: int) -> float:
        if q == 11:
            raise KeyError("t2")
        return 5e-5

    def readout_error(self, q: int) -> float:
        return 0.01


def full_properties(num_qubits: int, **overrides: Any) -> Any:
    """``BackendProperties`` con ``to_dict()`` (el formato de :func:`fake_properties`), como
    los de ``job.properties()`` del SDK. ``overrides`` sustituye claves del diccionario."""
    data = {**fake_properties(num_qubits), **overrides}
    return SimpleNamespace(to_dict=lambda: data, last_update_date=data.get("last_update_date"))


class FakeJob:
    """``RuntimeJobV2``: estados en texto, resultado ``PrimitiveResult`` y ``metrics()``."""

    def __init__(
        self,
        job_id: str,
        backend: FakeBackend | None,
        *,
        tags: list[str],
        statuses: list[str] | None = None,
        counts_le: list[dict[str, int]] | None = None,
        instance: str | None = CRN,
        usage: dict[str, Any] | None = None,
        timestamps: dict[str, Any] | None = None,
        error: str | None = None,
        properties: Any = None,
    ) -> None:
        self._id = job_id
        self._properties = FakeProps() if properties is None else properties
        self._backend = backend
        self.tags = tags
        self.instance = instance
        self._statuses = list(statuses or ["QUEUED", "RUNNING", "DONE"])
        self._counts = counts_le
        self._usage = {"quantum_seconds": 2} if usage is None else usage
        self._timestamps = (
            {
                "created": "2026-12-10T12:00:02.1Z",
                "running": "2026-12-10T12:04:50Z",
                "finished": "2026-12-10T12:05:00Z",
            }
            if timestamps is None
            else timestamps
        )
        self._error = error
        self.cancelled = False
        self.status_calls = 0

    def job_id(self) -> str:
        return self._id

    def status(self) -> str:
        self.status_calls += 1
        if len(self._statuses) > 1:
            return self._statuses.pop(0)
        return self._statuses[0]

    def error_message(self) -> str | None:
        return self._error

    def result(self) -> list[Any]:
        """``PrimitiveResult``: un resultado por PUB, en el orden de envío."""

        def pub(counts: dict[str, int]) -> Any:
            data = SimpleNamespace(get_counts=lambda: dict(counts))
            return SimpleNamespace(join_data=lambda: data)

        return [pub(counts) for counts in self._counts or [{}]]

    def metrics(self) -> dict[str, Any]:
        return {"timestamps": self._timestamps, "usage": self._usage}

    def backend(self) -> FakeBackend | None:
        return self._backend

    def properties(self) -> Any:
        """Por defecto, ``FakeProps`` (sin ``to_dict``: captura de respaldo). Con
        ``properties=``, lo que se le pase: ``full_properties``, ``None`` o una excepción."""
        if isinstance(self._properties, Exception):
            raise self._properties
        if self._properties == "none":
            return None
        return self._properties

    def cancel(self) -> None:
        self.cancelled = True
        self._statuses = ["CANCELLED"]


class FakeSampler:
    def __init__(self, sdk: FakeSdk, backend: FakeBackend) -> None:
        self._sdk = sdk
        self._backend = backend
        self.options = SimpleNamespace(
            default_shots=4096,
            max_execution_time=None,
            environment=SimpleNamespace(job_tags=None),
            twirling=SimpleNamespace(enable_gates=None, enable_measure=None),
            dynamical_decoupling=SimpleNamespace(enable=None, sequence_type=None),
            execution=SimpleNamespace(rep_delay=None),
        )
        self.runs: list[dict[str, Any]] = []

    def run(self, pubs: list[Any], shots: int | None = None) -> FakeJob:
        if self._sdk.run_error is not None:
            raise self._sdk.run_error
        tags = list(self.options.environment.job_tags or [])
        if len(tags) > 8:  # como la API de IBM: error 1204 al crear el job (run 48614930718)
            raise RuntimeError(f"400 Client Error: code 1204: {tags} exceeds the maximum (max=8)")
        self.runs.append({"pubs": pubs, "shots": shots})
        job_id = f"job-{len(self._sdk.service_obj.jobs) + 1:03d}"
        counts = self._sdk.counts_le
        if self._sdk.counts_fn is not None:
            counts = [self._sdk.counts_fn(pub, shots) for pub in pubs]
        job = FakeJob(
            job_id,
            self._backend,
            tags=list(self.options.environment.job_tags or []),
            counts_le=None if counts is None else counts if isinstance(counts, list) else [counts],
            **self._sdk.job_kwargs,
        )
        self._sdk.service_obj.jobs[job_id] = job
        return job


class FakeService:
    """``QiskitRuntimeService`` con canal ``ibm_quantum_platform``."""

    def __init__(self) -> None:
        self.active = CRN
        self.instance_list: list[dict[str, Any]] = [
            {
                "crn": CRN,
                "plan": "open",
                "name": "open-instance",
                "tags": [],
                "pricing_type": "free",
            },
            {
                "crn": CRN.replace("inst-4567", "paid-0000"),
                "plan": "pay-as-you-go",
                "name": "paid",
                "tags": [],
                "pricing_type": "paygo",
            },
        ]
        self.usage_data: dict[str, Any] = {
            "usage_consumed_seconds": 60,
            "usage_limit_seconds": 600,
            "usage_remaining_seconds": 540,
            "usage_limit_reached": False,
        }
        self.backend_list: list[FakeBackend] = [
            FakeBackend("ibm_busy", pending=40),
            FakeBackend("ibm_free", pending=2),
            FakeBackend("ibm_small", num_qubits=5, pending=0),
        ]
        self.jobs: dict[str, FakeJob] = {}
        self.backends_calls: list[dict[str, Any]] = []
        self.account_error: Exception | None = None
        self.usage_error: Exception | None = None
        self.usage_fn: Callable[[], dict[str, Any]] | None = None

    def active_instance(self) -> str:
        return self.active

    def instances(self) -> list[dict[str, Any]]:
        if self.account_error is not None:
            raise self.account_error
        return self.instance_list

    def usage(self) -> dict[str, Any]:
        if self.usage_error is not None:
            raise self.usage_error
        if self.usage_fn is not None:
            return self.usage_fn()
        return self.usage_data

    def backends(self, **filters: Any) -> list[FakeBackend]:
        self.backends_calls.append(filters)
        return [b for b in self.backend_list if b.num_qubits >= filters.get("min_num_qubits", 1)]

    def job(self, job_id: str) -> FakeJob:
        if job_id not in self.jobs:
            raise RuntimeError(f"job {job_id} no existe")
        return self.jobs[job_id]


class FakeSdk:
    """Pasarela ``IBMSdk`` sin red. Registra cada llamada para comprobar la barrera."""

    def __init__(self) -> None:
        self.is_available = True
        self.service_obj = FakeService()
        self.service_error: Exception | None = None
        self.run_error: Exception | None = None
        self.service_calls: list[Any] = []
        self.samplers: list[FakeSampler] = []
        # Un dict: cuentas del único PUB; una lista: cuentas de cada PUB, en orden.
        self.counts_le: dict[str, int] | list[dict[str, int]] | None = {
            "00": 500,
            "11": 480,
            "10": 30,
            "01": 14,
        }
        # Si se define, da las cuentas (little-endian) de cada PUB a partir del circuito enviado.
        self.counts_fn: Callable[[Any, int | None], dict[str, int]] | None = None
        self.job_kwargs: dict[str, Any] = {}
        self.transpile_calls: list[dict[str, Any]] = []

    def available(self) -> bool:
        return self.is_available

    def versions(self) -> dict[str, str]:
        return {"qiskit-ibm-runtime": "0.52.1", "qiskit": "2.6.3"}

    def service(self, credentials: Any) -> FakeService:
        self.service_calls.append(credentials)
        if self.service_error is not None:
            raise self.service_error
        return self.service_obj

    def sampler(self, backend: FakeBackend) -> FakeSampler:
        sampler = FakeSampler(self, backend)
        self.samplers.append(sampler)
        return sampler

    def transpile(self, circuit: Any, backend: Any, initial_layout: Any = None) -> Any:
        """Layout libre 10, 11, …; con ``initial_layout``, ese mismo (sin enrutado)."""
        self.transpile_calls.append({"circuit": circuit.name, "initial_layout": initial_layout})
        layout = (
            tuple(10 + q for q in range(circuit.num_qubits))
            if initial_layout is None
            else tuple(initial_layout)
        )
        return Transpiled(
            payload=circuit,
            qasm3=physical_qasm3(circuit, layout),
            layout=layout,
            depth=circuit.depth(),
            ops={"cz": 1, "measure": circuit.num_clbits},
            initial_layout=layout,
        )


@pytest.fixture
def fake_props() -> Callable[[int], dict[str, Any]]:
    """:func:`fake_properties`, para pruebas que construyen calibraciones propias."""
    return fake_properties


@pytest.fixture
def fake_sdk() -> FakeSdk:
    return FakeSdk()


@pytest.fixture
def ibm_env() -> dict[str, str]:
    return dict(IBM_ENV)


@pytest.fixture
def fakes() -> SimpleNamespace:
    """Clases de los dobles, para pruebas que construyen backends o jobs propios."""
    return SimpleNamespace(
        FakeBackend=FakeBackend,
        FakeSdkBackend=FakeSdkBackend,
        FakeJob=FakeJob,
        fake_properties=fake_properties,
        full_properties=full_properties,
    )


@pytest.fixture
def candidate(monkeypatch: pytest.MonkeyPatch) -> HardwareExperiment:
    """Candidato de una etapa sin aprobar (GHZ de 9 qubits), añadido a las listas de
    experimentos y a la CLI. Hoy no hay candidatos reales (``ghz8``, ``ghz_parity``, ``qft_qpe``,
    ``ecdlp_toy`` y ``reversible_pieces`` se aprobaron con sus predicciones), y las pruebas de
    «solo predict» necesitan uno."""
    ghz9 = HardwareExperiment(
        key="ghz9",
        experiment_id=GHZ_ID,
        params={"n": 9},
        description="GHZ de 9 qubits (candidato de prueba, solo predict)",
        batch=(BatchCircuit(build=lambda: ghz_circuit(9), validator=validate_ghz),),
        max_qubits=9,
    )
    candidates = MappingProxyType({**experiments.CANDIDATES, "ghz9": ghz9})
    predictable = MappingProxyType({**experiments.EXPERIMENTS, **candidates})
    monkeypatch.setattr(experiments, "CANDIDATES", candidates)
    monkeypatch.setattr(experiments, "PREDICTABLE", predictable)
    monkeypatch.setattr(cli, "PREDICTABLE", predictable)
    return ghz9
