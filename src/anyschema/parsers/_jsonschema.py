from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from math import ceil, floor
from typing import TYPE_CHECKING, Any, Final, TypeGuard

import narwhals as nw

from anyschema._jsonschema import (
    conflicting_all_of_keyword,
    extract_field_metadata,
    is_null_only,
    is_subschema_mapping,
    map_key_schema,
    map_value_schemas,
    union_branches,
)
from anyschema._utils import INT64_MIN, UINT64_MAX, int_dtype_from_bounds
from anyschema.exceptions import UnsupportedDTypeError
from anyschema.parsers._base import ParserStep, parse_struct
from anyschema.parsers._builtin import make_map, parse_enum_values

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from narwhals.dtypes import DType

    from anyschema.typing import FieldConstraints, FieldMetadata, FieldType, JsonSchema

__all__ = ("JsonSchemaStep",)

_PY_TYPE_BY_JSON_TYPE: Final[Mapping[str, type]] = {"string": str, "integer": int, "number": float, "boolean": bool}

_PY_TYPE_BY_STRING_FORMAT: Final[Mapping[str, type]] = {
    "date-time": datetime,
    "date": date,
    "time": time,
    "duration": timedelta,
    "binary": bytes,
}

_ANNOTATION_KEYWORDS: Final = frozenset(
    {"title", "description", "default", "examples", "deprecated", "readOnly", "writeOnly", "$comment"}
    | {"anyschema", "x-anyschema"}
)
"""Keywords that do not constrain the value."""


class JsonSchemaStep(ParserStep):
    """Parser for [JSON Schema](https://json-schema.org/) subschemas, as yielded by
    [`jsonschema_adapter`][anyschema.adapters.jsonschema_adapter].

    - `object` becomes a `Struct` of its `properties`. Without them, `additionalProperties` and `patternProperties`
        give a `Map`, as Pydantic emits for `dict[K, V]`. Values of mixed types raise. Keys are `String`, or the dtype
        of `propertyNames` (e.g. `Enum` for an `enum`, `Date` for `"format": "date"`).
    - `array` becomes a `List` of its `items`, or an `Array` when all `prefixItems` (or a draft-07 `items` list) have
        the same dtype, as Pydantic emits for `tuple[int, int]`. A tuple with a schema for additional items raises.
    - `integer` becomes the smallest integer dtype that fits its bounds, or `Int64` without bounds.
    - `enum`/`const` strings become an `Enum`, ints the smallest integer dtype that fits them, a mix of ints and floats
        `Float64`, and other values the dtype of their Python type. Other mixes raise.
    - `anyOf`/`oneOf` and a `type` list become the dtype shared by their branches. Keywords next to them apply to every
        branch. `anyOf: [number, string]` becomes `Decimal`, as Pydantic emits for `Decimal`. Other unions raise.
    - `allOf` items are merged with the keywords next to them, so an object gets the `properties` of all of them.
        Several items with their own `anyOf` (or `oneOf`) raise.
    - `null` is skipped in unions and `enum`: [`jsonschema_adapter`][anyschema.adapters.jsonschema_adapter] sets the
        field nullability.
    - `{"type": "null"}` and schemas that accept any value, such as `{}`, become `Object`.
    - Other scalars are parsed as the equivalent Python type (`"format": "date-time"` as `datetime`), so `time_zone` and
        `time_unit` metadata apply.
    - A `$ref` raises: `jsonschema_adapter` keeps only the recursive ones. A custom step placed before this one can
        handle them.

    Other mappings, such as `{"not": ...}`, are left to the next step.

    Nested subschemas go through the pipeline, so a custom step placed before this one can override any of them, such as
    `{"type": "string", "format": "uuid"}`.
    """

    def parse(  # noqa: C901
        self, input_type: FieldType, constraints: FieldConstraints, metadata: FieldMetadata
    ) -> DType | None:
        """Parse a JSON Schema subschema into a Narwhals dtype.

        Arguments:
            input_type: The type to parse. Only mappings are handled.
            constraints: Constraints associated with the type.
            metadata: Custom metadata dictionary.

        Returns:
            A Narwhals DType if `input_type` is a JSON Schema this step understands, None otherwise.

        Raises:
            UnsupportedDTypeError: For a `$ref`, an unknown `type`, or a union, tuple or `enum` of mixed types.
        """
        if not is_subschema_mapping(input_type):
            return None

        schema = input_type
        if "$ref" in schema:
            msg = (
                f"Recursive JSON Schema reference is not supported: {schema['$ref']!r}. "
                "Set the field dtype explicitly with `{'anyschema': {'dtype': ...}}` metadata."
            )
            raise UnsupportedDTypeError(msg)
        if (branches := union_branches(schema)) is not None:
            return self._parse_union(schema, branches, constraints, metadata)
        if "const" in schema:
            return self._parse_enum([schema["const"]], schema, constraints, metadata)
        if "enum" in schema:
            return self._parse_enum(schema["enum"], schema, constraints, metadata)

        json_type = schema.get("type", "object" if "properties" in schema else None)
        if json_type is None:
            return nw.Object() if schema.keys() <= _ANNOTATION_KEYWORDS else None
        if json_type == "null":
            return nw.Object()
        if json_type == "object":
            return self._parse_object(schema, metadata)
        if json_type == "array":
            return self._parse_array(schema, constraints, metadata)
        if json_type == "integer" and (bounds := _integer_bounds(schema)) is not None:
            return int_dtype_from_bounds(*bounds)
        if json_type == "string" and (py_type := _PY_TYPE_BY_STRING_FORMAT.get(str(schema.get("format")))):
            return self.pipeline.parse(py_type, constraints, metadata)
        if json_type in _PY_TYPE_BY_JSON_TYPE:
            return self.pipeline.parse(_PY_TYPE_BY_JSON_TYPE[json_type], constraints, metadata)

        msg = f"Unsupported JSON Schema type: {json_type!r}."
        raise UnsupportedDTypeError(msg)

    def _parse_union(
        self,
        schema: JsonSchema,
        branches: Sequence[JsonSchema],
        constraints: FieldConstraints,
        metadata: FieldMetadata,
    ) -> DType:
        if (keyword := conflicting_all_of_keyword(schema)) is not None:
            msg = (
                f"`allOf` with more than one `{keyword}` is not supported. "
                "Set the field dtype explicitly with `{'anyschema': {'dtype': ...}}` metadata."
            )
            raise UnsupportedDTypeError(msg)
        if _is_decimal_union(schema):
            return self.pipeline.parse(Decimal, constraints, metadata)
        non_null_branches = [branch for branch in branches if not is_null_only(branch)]
        if not non_null_branches:
            return nw.Object()
        dtypes = [self.pipeline.parse(branch, constraints, metadata) for branch in non_null_branches]
        if any(dtype != dtypes[0] for dtype in dtypes):
            msg = "Union with mixed types is not supported."
            raise UnsupportedDTypeError(msg)
        return dtypes[0]

    def _parse_enum(
        self, values: Sequence[Any], schema: JsonSchema, constraints: FieldConstraints, metadata: FieldMetadata
    ) -> DType:
        non_null_values = [value for value in values if value is not None]
        # JSON does not tell `1` from `1.0`. Compare `type`s, since `bool` is an `int` and `[1, true]` must raise.
        if {type(value) for value in non_null_values} == {int, float}:
            non_null_values = [float(value) for value in non_null_values]
        return parse_enum_values(self.pipeline, non_null_values, schema, constraints, metadata)

    def _parse_object(self, schema: JsonSchema, metadata: FieldMetadata) -> DType:
        if value_schemas := map_value_schemas(schema):
            # No constraints: as in `PyTypeStep`, the field ones describe the mapping, not its items.
            value_dtypes = [self.pipeline.parse(value_schema, (), metadata) for value_schema in value_schemas]
            if any(dtype != value_dtypes[0] for dtype in value_dtypes):
                msg = f"Mapping with mixed value types is not supported: {schema!r}"
                raise UnsupportedDTypeError(msg)
            return make_map(self.pipeline.parse(map_key_schema(schema), (), metadata), value_dtypes[0], schema)
        return parse_struct(
            self.pipeline,
            (
                (name, subschema, (), extract_field_metadata(subschema))
                for name, subschema in schema.get("properties", {}).items()
            ),
        )

    def _parse_array(self, schema: JsonSchema, constraints: FieldConstraints, metadata: FieldMetadata) -> DType:
        prefix_items, items = schema.get("prefixItems"), schema.get("items")
        if isinstance(items, list):  # A tuple before draft 2020-12
            prefix_items, items = items, schema.get("additionalItems")
        if prefix_items:
            if is_subschema_mapping(items) and items:  # `{}` is the same as no `items`
                msg = f"Tuple with additional items is not supported: {schema!r}"
                raise UnsupportedDTypeError(msg)
            item_dtypes = [self.pipeline.parse(item, constraints, metadata) for item in prefix_items]
            if any(dtype != item_dtypes[0] for dtype in item_dtypes):
                msg = f"Tuple with mixed types is not supported: {schema!r}"
                raise UnsupportedDTypeError(msg)
            return nw.Array(item_dtypes[0], shape=len(item_dtypes))
        if is_subschema_mapping(items):
            return nw.List(self.pipeline.parse(items, constraints, metadata))
        return nw.List(nw.Object())


