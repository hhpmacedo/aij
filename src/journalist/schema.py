"""A small JSON Schema validator for skill inputs and outputs.

Skill schemas use a deliberately narrow subset of JSON Schema: the keywords below and nothing else. The
subset is what structured output accepts without surprises, and `check_supported` keeps schemas inside it,
so the schema the model is held to and the schema we validate with are the same thing.
"""

from typing import Any

SUPPORTED = {"type", "properties", "required", "additionalProperties", "items", "enum", "description", "title"}
TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


class SchemaError(ValueError):
    """The schema itself is outside the supported subset."""


def check_supported(schema: dict, path: str = "$") -> None:
    """Raise SchemaError if `schema` uses anything outside the subset. Objects must close their properties."""
    if not isinstance(schema, dict):
        raise SchemaError(f"{path}: schema must be an object")
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise SchemaError(f"{path}: unsupported keywords {sorted(unknown)}")
    types = _types(schema)
    if not types or not types <= TYPES:
        raise SchemaError(f"{path}: type must be one or more of {sorted(TYPES)}")
    if "object" in types:
        if schema.get("additionalProperties") is not False:
            raise SchemaError(f"{path}: objects must set additionalProperties: false")
        props = schema.get("properties", {})
        missing = set(schema.get("required", [])) - set(props)
        if missing:
            raise SchemaError(f"{path}: required names unknown properties {sorted(missing)}")
        for name, sub in props.items():
            check_supported(sub, f"{path}.{name}")
    if "array" in types:
        if "items" not in schema:
            raise SchemaError(f"{path}: arrays must declare items")
        check_supported(schema["items"], f"{path}[]")


def validate(instance: Any, schema: dict, path: str = "$") -> list[str]:
    """Errors as 'path: message' strings; empty when `instance` conforms."""
    types = _types(schema)
    if not any(_is(instance, t) for t in types):
        return [f"{path}: expected {'/'.join(sorted(types))}, got {_name(instance)}"]
    errors: list[str] = []
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: {instance!r} not in {schema['enum']}")
    if isinstance(instance, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in instance:
                errors.append(f"{path}: missing {name}")
        for name, value in instance.items():
            if name in props:
                errors.extend(validate(value, props[name], f"{path}.{name}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected property {name}")
    elif isinstance(instance, list) and "items" in schema:
        for i, value in enumerate(instance):
            errors.extend(validate(value, schema["items"], f"{path}[{i}]"))
    return errors


def _types(schema: dict) -> set[str]:
    t = schema.get("type")
    return set(t) if isinstance(t, list) else {t} if t else set()


def _is(value: Any, t: str) -> bool:
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}[t])


def _name(value: Any) -> str:
    return {dict: "object", list: "array", str: "string", bool: "boolean", type(None): "null", int: "integer", float: "number"}.get(
        type(value), type(value).__name__
    )
