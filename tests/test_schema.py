import pytest

from journalist import schema

OBJ = {
    "type": "object", "additionalProperties": False, "required": ["n", "tags"],
    "properties": {
        "n": {"type": "integer", "enum": [0, 1, 2, 3]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "note": {"type": ["string", "null"]},
    },
}


def test_valid_instance_has_no_errors():
    assert schema.validate({"n": 2, "tags": ["a"], "note": None}, OBJ) == []


def test_errors_name_the_path():
    errors = schema.validate({"n": 5, "tags": ["a", 1], "extra": True}, OBJ)
    assert "$.n: 5 not in [0, 1, 2, 3]" in errors
    assert "$.tags[1]: expected string, got integer" in errors
    assert "$: unexpected property extra" in errors
    assert schema.validate({"tags": []}, OBJ) == ["$: missing n"]


def test_booleans_are_not_integers():
    assert schema.validate(True, {"type": "integer"}) == ["$: expected integer, got boolean"]


@pytest.mark.parametrize("bad", [
    {"type": "string", "minLength": 1},
    {"type": "object", "properties": {}},                           # open object
    {"type": "array"},                                               # no items
    {"type": "object", "additionalProperties": False, "required": ["x"], "properties": {}},
    {"type": "date"},
])
def test_check_supported_rejects_schemas_outside_the_subset(bad):
    with pytest.raises(schema.SchemaError):
        schema.check_supported(bad)
