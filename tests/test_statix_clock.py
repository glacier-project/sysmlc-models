from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from sysmlc_models.scenarios import SCENARIOS
from sysmlc_models.validation import Entry, Input, Scenario, validate_scenario

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("SYSMLC_VALIDATION_BACKEND") != "statix",
        reason="Statix adapter checks require the Statix validation extra",
    ),
]


def _scenario(name: str) -> Scenario:
    return next(s for s in SCENARIOS if s.name == name)


@pytest.mark.parametrize("horizon", [4999, 5000])
def test_thermostat_horizon(horizon: int, tmp_path: Path) -> None:
    # Starting at 18 C, five one-second samples of +0.8 C reach the
    # 21.5 C guard. Keep future ticks to check the inclusive cutoff.
    samples = horizon // 1000
    scenario = replace(
        _scenario("thermostat-feedback"),
        horizon_ms=horizon,
        milestones=(),
        entries=tuple(Entry(i * 1000, "heating") for i in range(samples + 1))
        + ((Entry(5000, "idle"),) if samples == 5 else ()),
        attributes=(("temperature", 18.0 + samples * 0.8),),
    )
    validate_scenario(scenario, "statix", tmp_path)


@pytest.mark.parametrize("horizon", [5099, 5100, 5101])
def test_chained_timer_horizon(horizon: int, tmp_path: Path) -> None:
    original = _scenario("level-crossing-passage")
    scenario = replace(
        original,
        horizon_ms=horizon,
        entries=tuple(e for e in original.entries if e.time_ms <= horizon),
    )
    validate_scenario(scenario, "statix", tmp_path)


@pytest.mark.parametrize(
    ("stop_ms", "elapsed"), [(1102, 0), (1103, 1), (1104, 1)]
)
def test_off_grid_input_before_at_and_after_timer(
    stop_ms: int, elapsed: int, tmp_path: Path
) -> None:
    # The host ticks before dispatch; starting at 103 ms makes the
    # one-second timer due at 1103 ms, including when StopCmd coincides.
    entries = (Entry(0, "stopped"), Entry(103, "running"))
    if elapsed:
        entries += (Entry(1103, "running"),)
    scenario = replace(
        _scenario("stopwatch-start-stop"),
        horizon_ms=1200,
        ticks_ms=(1103, 2103),
        inputs=(
            Input(103, "StartCmd"),
            Input(stop_ms, "StopCmd"),
            Input(2200, "StartCmd"),
        ),
        entries=(*entries, Entry(stop_ms, "stopped")),
        attributes=(("elapsed", elapsed),),
    )
    validate_scenario(scenario, "statix", tmp_path)


def test_late_ticks_start_subsequent_durations_at_posted_time(
    tmp_path: Path,
) -> None:
    # Each late sample starts a fresh one-second timeout, so there is
    # no catch-up at 1103/2103 and no rounding to a sampling grid.
    scenario = replace(
        _scenario("stopwatch-start-stop"),
        horizon_ms=2300,
        ticks_ms=(1104, 2105),
        inputs=(Input(103, "StartCmd"), Input(2207, "StopCmd")),
        entries=(
            Entry(0, "stopped"),
            Entry(103, "running"),
            Entry(1104, "running"),
            Entry(2105, "running"),
            Entry(2207, "stopped"),
        ),
        attributes=(("elapsed", 2),),
    )
    validate_scenario(scenario, "statix", tmp_path)


@pytest.mark.parametrize("reverse", [False, True])
def test_equal_time_inputs_keep_declaration_order(
    reverse: bool, tmp_path: Path
) -> None:
    inputs = (Input(103, "StartCmd"), Input(103, "StopCmd"))
    scenario = replace(
        _scenario("stopwatch-start-stop"),
        horizon_ms=203,
        ticks_ms=(),
        inputs=tuple(reversed(inputs)) if reverse else inputs,
        entries=(Entry(0, "stopped"), Entry(103, "running"))
        + (() if reverse else (Entry(103, "stopped"),)),
        attributes=(("elapsed", 0),),
    )
    validate_scenario(scenario, "statix", tmp_path)
