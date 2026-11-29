from __future__ import annotations

import pytest

from app.services.errors import IntegrityException, ValidationException
from app.services.template_values import (
    bytes_to_k8s_size,
    check_immutable_markers,
    deep_merge,
    fill_immutable_defaults,
    immutable_paths,
    merge_values_scoped,
    validate_user_values,
)


def test_validate_user_values_rejects_non_object_payload() -> None:
    with pytest.raises(IntegrityException):
        validate_user_values(["not", "object"], {"type": "object", "properties": {"user": {"type": "object"}}})


def test_validate_user_values_rejects_malformed_template_schema() -> None:
    """A broken *template* schema must surface as a domain error, not SchemaError.

    `jsonschema.SchemaError` is a sibling of `ValidationError`, not a subclass,
    so it used to escape this function's handler and become an HTTP 500 for the
    tenant. Templates created after the `create_template` meta-validation cannot
    reach this path, but older rows might.
    """
    with pytest.raises(IntegrityException) as exc_info:
        validate_user_values(
            {"host": "example.test"},
            {"type": "object", "properties": {"host": {"type": "strng"}}},
        )
    assert "values_schema_json" in str(exc_info.value)


def test_validate_user_values_accepts_2020_12_only_construct() -> None:
    """Dialect comes from the document's `$schema`, so 2020-12 keywords apply."""
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"ports": {"type": "array", "prefixItems": [{"type": "integer"}]}},
    }
    validate_user_values({"ports": [8080]}, schema)
    with pytest.raises(IntegrityException):
        validate_user_values({"ports": ["nope"]}, schema)


def test_validate_user_values_allows_empty_when_user_scope_missing() -> None:
    validate_user_values({}, {"type": "object", "properties": {"system": {"type": "object"}}})


def test_merge_values_scoped_user_only_and_system_wins() -> None:
    defaults = {"image": {"tag": "1.0"}, "user": {"message": "hello", "nested": {"a": 1}}, "replicas": 1}
    user_delta = {"user": {"message": "custom", "nested": {"b": 2}}}
    system_overrides = {"replicas": 3, "user": {"message": "system"}}

    merged = merge_values_scoped(defaults, user_delta, system_overrides)
    assert merged == {
        "image": {"tag": "1.0"},
        "user": {"message": "system", "nested": {"a": 1, "b": 2}},
        "replicas": 3,
    }


def test_deep_merge_replaces_arrays_and_scalars() -> None:
    base = {"arr": [1, 2], "obj": {"x": 1}, "s": "a"}
    override = {"arr": [3], "obj": {"y": 2}, "s": "b"}
    assert deep_merge(base, override) == {"arr": [3], "obj": {"x": 1, "y": 2}, "s": "b"}


@pytest.mark.parametrize(
    "input_bytes,expected",
    [
        (0, "0"),
        (1024, "1Ki"),
        (1048576, "1Mi"),
        (536870912, "512Mi"),
        (1073741824, "1Gi"),
        (10737418240, "10Gi"),
        (1099511627776, "1Ti"),
        (500000000, "500000000"),
    ],
)
def test_bytes_to_k8s_size(input_bytes: int, expected: str) -> None:
    assert bytes_to_k8s_size(input_bytes) == expected


def _immutable(**extra) -> dict:
    return {"type": "boolean", "default": False, "x-caelus-immutable": True, **extra}


def _auth_schema(enabled: dict) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "auth": {
                "type": "object",
                "properties": {"enabled": enabled, "access": {"type": "string"}},
            },
            "host": {"type": "string"},
        },
    }


@pytest.mark.parametrize(
    "schema, expected",
    [
        (_auth_schema(_immutable()), [("auth", "enabled")]),
        (
            {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["a", "b"], "default": "a", "x-caelus-immutable": True},
                    "size": {"type": "integer", "default": 3, "x-caelus-immutable": True},
                    "ratio": {"type": "number", "default": 0.5, "x-caelus-immutable": True},
                },
            },
            [("mode",), ("size",), ("ratio",)],
        ),
        (_auth_schema({"type": "boolean"}), []),
        (None, []),
    ],
)
def test_legal_immutable_markers_are_accepted_and_collected(schema, expected) -> None:
    check_immutable_markers(schema)
    assert immutable_paths(schema) == expected


