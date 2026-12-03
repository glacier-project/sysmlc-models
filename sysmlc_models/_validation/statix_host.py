"""Render typed scenario inputs for the generated Statix dispatch API."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from sysmlc.codegen.structured import named_fields
from sysmlc_statix.builder import _c_identifier
from sysmlc_statix.serialize import _const, emit_files

if TYPE_CHECKING:
    from collections.abc import Mapping

    import syside
    from sysmlc_statix.program import CProgram

    from sysmlc_models.validation import Input, Scalar, Scenario


def _literal(value: Scalar, c_type: str) -> str:
    """Encode a scalar only when its value fits the declared C field type."""
    if c_type == "bool" and type(value) is bool:
        return "true" if value else "false"
    if c_type == "int32_t" and type(value) is int and -(2**31) <= value < 2**31:
        return str(value) if value != -(2**31) else "(-2147483647 - 1)"
    if c_type == "double" and type(value) in (int, float):
        try:
            number = float(value)
        except OverflowError:
            number = math.inf
        if math.isfinite(number):
            return number.hex()
    raise ValueError(
        f"payload value {value!r} is not representable as {c_type}"
    )


def _source_field_type(field: syside.Feature) -> str:
    """Map one unambiguous resolved standard scalar type to its native ABI."""
    native_types = {
        c_type
        for definition in field.types.collect()
        for name, c_type in (
            ("Boolean", "bool"),
            ("Integer", "int32_t"),
            ("Real", "double"),
        )
        if definition.matches_qualified_name(("ScalarValues", name))
    }
    if len(native_types) == 1:
        return next(iter(native_types))
    raise ValueError(
        f"unsupported source payload field type: {field.qualified_name}"
    )


def _dispatch(
    program: CProgram, event: Input, definition: syside.Definition | None
) -> str:
    """Validate an input against emitted fields and render native dispatch.

    Statix registers whole signal structs with its own identifier helper.
    Use that exact helper and require a unique event name; do not infer a
    type from a suffix or resolve qualified aliases. Only emitted payload
    structs are admissible, so fields cannot silently disappear. The resolved
    source definition supplies field identities and types independently of
    the emitted schema; both field order and native types must agree.
    """
    if event.signal not in program.events:
        raise ValueError(f"unknown Statix input signal {event.signal!r}")
    stem = _c_identifier(event.signal)
    if sum(_c_identifier(name) == stem for name in program.events) != 1:
        raise ValueError(f"ambiguous Statix input signal {event.signal!r}")
    c_type = f"{program.prefix}_{stem}_t"
    event_id = _const(program.prefix, "EVENT", event.signal)
    if c_type not in program.payload_struct_types:
        if event.fields:
            raise ValueError(f"no emitted payload schema for {event.signal!r}")
        return f"status = {program.prefix}_post(&sm, {event_id});"
    schemas = [s for s in program.context.structs if s.name == c_type]
    if len(schemas) != 1:
        raise ValueError(f"ambiguous payload schema for {event.signal!r}")
    if definition is None:
        raise ValueError(f"missing source payload schema for {event.signal!r}")
    source_fields = named_fields(definition)
    fields = dict(event.fields)
    declared = {name for name, _ in source_fields}
    if len(fields) != len(event.fields) or set(fields) != declared:
        raise ValueError(
            f"{event.signal}: payload fields must occur exactly once and "
            f"match {sorted(declared)!r}; received {list(event.fields)!r}"
        )
    expected_layout = tuple(
        (name, _source_field_type(field)) for name, field in source_fields
    )
    initializers = ", ".join(
        f".{name} = {_literal(fields[name], c_type)}"
        for name, c_type in expected_layout
    )
    emitted_layout = tuple(
        (field.name, field.c_type) for field in schemas[0].fields
    )
    if emitted_layout != expected_layout:
        raise ValueError(
            f"payload ABI mismatch for {definition.qualified_name}: "
            f"source fields {expected_layout!r}, emitted {emitted_layout!r}"
        )
    return f"""{c_type} payload = {{ {initializers} }};
        sc_event_t event;
        status = sc_event_init(&event, {event_id});
        if (status == SC_STATUS_OK)
            status = sc_event_set_payload(
                &event, (const uint8_t *)&payload, sizeof(payload));
        if (status == SC_STATUS_OK)
            status = {program.prefix}_dispatch(&sm, &event);"""


def source(
    program: CProgram,
    scenario: Scenario,
    signals: Mapping[str, syside.Definition],
) -> tuple[str, list[int]]:
    """Render an explicit host schedule and its observation timestamps.

    Args:
        program: The compiled state machine and its emitted field schemas.
        scenario: The model execution contract to verify.
        signals: Source signal definitions resolved by the semantic catalog.

    Returns:
        C source and one timestamp per expected native status report.

    Raises:
        ValueError: If an input or requested attribute has no unambiguous
            supported scalar schema, or an input value cannot fit its type.
        sysmlc.errors.UnsupportedConstructError: If effective source fields
            cannot be identified by distinct emitted names.
    """
    (header,) = (
        name.removeprefix("include/gen/")
        for name in emit_files(program)
        if name.startswith("include/gen/") and name.endswith(".h")
    )
    observations: list[str] = []
    context = {field.name: field.c_type for field in program.context.fields}
    for name, _ in scenario.attributes:
        c_type = context.get(name)
        if c_type == "bool":
            fmt, value = "%s", f'ctx->{name} ? "true" : "false"'
        elif c_type == "int32_t":
            fmt, value = "%ld", f"(long)ctx->{name}"
        elif c_type == "double":
            # Preserve the native runner's final-value reporting precision.
            fmt, value = "%g", f"ctx->{name}"
        else:
            raise ValueError(f"unsupported Statix context attribute {name!r}")
        observations.append(f'    (void)printf(" ctx.{name}={fmt}", {value});')
    times = sorted(
        {scenario.horizon_ms, *scenario.ticks_ms}
        | {event.time_ms for event in scenario.inputs}
    )
    statements: list[str] = []
    command_times = [0]
    for time in times:
        if time > scenario.horizon_ms:
            break
        if program.has_timer:
            statements.append(
                f"    if (report({program.prefix}_tick(&sm, {time}u), "
                "&ctx)) return 1;"
            )
            command_times.append(time)
        for event in scenario.inputs:
            if event.time_ms == time:
                statements.append(
                    "    {\n        "
                    + _dispatch(program, event, signals.get(event.signal))
                    + "\n        if (report(status, &ctx)) return 1;\n    }"
                )
                command_times.append(time)
    return (
        f"""#include "{header}"
#include <stdio.h>

#if SC_TICKS_PER_SECOND != 1000u
#error "Scenario clocks require millisecond ticks"
#endif

static int report(sc_status_t status, const {program.prefix}_context_t *ctx)
{{
    (void)ctx;
    (void)printf("status=%s", sc_status_str(status));
{chr(10).join(observations)}
    (void)printf("\\n");
    return (status == SC_STATUS_OK || status == SC_STATUS_NO_TRANSITION) ? 0 : 1;
}}

int main(void)
{{
    {program.prefix}_context_t ctx;
    {program.prefix}_t sm;
    sc_status_t status;
    {program.prefix}_context_init(&ctx);
    status = {program.prefix}_init(&sm, &ctx);
    if (report(status, &ctx) || status != SC_STATUS_OK) return 1;
{chr(10).join(statements)}
    return 0;
}}
""",
        command_times,
    )
