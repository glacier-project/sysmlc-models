from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from sysmlc_models.catalog import model_file
from sysmlc_models.scenarios import SCENARIOS
from sysmlc_models.validation import (
    Entry,
    Scenario,
    assert_result,
    validate_scenario,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("SYSMLC_VALIDATION_BACKEND") != "statix",
        reason="Statix adapter checks require the Statix validation extra",
    ),
]


_REPEATED = """package Observer {
    private import ScalarValues::*;
    private import SI::*;
    item def Ping;
    state def Receiver {
        port comm;
        entry; then idle;
        state idle;
        state running;
        transition first idle accept Ping via comm then running;
        transition first running accept after 0.1 [s] then done;
    }
    state def Sender {
        port left;
        port right;
        entry; then ready;
        state ready { entry send new Ping() via left; }
        state finished;
        transition first ready accept after 0.2 [s]
            do send new Ping() via right then finished;
    }
    part def Source {
        port left;
        port right;
        exhibit state : Sender;
    }
    part def Target { port comm; exhibit state : Receiver; }
    part testSystem {
        part source : Source;
        part alpha : Target;
        part second : Target;
        interface source.left to alpha.comm;
        interface source.right to second.comm;
    }
}
"""


@pytest.fixture
def repeated_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "model"
    directory.mkdir()
    model = directory / "repeated.sysml"
    model.write_text(_REPEATED)
    subprocess.run(
        ["syside", "check", str(model)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )

    def locate_model(name: str) -> Path:
        return directory

    monkeypatch.setattr("sysmlc_models._validation.model_path", locate_model)
    return model


def _repeated(horizon: int = 300) -> Scenario:
    entries = (
        Entry(0, "source::ready"),
        Entry(0, "alpha::idle"),
        Entry(0, "second::idle"),
        Entry(0, "alpha::running"),
        Entry(100, "alpha::done"),
        Entry(200, "source::finished"),
        Entry(200, "second::running"),
        Entry(300, "second::done"),
    )
    return Scenario(
        "repeated",
        "temporary",
        "Observer::testSystem",
        horizon,
        tuple(entry for entry in entries if entry.time_ms <= horizon),
        ticks_ms=(100, 200, 300, 400),
        kind="part",
    )


def test_nested_default_is_observed_in_each_part(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "parts.sysml").write_text(
        """
        package P {
            state def M {
                entry; then group;
                state group { state zulu; state alpha; }
            }
            part def A { exhibit state : M; }
            part sys { part a : A; part b : A; }
        }
        """
    )
    scenario = Scenario(
        "nested-default",
        str(model),
        "P::sys",
        0,
        (Entry(0, "a::group::zulu"), Entry(0, "b::group::zulu")),
        kind="part",
    )
    validate_scenario(scenario, "statix", tmp_path / "run")


@pytest.mark.parametrize("horizon", [99, 100, 101, 299, 300, 301])
def test_repeated_types_init_routing_and_timer_cutoffs(
    repeated_model: Path, horizon: int, tmp_path: Path
) -> None:
    result = validate_scenario(_repeated(horizon), "statix", tmp_path / "run")
    # Idle is transient for the first receiver during system initialization.
    assert Entry(0, "alpha::idle") in result.entries
    assert Entry(0, "alpha::running") in result.entries
    wrong = replace(
        result,
        entries=tuple(
            replace(entry, state=entry.state.replace("second::", "alpha::"))
            for entry in result.entries
        ),
    )
    with pytest.raises(AssertionError, match="expected entries"):
        assert_result(_repeated(horizon), wrong)


def test_part_late_tick_starts_next_duration_at_posted_time(
    repeated_model: Path, tmp_path: Path
) -> None:
    scenario = replace(
        _repeated(301),
        ticks_ms=(101, 203, 302, 303),
        entries=(
            *_repeated().entries[:4],
            Entry(101, "alpha::done"),
            Entry(203, "source::finished"),
            Entry(203, "second::running"),
        ),
    )
    validate_scenario(scenario, "statix", tmp_path / "run")


@pytest.mark.parametrize("when", ["ready", "finished"])
def test_part_constraint_failure_is_not_reported_as_success(
    repeated_model: Path, when: str, tmp_path: Path
) -> None:
    source = repeated_model.read_text().replace(
        "state def Sender {",
        "state def Sender {\n"
        "attribute healthy : Boolean := true;\n"
        "assert constraint checkHealth { healthy }",
    )
    source = source.replace(
        "entry send new Ping() via left;"
        if when == "ready"
        else "state finished;",
        "entry assign healthy := false;"
        if when == "ready"
        else "state finished { entry assign healthy := false; }",
    )
    repeated_model.write_text(source)
    subprocess.run(
        ["syside", "check", str(repeated_model)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    with pytest.raises(AssertionError, match="SC_STATUS_CONSTRAINT_VIOLATED"):
        validate_scenario(_repeated(), "statix", tmp_path / "run")


def test_showcase_missing_testbench_completion_fails(tmp_path: Path) -> None:
    original = next(s for s in SCENARIOS if s.name == "stopwatch-testbench")
    with pytest.raises(AssertionError, match="missing milestone"):
        validate_scenario(
            replace(original, horizon_ms=3499), "statix", tmp_path
        )


def test_furuta_requires_bound_physics(tmp_path: Path) -> None:
    from sysmlc.errors import UnsupportedConstructError

    original = next(s for s in SCENARIOS if s.name == "furuta-closed-loop")
    with pytest.raises(UnsupportedConstructError, match="no backing external"):
        validate_scenario(replace(original, support=None), "statix", tmp_path)


def test_furuta_monitor_detects_loss_during_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = next(s for s in SCENARIOS if s.name == "furuta-closed-loop")
    assert original.support is not None
    physics = model_file(original.support)
    source = physics.with_suffix(".c")
    # Disturb the applied torque only after the stabilizer takes control.
    law = "return -1.0 * (th * SI1"
    text = source.read_text()
    assert text.count(law) == 1
    (tmp_path / source.name).write_text(
        text.replace(law, "return 10.0 - (th * SI1")
    )
    shutil.copytree(physics.parent / "statix", tmp_path / "statix")
    monkeypatch.setattr(
        "sysmlc_models._validation.statix_parts.model_file",
        lambda _: tmp_path / physics.name,
    )
    with pytest.raises(AssertionError) as error:
        validate_scenario(original, "statix", tmp_path / "run")
    trace = str(error.value)
    holding = re.search(r"^entry (\d+) mon::holding$", trace, re.MULTILINE)
    failed = re.search(r"^entry (\d+) mon::fail$", trace, re.MULTILINE)
    assert holding and failed
    assert 0 < int(failed[1]) - int(holding[1]) < 5000
    assert f"entry {failed[1]} ctrl::swingUp" in trace
    assert f"status {failed[1]} SC_STATUS_CONSTRAINT_VIOLATED" in trace


@pytest.mark.parametrize(
    "output",
    [
        "entry 0 alpha::idle\n",
        "entry 1 alpha::idle\nstatus 0 SC_STATUS_OK\n",
        "entry 0 third::idle\nstatus 0 SC_STATUS_OK\n",
        "status 0 SC_STATUS_STEP_LIMIT\n",
        "status 0 SC_STATUS_SYSTEM_QUEUE_FULL\n",
        "status 0 SC_STATUS_OK\nstatus 0 SC_STATUS_OK\n",
        "status 0 SC_STATUS_OK\nentry 0 alpha::idle\n",
    ],
)
def test_part_observer_rejects_bad_status_or_identity(output: str) -> None:
    from sysmlc_models._validation.statix_parts import _decode

    with pytest.raises(AssertionError):
        _decode(output, [0], {"alpha::idle"}, {"alpha::idle"})
