from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from sysmlc_models.catalog import model_path
from sysmlc_models.scenarios import SCENARIOS
from sysmlc_models.validation import (
    ConstraintViolation,
    Input,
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


def _variant(
    name: str,
    directory: Path,
    monkeypatch: pytest.MonkeyPatch,
    *edits: tuple[str, str],
) -> Scenario:
    scenario = next(s for s in SCENARIOS if s.name == name)
    (original,) = model_path(scenario.model).glob("*.sysml")
    text = original.read_text()
    for before, after in edits:
        assert text.count(before) == 1
        text = text.replace(before, after)
    directory.mkdir()
    (directory / original.name).write_text(text)
    monkeypatch.setattr(
        "sysmlc_models._validation.model_path", lambda _: directory
    )
    return scenario


@pytest.mark.parametrize("selection", ["cola", "water"])
def test_vending_host_observes_chosen_product(
    selection: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Both products give the same four entries and one unit of change. This
    # supplemental assertion observes chosen after the purchase. Deliberately
    # give cola a different literal name from its external string value.
    original = _variant(
        "vending-pay-and-select",
        tmp_path / "model",
        monkeypatch,
        ('enum cola = "cola";', 'enum colaCan = "cola";'),
        (
            "entry send new Selection(Product::cola)",
            "entry send new Selection(Product::colaCan)",
        ),
        (
            "assert constraint creditNonNegative",
            "assert constraint selectedCola { credit != 1 or chosen == Product::colaCan }\n"
            "        assert constraint creditNonNegative",
        ),
    )
    scenario = replace(
        original,
        inputs=(
            *original.inputs[:2],
            Input(300, "Selection", (("product", selection),)),
        ),
        attributes=(("credit", 1),),
        failure=None
        if selection == "cola"
        else ConstraintViolation("selectedCola", original.element),
    )
    result = validate_scenario(scenario, "statix", tmp_path / "run")
    if selection == "water":
        with pytest.raises(AssertionError, match="unexpected runtime failure"):
            assert_result(original, result)


@pytest.mark.parametrize("selection", ["cola", "water"])
def test_vending_tester_reads_product_and_change_in_reply(
    selection: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = _variant(
        "vending-machine-testbench",
        tmp_path / "model",
        monkeypatch,
        (
            "entry send new Selection(Product::cola)",
            f"entry send new Selection(Product::{selection})",
        ),
        (
            "accept Dispensed via commPort then done",
            "accept reply : Dispensed via commPort "
            "if reply.product == Product::cola and reply.change == 1 then done",
        ),
    )
    if selection == "water":
        with pytest.raises(AssertionError) as error:
            validate_scenario(scenario, "statix", tmp_path / "run")
        trace = str(error.value)
        assert "entry 5300 tb::fail" in trace
        assert "status 5300 SC_STATUS_CONSTRAINT_VIOLATED" in trace
    else:
        result = validate_scenario(scenario, "statix", tmp_path / "run")
        assert result.entries[-1].state == "tb::done"
        assert result.entries[-1].time_ms == 300


def test_charging_tester_denied_twice_cannot_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = _variant(
        "charging-station-testbench",
        tmp_path / "model",
        monkeypatch,
        ("send new AuthResult(1)", "send new AuthResult(7)"),
    )
    with pytest.raises(AssertionError) as error:
        validate_scenario(scenario, "statix", tmp_path / "run")
    trace = str(error.value)
    assert "entry 1600 plant::authRetry" in trace
    assert "entry 3600 plant::faulted" in trace
    assert "plant::rampUp" not in trace
    assert "entry 31600 tb::fail" in trace
    assert "status 31600 SC_STATUS_CONSTRAINT_VIOLATED" in trace


@pytest.mark.parametrize("value", [0, True, 1.0, "missing", "Product::cola"])
def test_host_rejects_nonmember_enum_values(
    value: str | int | float, tmp_path: Path
) -> None:
    original = next(s for s in SCENARIOS if s.name == "vending-pay-and-select")
    scenario = replace(
        original, inputs=(Input(0, "Selection", (("product", value),)),)
    )
    with pytest.raises(
        ValueError, match="one member of VendingMachine::Product"
    ):
        validate_scenario(scenario, "statix", tmp_path)


def test_host_rejects_ambiguous_enum_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = _variant(
        "vending-pay-and-select",
        tmp_path / "model",
        monkeypatch,
        ('enum water = "water";', 'enum water = "cola";'),
    )
    with pytest.raises(
        ValueError, match="one member of VendingMachine::Product"
    ):
        validate_scenario(scenario, "statix", tmp_path / "run")


@pytest.mark.parametrize("wrong_owner", ["signal", "enum"])
def test_host_requires_exact_emitted_owner(wrong_owner: str) -> None:
    from sysmlc.semantics.statemachine.signals import SignalCatalog
    from sysmlc_statix.builder import build_statix

    from sysmlc_models._validation import load
    from sysmlc_models._validation.statix_host import _dispatch

    scenario = next(s for s in SCENARIOS if s.name == "vending-pay-and-select")
    model, _ = load(scenario)
    program = build_statix(model, scenario.element)
    event = scenario.inputs[-1]
    signal = SignalCatalog(model, [scenario.element]).definition_for(
        event.signal
    )
    if wrong_owner == "signal":
        structs = tuple(
            replace(s, source_qn="Other::Selection")
            if s.source_qn == str(signal.qualified_name)
            else s
            for s in program.context.structs
        )
        program = replace(
            program, context=replace(program.context, structs=structs)
        )
        message = "emitted payload schema for VendingMachine::Selection"
    else:
        (enum,) = program.enums
        program = replace(
            program, enums=(replace(enum, source_qn="Other::Product"),)
        )
        message = "emitted Statix enum for VendingMachine::Product"
    with pytest.raises(ValueError, match=message):
        _dispatch(program, event, signal)
