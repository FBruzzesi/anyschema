from __future__ import annotations

from typing import TYPE_CHECKING, Any

import narwhals as nw
import pytest
from annotated_types import Ge

from anyschema.exceptions import UnsupportedDTypeError
from anyschema.parsers import JsonSchemaStep, ParserPipeline, ParserStep, PyTypeStep, make_pipeline
from tests.conftest import json_object_schema

if TYPE_CHECKING:
    from narwhals.dtypes import DType

    from anyschema.typing import FieldConstraints, FieldMetadata, FieldType


_A = json_object_schema({"a": {"type": "integer"}})
_B = json_object_schema({"b": {"type": "string"}})
_DATE_TIME = {"type": "string", "format": "date-time"}
_UTC = nw.Datetime("us", "UTC")


@pytest.fixture
def pipeline() -> ParserPipeline:
    # Deliberately without `AnnotatedTypesStep`: integer bounds must not depend on `annotated_types`.
    return ParserPipeline([JsonSchemaStep(), PyTypeStep()])


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "string"}, nw.String()),
        ({"type": "string", "format": "uuid"}, nw.String()),  # unknown format: plain string
        ({"type": "string", "format": "date-time"}, nw.Datetime("us")),
        ({"type": "string", "format": "date"}, nw.Date()),
        ({"type": "string", "format": "time"}, nw.Time()),
        ({"type": "string", "format": "duration"}, nw.Duration()),
        ({"type": "string", "format": "binary"}, nw.Binary()),
        ({"type": "integer"}, nw.Int64()),
        ({"type": "number"}, nw.Float64()),
        ({"type": "boolean"}, nw.Boolean()),
        ({}, nw.Object()),
        ({"title": "Anything"}, nw.Object()),
        ({"type": "null"}, nw.Object()),
        ({"type": ["null"]}, nw.Object()),
        ({"type": "array"}, nw.List(nw.Object())),
        ({"type": "array", "items": {"type": "integer"}}, nw.List(nw.Int64())),
        ({"type": "array", "prefixItems": [{"type": "number"}] * 3}, nw.Array(nw.Float64(), shape=3)),
        ({"type": "object"}, nw.Struct([])),
        ({"type": "object", "additionalProperties": {"type": "integer"}}, nw.Map(nw.String(), nw.Int64())),
        ({"type": "object", "additionalProperties": True}, nw.Map(nw.String(), nw.Object())),
        (
            {"type": "object", "additionalProperties": {"type": "integer"}, "propertyNames": {"enum": ["a", "b"]}},
            nw.Map(nw.Enum(["a", "b"]), nw.Int64()),
        ),
        (
            {"type": "object", "additionalProperties": {"type": "integer"}, "propertyNames": {"const": "a"}},
            nw.Map(nw.Enum(["a"]), nw.Int64()),
        ),
        (
            {"type": "object", "additionalProperties": {"type": "integer"}, "propertyNames": {"format": "date"}},
            nw.Map(nw.Date(), nw.Int64()),
        ),
        (
            {"type": "object", "additionalProperties": {"type": "integer"}, "propertyNames": {"maxLength": 3}},
            nw.Map(nw.String(), nw.Int64()),
        ),
        ({"type": "object", "propertyNames": {"enum": ["a"]}}, nw.Struct([])),  # no value schema
        ({"type": "object", "additionalProperties": False}, nw.Struct([])),
        ({"type": "object", "additionalProperties": None, "patternProperties": []}, nw.Struct([])),  # malformed
        (
            {"allOf": [{"type": "object", "patternProperties": []}, {"patternProperties": []}]},
            nw.Struct([]),
        ),  # malformed
        ({"type": "object", "patternProperties": {"^a": {"type": "integer"}}}, nw.Map(nw.String(), nw.Int64())),
        (
            {"type": "object", "patternProperties": {"^a": {"type": "integer"}}, "additionalProperties": False},
            nw.Map(nw.String(), nw.Int64()),
        ),
        ({"type": "object", "properties": {}, "additionalProperties": True}, nw.Struct([])),  # `extra="allow"` model
        (
            json_object_schema({"a": {"type": "integer"}, "b": json_object_schema({"c": {"type": "string"}})}),
            nw.Struct([nw.Field("a", nw.Int64()), nw.Field("b", nw.Struct([nw.Field("c", nw.String())]))]),
        ),
        ({"properties": {"a": {"type": "boolean"}}}, nw.Struct([nw.Field("a", nw.Boolean())])),  # implicit object
        ({"allOf": [{"type": "integer"}]}, nw.Int64()),
        ({"allOf": [{"type": "integer"}, {"minimum": 0}], "maximum": 255}, nw.UInt8()),
        ({"title": "X", "default": None}, nw.Object()),  # `x: Any = None`
        ({"anyschema": {"nullable": True}}, nw.Object()),
        ({"type": "array", "items": [{"type": "integer"}] * 2}, nw.Array(nw.Int64(), shape=2)),  # draft-07 tuple
        ({"type": "array", "prefixItems": [{"type": "integer"}], "items": {}}, nw.Array(nw.Int64(), shape=1)),
        ({"anyOf": [{"type": "string"}, {"enum": [None]}]}, nw.String()),
        ({"oneOf": [{"enum": ["a"]}, {"const": None}]}, nw.Enum(["a"])),
        ({"anyOf": [{"type": "number"}, {"type": "string"}]}, nw.Decimal()),  # Pydantic `Decimal`
        ({"type": "string", "anyOf": [{"format": "email"}, {"format": "uri"}]}, nw.String()),  # same dtype
        ({"type": "array", "items": True}, nw.List(nw.Object())),
    ],
)
def test_jsonschema_step_types(pipeline: ParserPipeline, schema: dict[str, Any], expected: DType) -> None:
    assert pipeline.parse(schema, (), {}) == expected


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"minimum": 0, "maximum": 255}, nw.UInt8()),
        ({"exclusiveMinimum": 0}, nw.UInt64()),
        ({"minimum": 0}, nw.UInt64()),
        ({"minimum": -128, "maximum": 127}, nw.Int8()),
        ({"exclusiveMinimum": -129, "exclusiveMaximum": 128}, nw.Int8()),
        ({"maximum": 10}, nw.Int64()),
        ({"minimum": 0.5, "maximum": 255.9}, nw.UInt8()),  # fractional bounds are rounded inward
        ({"minimum": -0.5, "maximum": 255}, nw.UInt8()),
        ({"minimum": 0, "exclusiveMinimum": True, "maximum": 255}, nw.UInt8()),  # draft-4 boolean is ignored
    ],
)
def test_jsonschema_step_integer_bounds(pipeline: ParserPipeline, schema: dict[str, Any], expected: DType) -> None:
    assert pipeline.parse({"type": "integer", **schema}, (), {}) == expected


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"enum": ["a", "b"]}, nw.Enum(["a", "b"])),
        ({"const": "a"}, nw.Enum(["a"])),
        ({"enum": [1, 2]}, nw.UInt8()),
        ({"const": 5}, nw.UInt8()),
        ({"const": -1}, nw.Int8()),
        ({"enum": [1, 2.5]}, nw.Float64()),  # JSON does not tell `1` from `1.0`
        ({"enum": [True, False]}, nw.Boolean()),
        ({"enum": [[1], [2]]}, nw.List(nw.Object())),
        ({"enum": ["a", None]}, nw.Enum(["a"])),
    ],
)
def test_jsonschema_step_enum_const(pipeline: ParserPipeline, schema: dict[str, Any], expected: DType) -> None:
    assert pipeline.parse(schema, (), {}) == expected


