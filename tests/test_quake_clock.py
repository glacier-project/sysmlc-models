from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from sysmlc_models.scenarios import SCENARIOS
from sysmlc_models.validation import Entry, Input, Scenario, validate_scenario

if TYPE_CHECKING:
    from pathlib import Path

    from sismic.model import Statechart

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("SYSMLC_VALIDATION_BACKEND") != "quake",
        reason="Quake adapter checks require the Quake validation extra",
    ),
]


def _scenario(name: str) -> Scenario:
    return next(s for s in SCENARIOS if s.name == name)


@pytest.mark.parametrize("horizon", [4999, 5000, 5001])
def test_timer_horizon_is_inclusive_without_manual_ticks(
    horizon: int, tmp_path: Path
) -> None:
    original = _scenario("after-deadline")
    scenario = replace(
        original,
        horizon_ms=horizon,
        ticks_ms=(),
        entries=tuple(e for e in original.entries if e.time_ms <= horizon),
    )
    validate_scenario(scenario, "quake", tmp_path)


@pytest.mark.parametrize(
    "horizon",
    [
        5099,
        pytest.param(
            5100,
            marks=pytest.mark.xfail(
                strict=True,
                reason="Quake schedules 4.7 + 0.4 above the 5.1 s horizon",
            ),
        ),
        5101,
    ],
)
def test_chained_timer_horizon(horizon: int, tmp_path: Path) -> None:
    original = _scenario("level-crossing-passage")
    scenario = replace(
        original,
        horizon_ms=horizon,
        entries=tuple(e for e in original.entries if e.time_ms <= horizon),
    )
    validate_scenario(scenario, "quake", tmp_path)


@pytest.mark.parametrize(
    ("stop_ms", "elapsed"), [(1099, 0), (1100, 1), (1101, 1)]
)
def test_input_before_at_and_after_timer(
    stop_ms: int, elapsed: int, tmp_path: Path
) -> None:
    # The timer is declared before StopCmd and wins their genuine tie.
    # StopCmd cannot target the fresh running activation after self-reentry.
    entries = (Entry(0, "stopped"), Entry(100, "running"))
    if elapsed:
        entries += (Entry(1100, "running"),)
    scenario = replace(
        _scenario("stopwatch-start-stop"),
        horizon_ms=1200,
        ticks_ms=(),
        inputs=(Input(100, "StartCmd"), Input(stop_ms, "StopCmd")),
        entries=entries
        + (() if stop_ms == 1100 else (Entry(stop_ms, "stopped"),)),
        attributes=(("elapsed", elapsed),),
    )
    validate_scenario(scenario, "quake", tmp_path)


@pytest.mark.parametrize("reverse", [False, True])
def test_equal_time_inputs_keep_declaration_order(
    reverse: bool, tmp_path: Path
) -> None:
    inputs = (Input(100, "StartCmd"), Input(100, "StopCmd"))
    scenario = replace(
        _scenario("stopwatch-start-stop"),
        horizon_ms=200,
        ticks_ms=(),
        inputs=tuple(reversed(inputs)) if reverse else inputs,
        entries=(Entry(0, "stopped"), Entry(100, "running"))
        + (() if reverse else (Entry(100, "stopped"),)),
        attributes=(("elapsed", 0),),
    )
    validate_scenario(scenario, "quake", tmp_path)


def _install_chart(monkeypatch: pytest.MonkeyPatch, chart: Statechart) -> None:
    from sysmlc_quake.artifacts import QuakeStatechartArtifact

    from sysmlc_models._validation import quake

    def load(scenario: Scenario) -> tuple[None, set[str]]:
        return None, {"idle", "observed"}

    def build(model: object, element: str) -> QuakeStatechartArtifact:
        return QuakeStatechartArtifact(
            chart, external_names={"Payload": "payload"}
        )

    monkeypatch.setattr(quake, "load", load)
    monkeypatch.setattr(quake, "build_statechart_artifact", build)


