from __future__ import annotations

import os

import pytest

from sysmlc_models.sm_examples import SM_EXAMPLES, SmExample
from sysmlc_models.validation import validate_quake_initialization


@pytest.mark.integration
@pytest.mark.parametrize("example", SM_EXAMPLES, ids=lambda e: e.dir_name)
def test_quake_initialization(example: SmExample) -> None:
    if os.environ.get("SYSMLC_VALIDATION_BACKEND") != "quake":
        pytest.skip("the initialization sweep uses Quake's interpreter")
    if example.dir_name != "sm08-nested-composite":
        validate_quake_initialization(f"sm-examples/{example.dir_name}")
        return

    from sysmlc.sysml.loading import load_model
    from sysmlc.sysml.queries import state_definitions
    from sysmlc_quake.runner import run_state_def

    model = load_model(example.model_dir)
    for state in state_definitions(model):
        name = str(state.qualified_name)
        # Quake tests the conflicting deep-entry rejection for this fixture.
        if name != "SM08::MachineCrossIn":
            assert not run_state_def(model, name, until=0).hit_step_cap, name