@pytest.mark.parametrize("values", [(1, "a"), (1, True), (None,), ()])
def test_jsonschema_step_enum_mixed_or_empty_raises(pipeline: ParserPipeline, values: tuple[Any, ...]) -> None:
    with pytest.raises(UnsupportedDTypeError, match="non-empty and of a single type"):
        pipeline.parse({"enum": list(values)}, (), {})


@pytest.mark.parametrize(
    "schema",
    [
        {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        {"oneOf": [{"type": "null"}, {"type": "integer"}]},
        {"type": ["integer", "null"]},
    ],
)
def test_jsonschema_step_skips_null_without_marking_nullable(pipeline: ParserPipeline, schema: dict[str, Any]) -> None:
    # Field nullability is set by `jsonschema_adapter`, from the property's own schema.
    metadata: FieldMetadata = {}
    assert pipeline.parse(schema, (), metadata) == nw.Int64()
    assert metadata == {}


@pytest.mark.parametrize(
    "schema",
    [
        {"type": ["integer", "null"], "minimum": 0, "maximum": 255},
        {"anyOf": [{"type": "integer"}, {"type": "null"}], "minimum": 0, "maximum": 255},
        {"oneOf": [{"type": "integer"}, {"type": "null"}], "minimum": 0, "maximum": 255},
        {"allOf": [{"type": "integer"}], "minimum": 0, "maximum": 255},
        {"anyOf": [{"type": "integer", "maximum": 255}, {"type": "null"}], "maximum": 70000, "minimum": 0},
    ],
)
def test_jsonschema_step_union_keeps_sibling_keywords(pipeline: ParserPipeline, schema: dict[str, Any]) -> None:
    assert pipeline.parse(schema, (), {}) == nw.UInt8()


def test_jsonschema_step_datetime_metadata(pipeline: ParserPipeline) -> None:
    metadata: FieldMetadata = {"anyschema": {"time_zone": "UTC", "time_unit": "ms"}}
    assert pipeline.parse({"type": "string", "format": "date-time"}, (), metadata) == nw.Datetime("ms", "UTC")


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"anyOf": [_DATE_TIME, {"type": "null"}]}, _UTC),
        ({"type": "array", "items": _DATE_TIME}, nw.List(_UTC)),
        ({"type": "array", "prefixItems": [_DATE_TIME] * 2}, nw.Array(_UTC, shape=2)),
        ({"type": "object", "additionalProperties": _DATE_TIME}, nw.Map(nw.String(), _UTC)),
        ({"allOf": [_DATE_TIME]}, _UTC),
    ],
)
def test_jsonschema_step_forwards_metadata(pipeline: ParserPipeline, schema: dict[str, Any], expected: DType) -> None:
    metadata: FieldMetadata = {"anyschema": {"time_zone": "UTC"}}
    assert pipeline.parse(schema, (), metadata) == expected