@pytest.mark.parametrize("future_event", [False, True])
@pytest.mark.parametrize("tick", [250, 1000])
def test_explicit_ticks_and_horizon_observe_clock_guards(
    future_event: bool,
    tick: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from sismic.model import BasicState, CompoundState, Statechart, Transition
    from sysmlc_quake.runtime_metadata import runtime_preamble

    chart = Statechart("clock observation", preamble=runtime_preamble())
    chart.add_state(CompoundState("root", initial="idle"), None)
    chart.add_state(
        BasicState(
            "idle", on_entry="send('later', delay=2)" if future_event else None
        ),
        "root",
    )
    chart.add_state(BasicState("observed", on_entry="sampled = time"), "root")
    chart.add_transition(Transition("idle", "observed", guard="time >= 0.25"))
    _install_chart(monkeypatch, chart)
    scenario = Scenario(
        "clock-observation",
        "synthetic",
        "root",
        1000,
        (Entry(0, "idle"), Entry(tick, "observed")),
        ticks_ms=(tick,),
        attributes=(("sampled", tick / 1000),),
    )
    validate_scenario(scenario, "quake", tmp_path)


def test_delayed_payload_keeps_reserved_field_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sismic.model import BasicState, CompoundState, Statechart, Transition
    from sysmlc_quake.codegen import PAYLOAD_DATA_KEY
    from sysmlc_quake.runtime_metadata import runtime_preamble

    chart = Statechart("payload envelope", preamble=runtime_preamble())
    chart.add_state(CompoundState("root", initial="idle"), None)
    chart.add_state(BasicState("idle"), "root")
    chart.add_state(BasicState("observed"), "root")
    chart.add_transition(
        Transition(
            "idle",
            "observed",
            event="payload",
            action="\n".join(
                f"captured_{field} = event.{PAYLOAD_DATA_KEY}.{field}"
                for field in ("name", "delay", "data")
            ),
        )
    )
    _install_chart(monkeypatch, chart)
    fields = (("name", "model-name"), ("delay", 99), ("data", 42))
    scenario = Scenario(
        "payload-envelope",
        "synthetic",
        "root",
        1000,
        (Entry(0, "idle"), Entry(1000, "observed")),
        inputs=(Input(1000, "Payload", fields),),
        attributes=tuple((f"captured_{name}", value) for name, value in fields),
    )
    validate_scenario(scenario, "quake", tmp_path)


@pytest.mark.parametrize("kind", ["immediate", "timed", "observation"])
def test_macrostep_cap_rejects_nonterminating_execution(
    kind: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sismic.model import BasicState, CompoundState, Statechart, Transition
    from sysmlc_quake.runtime_metadata import runtime_preamble

    chart = Statechart("unbounded loop", preamble=runtime_preamble())
    chart.add_state(CompoundState("root", initial="idle"), None)
    chart.add_state(
        BasicState(
            "idle",
            on_entry="send('again', delay=0.001)" if kind == "timed" else None,
        ),
        "root",
    )
    chart.add_transition(
        Transition(
            "idle",
            "idle",
            event="again" if kind == "timed" else None,
            guard="time >= 0.25" if kind == "observation" else None,
        )
    )
    _install_chart(monkeypatch, chart)
    scenario = Scenario("loop", "synthetic", "root", 2000, (Entry(0, "idle"),))
    with pytest.raises(AssertionError, match="macrostep limit"):
        validate_scenario(scenario, "quake", tmp_path)


@pytest.mark.parametrize(
    ("delay", "horizon", "fires"),
    [(5.1000000000000005, 5100, False), (0.00025, 1, True)],
)
def test_scheduler_preserves_later_and_submillisecond_deadlines(
    delay: float,
    horizon: int,
    fires: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from sismic.model import BasicState, CompoundState, Statechart, Transition
    from sysmlc_quake.runtime_metadata import runtime_preamble

    chart = Statechart(
        "precise deadline", preamble=runtime_preamble() + "\n" + "sampled = -1"
    )
    chart.add_state(CompoundState("root", initial="idle"), None)
    chart.add_state(
        BasicState("idle", on_entry=f"send('due', delay={delay!r})"), "root"
    )
    chart.add_state(BasicState("observed", on_entry="sampled = time"), "root")
    chart.add_transition(Transition("idle", "observed", event="due"))
    _install_chart(monkeypatch, chart)
    scenario = Scenario(
        "precise-deadline",
        "synthetic",
        "root",
        horizon,
        (Entry(0, "idle"),)
        + ((Entry(round(delay * 1000), "observed"),) if fires else ()),
        attributes=(("sampled", delay if fires else -1),),
    )
    validate_scenario(scenario, "quake", tmp_path)
