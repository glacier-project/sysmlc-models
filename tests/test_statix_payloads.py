from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from sysmlc_models.scenarios import SCENARIOS
from sysmlc_models.validation import (
    Entry,
    Input,
    Scenario,
    assert_result,
    validate_scenario,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import syside
    from sysmlc.semantics.statemachine.signals import SignalCatalog
    from sysmlc_statix.program import CProgram

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("SYSMLC_VALIDATION_BACKEND") != "statix",
        reason="Statix adapter checks require the Statix validation extra",
    ),
]

_MODEL = """package TypedHost {
    private import ScalarValues::*;
    private import SI::*;
    item def Sample {
        attribute count : Integer;
        attribute reading : Real;
        attribute enabled : Boolean;
    }
    item def Reset;
    package Alpha {
        item def Alarm { attribute code : Integer; }
    }
    package Beta {
        item def Alarm { attribute code : Integer; }
    }
    state def AmbiguousMachine {
        attribute code : Integer := 0;
        entry; then waiting;
        state waiting;
        state alpha;
        state beta;
        transition first waiting accept a : Alpha::Alarm
            do assign code := a.code then alpha;
        transition first waiting accept b : Beta::Alarm
            do assign code := b.code then beta;
    }
    state def Machine {
        attribute count : Integer := 0;
        attribute reading : Real := 0.0;
        attribute enabled : Boolean := false;
        entry; then waiting;
        state waiting;
        state received;
        transition first waiting accept sample : Sample
            do action {
                assign count := sample.count;
                then assign reading := sample.reading;
                then assign enabled := sample.enabled;
            } then received;
        transition first received accept after 0.1 [s] then waiting;
        transition first received accept Reset then waiting;
    }
}
"""


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("typed-host")
    model = directory / "host.sysml"
    model.write_text(_MODEL)
    subprocess.run(
        ["syside", "check", str(model)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return directory


@pytest.fixture
def local_model(model_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def locate_model(name: str) -> Path:
        return model_dir

    monkeypatch.setattr("sysmlc_models._validation.model_path", locate_model)


@pytest.fixture(scope="module")
def program(model_dir: Path) -> CProgram:
    from sysmlc.sysml.loading import load_model
    from sysmlc_statix.builder import build_statix

    return build_statix(load_model(model_dir), "TypedHost::Machine")


@pytest.fixture(scope="module")
def catalog(model_dir: Path) -> SignalCatalog:
    from sysmlc.semantics.statemachine.signals import SignalCatalog
    from sysmlc.sysml.loading import load_model

    return SignalCatalog(load_model(model_dir), ["TypedHost::Machine"])


@pytest.fixture(scope="module")
def definition(catalog: SignalCatalog) -> syside.Definition:
    return catalog.definition_for(catalog.resolve_external("Sample"))


def _sample(time: int, count: int, reading: float, enabled: bool) -> Input:
    return Input(
        time,
        "Sample",
        (("count", count), ("reading", reading), ("enabled", enabled)),
    )


@pytest.mark.usefixtures("local_model")
@pytest.mark.parametrize("second_ms", [202, 203, 204])
def test_typed_input_before_at_and_after_deadline(
    second_ms: int, tmp_path: Path
) -> None:
    # The first input starts a timer due at 203; the tick runs before the
    # second input. A Sample sent while received is active is ignored.
    accepted = second_ms >= 203
    expected = (7, -0.125, False) if accepted else (-3, 1.25, True)
    scenario = Scenario(
        "typed-clock",
        "local",
        "TypedHost::Machine",
        204,
        (Entry(0, "waiting"), Entry(103, "received"), Entry(203, "waiting"))
        + ((Entry(second_ms, "received"),) if accepted else ()),
        ticks_ms=(203,),
        inputs=(
            _sample(103, -3, 1.25, True),
            _sample(second_ms, 7, -0.125, False),
            _sample(205, 99, 99.0, True),
        ),
        attributes=tuple(
            zip(("count", "reading", "enabled"), expected, strict=True)
        ),
    )
    result = validate_scenario(scenario, "statix", tmp_path)
    assert tuple(type(value) for _, value in result.attributes) == (
        int,
        float,
        bool,
    )


@pytest.mark.usefixtures("local_model")
@pytest.mark.parametrize("reverse", [False, True])
def test_empty_signal_and_equal_time_input_order(
    reverse: bool, tmp_path: Path
) -> None:
    inputs = (_sample(103, 2, 0.25, True), Input(103, "Reset"))
    scenario = Scenario(
        "typed-order",
        "local",
        "TypedHost::Machine",
        103,
        (Entry(0, "waiting"), Entry(103, "received"))
        + (() if reverse else (Entry(103, "waiting"),)),
        inputs=tuple(reversed(inputs)) if reverse else inputs,
        attributes=(("count", 2), ("reading", 0.25), ("enabled", True)),
    )
    validate_scenario(scenario, "statix", tmp_path)


@pytest.mark.parametrize(
    ("event", "message"),
    [
        (Input(0, "Unknown"), "unknown Statix input"),
        (Input(0, "TypedHost::Sample"), "unknown Statix input"),
        (Input(0, "Reset", (("count", 1),)), "no emitted payload"),
        (Input(0, "Sample"), "payload fields"),
        (Input(0, "Sample", (("count", 1),)), "payload fields"),
        (
            Input(
                0, "Sample", (*_sample(0, 1, 0.5, True).fields, ("extra", 2))
            ),
            "payload fields",
        ),
        (
            Input(
                0, "Sample", (*_sample(0, 1, 0.5, True).fields, ("count", 2))
            ),
            "payload fields",
        ),
    ],
)
def test_invalid_input_schema(
    program: CProgram, catalog: SignalCatalog, event: Input, message: str
) -> None:
    from sysmlc_models._validation.statix_host import _dispatch

    with pytest.raises(ValueError, match=message):
        name = "Reset" if event.signal == "Reset" else "Sample"
        _dispatch(program, event, catalog.definition_for(name))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("count", True),
        ("count", 1.5),
        ("count", 2**31),
        ("count", -(2**31) - 1),
        ("count", "1"),
        ("reading", True),
        ("reading", float("nan")),
        ("reading", float("inf")),
        ("reading", 10**400),
        ("enabled", 1),
        ("enabled", "false"),
    ],
)
def test_invalid_scalar_values(
    program: CProgram, definition: syside.Definition, field: str, value: object
) -> None:
    from typing import cast

    from sysmlc_models._validation.statix_host import _dispatch
    from sysmlc_models.validation import Scalar

    event = _sample(0, 1, 0.5, True)
    fields = dict(event.fields)
    fields[field] = cast("Scalar", value)
    with pytest.raises(ValueError, match="not representable"):
        _dispatch(
            program, replace(event, fields=tuple(fields.items())), definition
        )


def test_generated_signal_name_collision_is_rejected(
    program: CProgram, definition: syside.Definition
) -> None:
    from sysmlc_models._validation.statix_host import _dispatch

    collision = replace(program, events=(*program.events, "sample"))
    with pytest.raises(ValueError, match="ambiguous Statix input"):
        _dispatch(collision, _sample(0, 1, 0.5, True), definition)


@pytest.mark.parametrize("value", [1.5, 2])
@pytest.mark.parametrize("collision", [True, False])
def test_context_signal_collision_uses_source_field_type(
    value: float | int,
    collision: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sysmlc.errors import UnsupportedConstructError

    from sysmlc_models._validation import statix

    context_type = "Sample" if collision else "Auxiliary"
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    model = model_dir / "collision.sysml"
    model.write_text(f"""package Probe {{
        private import ScalarValues::*;
        package Alpha {{ item def Sample {{ attribute count : Integer; }} }}
        package Beta {{
            attribute def {context_type} {{ attribute count : Real = 0.0; }}
        }}
        state def Machine {{
            attribute unrelated : Beta::{context_type};
            attribute count : Integer := 0;
            entry; then waiting;
            state waiting;
            state received;
            transition first waiting accept sample : Alpha::Sample
                if sample.count > 1 then received;
        }}
    }}
    """)
    subprocess.run(
        ["syside", "check", str(model)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )

    def locate_model(name: str) -> Path:
        return model_dir

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail(
            "incompatible source payload reached native project emission"
        )

    monkeypatch.setattr("sysmlc_models._validation.model_path", locate_model)
    scenario = Scenario(
        "context-signal-collision",
        "local",
        "Probe::Machine",
        1,
        (Entry(0, "waiting"), Entry(1, "received")),
        inputs=(Input(1, "Sample", (("count", value),)),),
    )
    if collision or type(value) is float:
        monkeypatch.setattr(statix.StatixBackend, "write", forbidden)
        message = (
            "not representable as int32_t"
            if type(value) is float
            else "payload ABI mismatch"
        )
        with pytest.raises((ValueError, UnsupportedConstructError)) as error:
            validate_scenario(scenario, "statix", tmp_path / "run")
        if isinstance(error.value, UnsupportedConstructError):
            # A compatible builder can reject the ownership collision before
            # returning any ABI for the host to validate.
            assert collision
            assert all(
                name in str(error.value)
                for name in (
                    "Probe::Alpha::Sample",
                    "Probe::Beta::Sample",
                    "probe_machine_sample_t",
                    "rename",
                )
            )
        else:
            assert message in str(error.value)
    else:
        validate_scenario(scenario, "statix", tmp_path / "run")


@pytest.mark.usefixtures("local_model")
@pytest.mark.parametrize(
    "signal", ["Alarm", "TypedHost::Alpha::Alarm", "TypedHost::Beta::Alarm"]
)
def test_same_short_name_signals_are_rejected_before_compilation(
    signal: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sysmlc_models._validation import statix

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("ambiguous host input reached Statix compilation")

    monkeypatch.setattr(statix, "build_statix", forbidden)
    scenario = Scenario(
        "ambiguous-input",
        "local",
        "TypedHost::AmbiguousMachine",
        100,
        (Entry(0, "waiting"), Entry(100, "alpha")),
        inputs=(Input(100, signal, (("code", 1),)),),
    )
    with pytest.raises(ValueError, match="ambiguous"):
        validate_scenario(scenario, "statix", tmp_path)


@pytest.mark.usefixtures("local_model")
def test_native_payload_error_is_not_a_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sysmlc_models._validation import statix
    from sysmlc_models._validation.statix_host import source

    def oversized(
        program: CProgram,
        scenario: Scenario,
        signals: Mapping[str, syside.Definition],
    ) -> tuple[str, list[int]]:
        text, times = source(program, scenario, signals)
        assert "sizeof(payload));" in text
        return text.replace(
            "sizeof(payload));", "SC_EVENT_PAYLOAD_SIZE + 1u);"
        ), times

    monkeypatch.setattr(statix, "source", oversized)
    scenario = Scenario(
        "bad-native-payload",
        "local",
        "TypedHost::Machine",
        103,
        (Entry(0, "waiting"), Entry(103, "received")),
        inputs=(_sample(103, 1, 0.5, True),),
    )
    with pytest.raises(AssertionError, match="SC_STATUS_INVALID_ARGUMENT"):
        validate_scenario(scenario, "statix", tmp_path)


def test_wrong_charging_value_cannot_pass(tmp_path: Path) -> None:
    from sysmlc_models._validation.statix import run

    original = next(
        s for s in SCENARIOS if s.name == "charging-session-thermal-detour"
    )
    wrong = replace(
        original,
        inputs=tuple(
            replace(event, fields=(("code", 7),))
            if event.signal == "AuthResult"
            else event
            for event in original.inputs
        ),
    )
    observed = run(wrong, tmp_path)
    assert observed.failure is None
    assert observed.attributes == (("sessions", 0),)
    assert observed.entries[-1] == Entry(3600, "faulted")
    assert not any(e.state == "rampUp" for e in observed.entries)
    with pytest.raises(AssertionError, match="expected states"):
        assert_result(original, observed)