@pytest.mark.parametrize(
    "schema, match",
    [
        (_auth_schema(_immutable(**{"x-caelus-immutable": False})), "auth.enabled: x-caelus-immutable must be true"),
        (_auth_schema(_immutable(**{"x-caelus-immutable": 1})), "auth.enabled: x-caelus-immutable must be true"),
        (
            {
                "type": "object",
                "properties": {
                    "TOKEN": {"type": "string", "default": "", "x-caelus-target": "runtime", "x-caelus-immutable": True}
                },
            },
            "TOKEN: x-caelus-immutable is not allowed on an x-caelus-target: runtime property",
        ),
        (
            {
                "type": "object",
                "properties": {
                    "auth": {
                        "type": "object",
                        "default": {},
                        "x-caelus-immutable": True,
                        "properties": {"enabled": {"type": "boolean"}},
                    }
                },
            },
            "auth: an x-caelus-immutable property must be one of",
        ),
        (
            {
                "type": "object",
                "properties": {
                    "hosts": {"type": "array", "default": [], "x-caelus-immutable": True, "items": {"type": "string"}}
                },
            },
            "hosts: an x-caelus-immutable property must be one of",
        ),
        (_auth_schema(_immutable(type=["boolean", "null"])), "auth.enabled: an x-caelus-immutable property must be one of"),
        (
            {
                "type": "object",
                "properties": {
                    "hosts": {"type": "array", "items": {"type": "object", "properties": {"primary": _immutable()}}}
                },
            },
            "properties.hosts.items.properties.primary: x-caelus-immutable is legal only",
        ),
        (
            {
                "type": "object",
                "properties": {"auth": {"type": "object", "properties": {}}},
                "if": {"properties": {"host": {"const": "x"}}},
                "then": {"properties": {"auth": {"properties": {"enabled": _immutable()}}}},
            },
            "then.properties.auth.properties.enabled: x-caelus-immutable is legal only",
        ),
        (
            {"type": "object", "properties": {}, "anyOf": [{"properties": {"enabled": _immutable()}}]},
            r"anyOf\[0\].properties.enabled: x-caelus-immutable is legal only",
        ),
        (
            {"type": "object", "properties": {}, "additionalProperties": _immutable()},
            "additionalProperties: x-caelus-immutable is legal only",
        ),
        (
            {"type": "object", "properties": {}, "$defs": {"flag": _immutable()}},
            r"\$defs.flag: x-caelus-immutable is legal only",
        ),
        ({"type": "object", "x-caelus-immutable": True}, r"\(root\): x-caelus-immutable is legal only"),
        (
            _auth_schema({"type": "boolean", "x-caelus-immutable": True}),
            "auth.enabled: an x-caelus-immutable property must declare a default",
        ),
        (_auth_schema(_immutable(default="no")), "auth.enabled: its default does not satisfy its own schema"),
    ],
)
def test_illegal_immutable_markers_are_rejected_naming_the_property(schema, match) -> None:
    with pytest.raises(ValidationException, match=match):
        check_immutable_markers(schema)


def test_fill_immutable_defaults_sets_only_what_is_left_out() -> None:
    schema = _auth_schema(_immutable(default=True))
    assert fill_immutable_defaults({"host": "a"}, schema) == {"host": "a", "auth": {"enabled": True}}
    assert fill_immutable_defaults({"auth": {"access": "listed"}}, schema) == {
        "auth": {"access": "listed", "enabled": True}
    }
    assert fill_immutable_defaults({"auth": {"enabled": False}}, schema) == {"auth": {"enabled": False}}
    assert fill_immutable_defaults(None, schema) == {"auth": {"enabled": True}}


def test_fill_immutable_defaults_leaves_unmarked_schemas_alone() -> None:
    values = {"host": "a"}
    assert fill_immutable_defaults(values, _auth_schema({"type": "boolean"})) is values
    assert fill_immutable_defaults(None, None) is None


def test_fill_immutable_defaults_does_not_mutate_its_input() -> None:
    values = {"auth": {"access": "listed"}}
    fill_immutable_defaults(values, _auth_schema(_immutable()))
    assert values == {"auth": {"access": "listed"}}