def test_jsonschema_step_field_constraints_do_not_reach_map_values() -> None:
    schema = {"type": "object", "additionalProperties": {"type": "integer"}}
    assert make_pipeline().parse(schema, (Ge(0),), {}) == nw.Map(nw.String(), nw.Int64())


def test_jsonschema_step_forwards_metadata_to_decimal(pipeline: ParserPipeline) -> None:
    schema = {"anyOf": [{"type": "number"}, {"type": "string"}, {"type": "null"}]}
    metadata: FieldMetadata = {"anyschema": {"precision": 10, "scale": 2}}
    assert pipeline.parse(schema, (), metadata) == nw.Decimal(10, 2)


def _struct(**fields: DType) -> nw.Struct:
    return nw.Struct([nw.Field(name, dtype) for name, dtype in fields.items()])


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"allOf": [_A], **_B}, _struct(a=nw.Int64(), b=nw.String())),
        ({"type": "object", "allOf": [_A, _B]}, _struct(a=nw.Int64(), b=nw.String())),
        ({"allOf": [{"allOf": [_A]}, _B]}, _struct(a=nw.Int64(), b=nw.String())),
        ({"allOf": [_A], "properties": {"a": {"type": "string"}}}, _struct(a=nw.String())),  # own property wins
        ({"allOf": [{"anyOf": [_A]}, {"anyOf": [_A]}, _B]}, _struct(b=nw.String(), a=nw.Int64())),  # same `anyOf`
        ({"allOf": [{"anyOf": [_A]}, {"oneOf": [_B]}]}, _struct(a=nw.Int64(), b=nw.String())),
        ({**_A, "anyOf": [_B, {"type": "null"}]}, _struct(a=nw.Int64(), b=nw.String())),
    ],
)
def test_jsonschema_step_merges_properties(pipeline: ParserPipeline, schema: dict[str, Any], expected: DType) -> None:
    assert pipeline.parse(schema, (), {}) == expected


