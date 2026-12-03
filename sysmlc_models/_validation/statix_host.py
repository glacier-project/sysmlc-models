"""Render typed scenario inputs for the generated Statix dispatch API."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import syside
from sysmlc.codegen.structured import named_fields
from sysmlc.sysml.queries import feature_value
from sysmlc_statix.interface import interface_of

if TYPE_CHECKING:
    from collections.abc import Mapping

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


def _field_literal(
    program: CProgram, field: syside.Feature, value: Scalar
) -> tuple[str, str]:
    """Resolve the field's source type and encode its value in that ABI."""
    types = field.types.collect()
    specific = [t for t in types if all(t.conforms(other) for other in types)]
    if len(specific) != 1:
        raise ValueError(
            f"ambiguous source payload type: {field.qualified_name}"
        )
    (definition,) = specific
    if isinstance(definition, syside.EnumerationDefinition):
        return _enum_literal(program, definition, value)
    for name, c_type in (
        ("Boolean", "bool"),
        ("Integer", "int32_t"),
        ("Real", "double"),
    ):
        if definition.matches_qualified_name(("ScalarValues", name)):
            return c_type, _literal(value, c_type)
    raise ValueError(
        f"unsupported source payload type: {definition.qualified_name}"
    )


def _enum_literal(
    program: CProgram, definition: syside.EnumerationDefinition, value: Scalar
) -> tuple[str, str]:
    """Join a symbolic name or declared string value to its emitted constant."""
    qn = str(definition.qualified_name)
    enums = [enum for enum in program.enums if enum.source_qn == qn]
    if (
        len(enums) != 1
        or sum(e.base == enums[0].base for e in program.enums) != 1
    ):
        raise ValueError(f"expected one emitted Statix enum for {qn}")
    (enum,) = enums
    members = []
    for member in definition.enumerated_values.collect():
        declared = feature_value(member)
        if declared is None:
            external = member.name
        elif isinstance(declared, syside.LiteralString):
            external = declared.value
        else:
            raise ValueError(f"unsupported host enum value for {qn}")
        if isinstance(value, str) and value == external:
            members.append(member.name)
    if len(members) != 1:
        raise ValueError(f"{value!r} does not identify one member of {qn}")
    constants = [c for name, c in enum.constants if name == members[0]]
    if len(constants) != 1 or enum.literals.count(constants[0]) != 1:
        raise ValueError(
            f"expected one emitted constant for {qn}::{members[0]}"
        )
    return f"{enum.base}_t", constants[0]


def _dispatch(
    program: CProgram, event: Input, definition: syside.Definition
) -> str:
    """Validate an input against emitted fields and render native dispatch.

    Match emitted payload structs by source identity. The effective source
    fields must agree with the emitted names, native types and order.
    """
    events = interface_of(program).event_constants
    if event.signal not in events:
        raise ValueError(f"unknown Statix input signal {event.signal!r}")
    event_id = events[event.signal]
    if sum(events[name] == event_id for name in program.events) != 1:
        raise ValueError(f"ambiguous Statix input signal {event.signal!r}")
    if definition.name != event.signal:
        raise ValueError(f"source signal mismatch for {event.signal!r}")
    source_fields = named_fields(definition)
    if not source_fields:
        if event.fields:
            raise ValueError(f"no emitted payload schema for {event.signal!r}")
        return f"status = {program.prefix}_post(&sm, {event_id});"
    schemas = [
        s
        for s in program.context.structs
        if s.source_qn == str(definition.qualified_name)
        and s.name in program.payload_struct_types
    ]
    if (
        len(schemas) != 1
        or sum(s.name == schemas[0].name for s in program.context.structs) != 1
    ):
        raise ValueError(
            f"expected one emitted payload schema for {definition.qualified_name}"
        )
    (schema,) = schemas
    fields = dict(event.fields)
    declared = {name for name, _ in source_fields}
    if len(fields) != len(event.fields) or set(fields) != declared:
        raise ValueError(
            f"{event.signal}: payload fields must occur exactly once and "
            f"match {sorted(declared)!r}; received {list(event.fields)!r}"
        )
    initializers: list[str] = []
    expected_layout: list[tuple[str, str]] = []
    for name, field in source_fields:
        c_type, literal = _field_literal(program, field, fields[name])
        initializers.append(f".{name} = {literal}")
        expected_layout.append((name, c_type))
    emitted_layout = [(f.name, f.c_type) for f in schema.fields]
    if emitted_layout != expected_layout:
        raise ValueError(
            f"payload ABI mismatch for {definition.qualified_name}: "
            f"source fields {expected_layout!r}, emitted {emitted_layout!r}"
        )
    return f"""{schema.name} payload = {{ {", ".join(initializers)} }};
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
    header = interface_of(program).include_path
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
                    + _dispatch(program, event, signals[event.signal])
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
