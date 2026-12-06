"""Execute scenario contracts with Quake's generated Sismic statecharts."""

from __future__ import annotations

import importlib.util
import sys
from typing import TYPE_CHECKING

from sismic.clock import SimulatedClock
from sismic.exceptions import InvariantError
from sismic.model import Event
from sysmlc.errors import UnsupportedConstructError
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model
from sysmlc.sysml.queries import state_definitions
from sysmlc_quake import payload_event
from sysmlc_quake.builder import build_statechart_artifact
from sysmlc_quake.coordinator import StopReason, run_to_quiescence
from sysmlc_quake.runner import run_part_system
from sysmlc_quake.runtime import Interpreter

from sysmlc_models._validation import constraint_violation, load
from sysmlc_models.catalog import model_file, model_path
from sysmlc_models.validation import Entry, Result

if TYPE_CHECKING:
    from pathlib import Path

    from sismic.model import MetaEvent

    from sysmlc_models.validation import Scenario


def run(scenario: Scenario, work_dir: Path) -> Result:
    """Execute a scenario through its inclusive logical-time horizon.

    Args:
        scenario: The model execution contract to verify.
        work_dir: Directory containing the generated project.

    Returns:
        Leaf/completion entries and requested final context values.

    Raises:
        ValueError: If the model or configuration cannot be loaded.
        sismic.exceptions.SismicError: If execution violates the target policy.
        AssertionError: If execution exhausts the macrostep safety limit.
    """
    model, paths = load(scenario)
    if scenario.kind == "part":
        external = (
            [ForeignArtifact(model_file(scenario.support), "python")]
            if scenario.support is not None
            else []
        )
        stem = external[0].path.stem if external else None
        previous = sys.modules.get(stem) if stem is not None else None

        def load_external() -> None:
            for artifact in external:
                spec = importlib.util.spec_from_file_location(
                    artifact.path.stem, artifact.path
                )
                assert spec is not None and spec.loader is not None
                module = importlib.util.module_from_spec(spec)
                sys.modules[artifact.path.stem] = module
                spec.loader.exec_module(module)

        try:
            report = run_part_system(
                model,
                scenario.element,
                until=scenario.horizon_ms / 1000,
                max_steps=100000,
                external=external,
                load_external=load_external,
            )
        finally:
            if stem is not None:
                if previous is None:
                    sys.modules.pop(stem, None)
                else:
                    sys.modules[stem] = previous
        assert not report.hit_step_cap, report.render()
        part_entries = tuple(
            Entry(round(step.step.time * 1000), f"{step.instance}::{state}")
            for step in report.trace
            for state in step.step.entered_states
        )
        return Result(part_entries)
    artifact = build_statechart_artifact(model, scenario.element)
    if artifact.types_module is not None:
        artifact.types_module.install()
    clock = SimulatedClock()
    interpreter = Interpreter(artifact.statechart, clock=clock)
    times = sorted({0, scenario.horizon_ms, *scenario.ticks_ms})
    entries: list[Entry] = []

    def observe(event: MetaEvent) -> None:
        if event.name == "state entered" and event.state in paths:
            entries.append(Entry(round(clock.time * 1000), event.state))

    interpreter.attach(observe)
    failure = None
    try:
        for event in scenario.inputs:
            payload = payload_event(
                artifact.resolve_external(event.signal), dict(event.fields)
            )
            interpreter.queue(
                Event(payload.name, delay=event.time_ms / 1000, **payload.data)
            )
        for time_ms in times:
            if time_ms > scenario.horizon_ms:
                break
            _, reason = run_to_quiescence(
                {"machine": interpreter},
                clock,
                until=time_ms / 1000,
                max_steps=1000,
            )
            assert reason != StopReason.STEP_CAP, (
                "scenario exhausted its macrostep limit"
            )
            if reason == StopReason.FINAL:
                break
            # The scheduler can reach a tick without evaluating its guards.
            if reason == StopReason.TIME_BOUND or clock.time < time_ms / 1000:
                clock.time = time_ms / 1000
                steps = interpreter.execute(max_steps=1000)
                assert len(steps) < 1000, (
                    "scenario exhausted its macrostep limit"
                )
    except InvariantError as error:
        matching = tuple(
            invariant
            for invariant in artifact.invariants
            if invariant.state == getattr(error.obj, "name", None)
            and invariant.condition == error.condition
        )
        assert len(matching) == 1, f"unidentified constraint violation: {error}"
        invariant = matching[0]
        failure = constraint_violation(
            scenario.element,
            invariant.scope,
            invariant.name,
            invariant.check_id,
        )
    attributes = tuple(
        (name, interpreter.context[name]) for name, _ in scenario.attributes
    )
    return Result(tuple(entries), attributes, failure)


def check_initialization(model_name: str) -> None:
    """Verify startup for accepted machines and the SM08 build diagnostic.

    Args:
        model_name: Bundled catalog path of one model directory.

    Raises:
        ValueError: If the sources or state semantics are invalid.
        sismic.exceptions.SismicError: If generated expressions cannot run.
        AssertionError: If SM08 accepts the conflicting deep entry, reports
            a different diagnostic, or startup exhausts the macrostep limit.
    """
    directory = model_path(model_name)
    model = load_model(directory)
    names = [str(state.qualified_name) for state in state_definitions(model)]
    if directory == model_path("sm-examples/sm08-nested-composite"):
        rejected = "SM08::MachineCrossIn"
        names.remove(rejected)
        try:
            build_statechart_artifact(model, rejected)
        except UnsupportedConstructError as error:
            assert str(error) == (
                "transition 'idle' -> 'running::hot' enters a composite "
                "state from outside (deep entry): 'running' declares initial "
                "child 'warming', but the target requires child 'hot'."
            ), str(error)
        else:
            raise AssertionError(f"{rejected}: expected a deep-entry rejection")
    for name in names:
        artifact = build_statechart_artifact(model, name)
        if artifact.types_module is not None:
            artifact.types_module.install()
        steps = Interpreter(artifact.statechart).execute(max_steps=1000)
        assert len(steps) < 1000, f"{name}: startup exceeded the step limit"