def _is_decimal_union(schema: JsonSchema) -> bool:
    """Whether `schema` is `anyOf: [number, string]`, with or without `null`, as Pydantic emits for `Decimal`."""
    # shortcut: Pydantic emits `float | str` the same way, so it becomes Decimal too. Set `dtype` explicitly then.
    if not isinstance(any_of := schema.get("anyOf"), list):
        return False
    branches = [branch for branch in any_of if is_subschema_mapping(branch) and not is_null_only(branch)]
    return [branch.get("type") for branch in branches] in (["number", "string"], ["string", "number"]) and not any(
        {"format", "enum", "const"} & branch.keys() for branch in branches
    )


def _integer_bounds(schema: JsonSchema) -> tuple[int, int] | None:
    """Return the inclusive `(lower, upper)` bounds, or None if the schema sets none."""
    lower, upper = INT64_MIN, UINT64_MAX
    if _is_numeric_bound(value := schema.get("minimum")):
        lower = max(lower, ceil(value))
    if _is_numeric_bound(value := schema.get("exclusiveMinimum")):
        lower = max(lower, floor(value) + 1)
    if _is_numeric_bound(value := schema.get("maximum")):
        upper = min(upper, floor(value))
    if _is_numeric_bound(value := schema.get("exclusiveMaximum")):
        upper = min(upper, ceil(value) - 1)
    return None if (lower, upper) == (INT64_MIN, UINT64_MAX) else (lower, upper)


# `TypeGuard`, not `TypeIs`: a `bool` is an `int` but returns False.
def _is_numeric_bound(value: object) -> TypeGuard[int | float]:
    """Whether `value` is a number, unlike the boolean `exclusiveMinimum`/`exclusiveMaximum` of draft 4."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)
