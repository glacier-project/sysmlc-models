"""Observe composed Statix systems through their native state-entry hook."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from sysmlc.backends.base import OutputOptions
from sysmlc.semantics.statemachine.driver import StateMachineDriver
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc_statix.backend import StatixBackend
from sysmlc_statix.serialize import emit_project_files

from sysmlc_models._validation import _LeafPaths, command, load
from sysmlc_models.catalog import model_file
from sysmlc_models.validation import Entry, Result

if TYPE_CHECKING:
    from pathlib import Path

    from sysmlc_statix.program import CSystemProgram

    from sysmlc_models.validation import Scenario


def run_part(scenario: Scenario, work_dir: Path) -> Result:
    """Build and observe a model's built-in part-system testbench.

    Clock updates are absolute milliseconds, including the horizon. Each
    native system step ticks the parts and drains routed deliveries. The
    observer identifies instances by their runtime addresses, including
    entries during initialization and repeated uses of one behavior type.
    For a scenario with external support, the C source sits beside the
    Python file and its target-specific header sits in the statix directory.

    Args:
        scenario: The model execution contract to verify.
        work_dir: Directory containing the generated project.

    Returns:
        Qualified leaf/completion entries in native execution order.

    Raises:
        ValueError: If model loading or system construction fails.
        AssertionError: If compilation, execution or observation fails.
        OSError: If a support file is missing or a native tool cannot launch.
        subprocess.TimeoutExpired: If a command exceeds its safety limit.
    """
    model, _ = load(scenario)
    backend = StatixBackend()
    external: list[ForeignArtifact] = []
    if scenario.support is not None:
        source = model_file(scenario.support).with_suffix(".c")
        header = source.parent / "statix" / f"{source.stem}.h"
        external = [
            ForeignArtifact(source, "c"),
            ForeignArtifact(header, "c_h"),
        ]
    project = backend.build_part(
        model, scenario.element, external=external, strict_extern=True
    )
    system = project.system
    assert system is not None, "part builder returned no system"
    paths: set[str] = set()
    known: set[str] = set()
    for instance in system.instances:
        observer = _LeafPaths()
        StateMachineDriver(model).run(
            instance.program.qualified_name, observer, materialize_values=False
        )
        paths.update(
            f"{instance.usage_name}::{path}" for path in observer.paths
        )
        known.update(
            f"{instance.usage_name}::{state.name}"
            for state in instance.program.states
        )
    backend.write(project, OutputOptions(output_dir=work_dir))
    headers = tuple(
        name.removeprefix("include/gen/")
        for name in emit_project_files(project)
        if name.startswith("include/gen/") and name.endswith(".h")
    )
    (work_dir / "scenario_runner.c").write_text(_host_source(system, headers))
    with (work_dir / "CMakeLists.txt").open("a") as output:
        output.write(
            "\ntarget_compile_definitions(statix_statecharts PUBLIC\n"
            "  SC_TRACE_ENTRY_HOOK=scenario_enter\n"
            "  SC_TRACE_MASK_DEFAULT=SC_TRACE_MASK_ENTER)\n"
            "add_executable(scenario_runner scenario_runner.c)\n"
            "target_link_libraries(scenario_runner statix_statecharts)\n"
        )
    build = work_dir / "build"
    command(["cmake", "-S", str(work_dir), "-B", str(build)], work_dir)
    command(
        ["cmake", "--build", str(build), "--target", "scenario_runner"],
        work_dir,
    )
    times = sorted(
        time
        for time in {scenario.horizon_ms, *scenario.ticks_ms}
        if time <= scenario.horizon_ms
    )
    output = command(
        [str(build / "scenario_runner"), *(str(time) for time in times)],
        work_dir,
    )
    (work_dir / "scenario.log").write_text(output)
    return _decode(output, [0, *times], paths, known)


def _decode(
    output: str, times: list[int], paths: set[str], known: set[str]
) -> Result:
    """Require one successful status per clock update and known state entries."""
    entries: list[Entry] = []
    statuses = 0
    for line in output.splitlines():
        entry = re.fullmatch(r"entry (\d+) (\S+)", line)
        status = re.fullmatch(r"status (\d+) (\S+)", line)
        if entry is not None:
            assert statuses < len(times), "entry after final status"
            assert int(entry[1]) == times[statuses], line
            assert entry[2] in known, f"unknown instance/state: {line}"
            if entry[2] in paths:
                entries.append(Entry(int(entry[1]), entry[2]))
        elif status is not None:
            assert statuses < len(times), "unexpected system status"
            assert int(status[1]) == times[statuses], line
            assert status[2] in {"SC_STATUS_OK", "SC_STATUS_NO_TRANSITION"}, (
                line
            )
            statuses += 1
    assert statuses == len(times), "missing system status"
    return Result(tuple(entries))


def _host_source(system: CSystemProgram, headers: tuple[str, ...]) -> str:
    """Render a host that observes entries and stops at the first failed step."""
    includes = "\n".join(f'#include "{header}"' for header in headers)
    identities = "\n".join(
        f"    if (runtime == &observed_system.{instance.usage_name}.runtime) "
        f"usage = {json.dumps(instance.usage_name)};"
        for instance in system.instances
    )
    return f"""{includes}
#include "sc/sc_trace_entry.h"
#include <stdio.h>
#include <stdlib.h>

#if SC_TICKS_PER_SECOND != 1000u
#error "Scenario clocks require millisecond ticks"
#endif

static {system.prefix}_t observed_system;
static sc_time_t now;

void scenario_enter(const sc_runtime_t *runtime, const char *state)
{{
    const char *usage = NULL;
{identities}
    if (usage == NULL) {{
        (void)fprintf(stderr, "unknown runtime in entry observer\\n");
        exit(1);
    }}
    (void)printf("entry %lu %s::%s\\n", (unsigned long)now, usage, state);
}}

static int report(sc_status_t status)
{{
    (void)printf("status %lu %s\\n", (unsigned long)now, sc_status_str(status));
    return (status == SC_STATUS_OK || status == SC_STATUS_NO_TRANSITION) ? 0 : 1;
}}

int main(int argc, char **argv)
{{
    int i;
    if (report({system.prefix}_init(&observed_system))) return 1;
    for (i = 1; i < argc; ++i) {{
        now = (sc_time_t)strtoul(argv[i], NULL, 10);
        if (report({system.prefix}_step(&observed_system, now))) return 1;
    }}
    return 0;
}}
"""