def test_jsonschema_step_nested_field_metadata(pipeline: ParserPipeline) -> None:
    schema = json_object_schema({"ts": {"type": "string", "format": "date-time", "anyschema": {"time_zone": "UTC"}}})
    assert pipeline.parse(schema, (), {}) == nw.Struct([nw.Field("ts", nw.Datetime("us", "UTC"))])


@pytest.mark.parametrize(
    ("schema", "match"),
    [
        ({"anyOf": [{"type": "integer"}, {"type": "string"}]}, "mixed types"),
        ({"anyOf": [{"type": "number"}, {"type": "string", "format": "date-time"}]}, "mixed types"),
        ({"type": ["integer", "string"]}, "mixed types"),
        ({"type": ["number", "string"]}, "mixed types"),  # only `anyOf` means `Decimal`
        ({"anyOf": [{"type": "number"}, {"type": "string", "const": "auto"}]}, "mixed types"),
        ({"anyOf": [{"type": "number"}, {"type": "string", "enum": ["nan", "inf"]}]}, "mixed types"),
        ({"type": "array", "prefixItems": [{"type": "integer"}], "items": {"type": "integer"}}, "additional items"),
        (
            {"type": "array", "items": [{"type": "integer"}], "additionalItems": {"type": "integer"}},
            "additional items",
        ),
        ({"type": "array", "prefixItems": [{"type": "integer"}, {"type": "string"}]}, "Tuple with mixed types"),
        (
            {"type": "object", "patternProperties": {"^a": {"type": "integer"}, "^b": {"type": "string"}}},
            "Mapping with mixed value types",
        ),
        (
            {
                "allOf": [
                    {"type": "object", "patternProperties": {"^a": {"type": "integer"}}},
                    {"patternProperties": {"^b": {"type": "string"}}},
                ]
            },
            "Mapping with mixed value types",
        ),
        (
            {"type": "object", "additionalProperties": {"type": "integer"}, "propertyNames": {"type": "null"}},
            "Map keys cannot be Object",
        ),
        ({"allOf": [{"anyOf": [_A, _B]}, {"anyOf": [_B]}]}, "more than one `anyOf`"),
        ({"allOf": [{"oneOf": [_A]}, {"allOf": [{"oneOf": [_B]}]}]}, "more than one `oneOf`"),
        ({"allOf": [{"anyOf": [_A]}], "anyOf": [_B]}, "more than one `anyOf`"),
        ({"type": "foo"}, "Unsupported JSON Schema type: 'foo'"),
        ({"const": None, "type": "null"}, "non-empty and of a single type"),  # `Literal[None]`, as for the model
        ({"$ref": "#/$defs/Node"}, "Recursive JSON Schema reference"),  # the adapter keeps only recursive ones
    ],
)
def test_jsonschema_step_unsupported_raises(pipeline: ParserPipeline, schema: dict[str, Any], match: str) -> None:
    with pytest.raises(UnsupportedDTypeError, match=match):
        pipeline.parse(schema, (), {})


@pytest.mark.parametrize(
    "input_type",
    [
        int,
        str,
        list[int],
        None,
        True,
        {"a": 1},  # plain mapping, not a schema
        {"b": int},
        {"not": {"type": "string"}},
    ],
)
def test_jsonschema_step_unrecognized_input_returns_none(input_type: Any) -> None:
    step = JsonSchemaStep()
    _ = ParserPipeline([step])
    assert step.parse(input_type, (), {}) is None


def test_jsonschema_step_custom_step_intercepts_nested_subschema() -> None:
    class UUIDStep(ParserStep):
        def parse(
            self,
            input_type: FieldType,
            constraints: FieldConstraints,  # noqa: ARG002
            metadata: FieldMetadata,  # noqa: ARG002
        ) -> DType | None:
            if isinstance(input_type, dict) and input_type.get("format") == "uuid":
                return nw.Binary()
            return None

    pipeline = ParserPipeline.from_auto(UUIDStep())
    schema = {"type": "array", "items": {"type": "string", "format": "uuid"}}
    assert pipeline.parse(schema, (), {}) == nw.List(nw.Binary())
