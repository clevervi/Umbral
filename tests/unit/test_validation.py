"""Tests del esquema result.v1 y su validador (#24)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.core.contracts import (
    EngineInfo,
    EvidenceClass,
    Method,
    Precision,
    Result,
    ResultKind,
    SeedTree,
    Verdict,
    VerdictStatus,
)
from umbral.core.validation import (
    ResultValidationError,
    dumps_result,
    load_schema,
    loads_result,
    result_from_dict,
    result_to_dict,
    validate_result_dict,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "results"

# Fragmento esperado en el mensaje de error de cada fixture inválido: el mensaje debe decir
# qué campo falla y por qué.
INVALID_MESSAGES = {
    "result-kind-unknown": "result_kind: 'quantum' is not one of",
    "missing-run-id": "(raíz): 'run_id' is a required property",
    "negative-seed": "seeds/root: -1 is less than the minimum of 0",
    "seed-count-mismatch": "una semilla por repetición",
    "simulated-without-engine": "engine: None is not of type 'object'",
    "unknown-field": "Additional properties are not allowed ('notes' was unexpected)",
    "metric-not-number": "metrics/0/wall_s: 'rápido' is not of type 'number'",
    "schema-version-2": "schema_version: '1' was expected",
    "empty-metrics": "metrics: [] should be non-empty",
}


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_schema_is_valid_draft_2020_12() -> None:
    schema = load_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema_version"] == {"const": "1"}
    assert schema["properties"]["result_kind"]["enum"] == ["simulated", "theoretical", "hardware"]


@pytest.mark.parametrize("path", sorted((FIXTURES / "valid").glob("*.json")), ids=lambda p: p.stem)
def test_valid_fixtures(path: Path) -> None:
    data = _load(path)
    validate_result_dict(data)
    assert result_to_dict(result_from_dict(data)) == data


def test_every_invalid_fixture_has_an_expected_message() -> None:
    stems = {p.stem for p in (FIXTURES / "invalid").glob("*.json")}
    assert stems == set(INVALID_MESSAGES)


@pytest.mark.parametrize("name", sorted(INVALID_MESSAGES))
def test_invalid_fixtures_fail_with_clear_message(name: str) -> None:
    data = _load(FIXTURES / "invalid" / f"{name}.json")
    with pytest.raises(ResultValidationError) as exc:
        validate_result_dict(data)
    assert any(INVALID_MESSAGES[name] in e for e in exc.value.errors), exc.value.errors


def test_all_schema_errors_are_reported_at_once() -> None:
    data = _load(FIXTURES / "valid" / "simulated.json")
    data["result_kind"] = "x"
    data["run_id"] = ""
    with pytest.raises(ResultValidationError) as exc:
        validate_result_dict(data)
    assert len(exc.value.errors) == 2
    assert str(exc.value).startswith("resultado inválido:\n- ")


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_loads_rejects_non_json_numbers(token: str) -> None:
    text = (FIXTURES / "valid" / "simulated.json").read_text(encoding="utf-8")
    text = text.replace('"max_error": 1.1e-16', f'"max_error": {token}')
    with pytest.raises(ResultValidationError, match="valor numérico no válido"):
        loads_result(text)


def test_loads_rejects_non_object() -> None:
    with pytest.raises(ResultValidationError, match="objeto JSON"):
        loads_result("[]")


# --- Round-trip con Hypothesis -----------------------------------------------------------------

_seed = st.integers(min_value=0, max_value=2**64 - 1)
_text = st.text(min_size=1, max_size=20)
_finite = st.floats(allow_nan=False, allow_infinity=False, width=64)
_json_scalar = st.none() | st.booleans() | st.integers(-(2**53), 2**53) | _finite | st.text()
_json = st.recursive(
    _json_scalar,
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=3)
    ),
    max_leaves=8,
)
_metrics = st.dictionaries(st.text(min_size=1, max_size=10), _finite, max_size=4)

_methods: tuple[Method, ...] = ("statevector", "density-matrix", "mps", "stabilizer", "tn-contract")
_precisions: tuple[Precision, ...] = ("complex64", "complex128")
# "hardware" queda fuera: Result lo rechaza y las QPU usan hardware_run.v1 (UMBRAL-0012).
_kinds: tuple[ResultKind, ...] = ("simulated", "theoretical")
_classes: tuple[EvidenceClass, ...] = (
    "published",
    "reproduced",
    "simulated",
    "estimated",
    "hypothesis",
)
_statuses: tuple[VerdictStatus, ...] = ("pass", "fail", "inconclusive")


@st.composite
def results(draw: st.DrawFn) -> Result:
    kind = draw(st.sampled_from(_kinds))
    reps = draw(st.integers(min_value=1, max_value=4))
    engine = draw(
        st.builds(
            EngineInfo,
            name=_text,
            version=_text,
            method=st.sampled_from(_methods),
            precision=st.sampled_from(_precisions),
        )
    )
    if kind == "theoretical":
        engine = draw(st.none() | st.just(engine))
    return Result(
        run_id=draw(_text),
        experiment_id=draw(_text),
        result_kind=kind,
        evidence_class=draw(st.sampled_from(_classes)),
        params=draw(st.dictionaries(st.text(max_size=8), _json, max_size=4)),
        seeds=SeedTree(
            root=draw(_seed), repetitions=tuple(draw(st.lists(_seed, min_size=reps, max_size=reps)))
        ),
        environment=draw(st.dictionaries(st.text(max_size=8), _json, max_size=4)),
        engine=engine,
        selection_reason=draw(st.none() | st.text(max_size=30)),
        metrics=tuple(draw(st.lists(_metrics, min_size=reps, max_size=reps))),
        summary=draw(_metrics),
        verdict=Verdict(
            status=draw(st.sampled_from(_statuses)),
            detail=draw(_text),
            max_error=draw(st.none() | st.floats(min_value=0, allow_infinity=False)),
        ),
    )


@settings(max_examples=150, deadline=None)
@given(results())
def test_round_trip_json_object_json(result: Result) -> None:
    text = dumps_result(result)
    restored = loads_result(text)
    assert restored == result
    assert dumps_result(restored) == text
