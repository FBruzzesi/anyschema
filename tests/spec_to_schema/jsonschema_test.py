from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal  # noqa: TC003 (pydantic resolves annotations at runtime)
from enum import Enum, IntEnum, IntFlag
from importlib.metadata import version
from typing import TYPE_CHECKING, Annotated, Any, Literal, Mapping, NamedTuple, Optional, Union

import narwhals as nw
import pytest
from narwhals.utils import parse_version
from pydantic import (
    AwareDatetime,
    Base64Bytes,
    BaseModel,
    ByteSize,
    Field,
    Json,
    PositiveInt,
    RootModel,
    SecretBytes,
    create_model,
)

from anyschema import AnySchema, WithAnySchema
from anyschema.exceptions import UnsupportedDTypeError
from anyschema.parsers import ParserPipeline, ParserStep
from tests.conftest import (
    PydanticEventWithTimeMetadata,
    PydanticEventWithXAnyschema,
    PydanticStudent,
    json_object_schema,
)

if TYPE_CHECKING:
    from narwhals.dtypes import DType

    from anyschema.typing import FieldConstraints, FieldMetadata, FieldType


@pytest.mark.parametrize(
    ("spec", "expected_schema"),
    [
        (
            json_object_schema(
                {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                    "score": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                    "active": {"type": "boolean"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "role": {"enum": ["admin", "user"]},
                    "age": {"type": "integer", "exclusiveMinimum": 0},
                }
            ),
            {
                "id": nw.Int64(),
                "name": nw.String(),
                "score": nw.Float64(),
                "active": nw.Boolean(),
                "tags": nw.List(nw.String()),
                "role": nw.Enum(["admin", "user"]),
                "age": nw.UInt64(),
            },
        ),
        (
            json_object_schema(
                {"address": {"$ref": "#/$defs/Address"}},
                **{
                    "$defs": {
                        "Address": json_object_schema({"street": {"type": "string"}, "zipcode": {"type": "integer"}}),
                    }
                },
            ),
            {"address": nw.Struct([nw.Field("street", nw.String()), nw.Field("zipcode", nw.Int64())])},
        ),
        (
            json_object_schema({"byte": {"type": "integer", "minimum": 0, "maximum": 255}}),
            {"byte": nw.UInt8()},
        ),
        # Integer constraints must survive inside a nested struct (regression: they were dropped).
        (
            json_object_schema(
                {"addr": json_object_schema({"zipcode": {"type": "integer", "minimum": 0, "maximum": 255}})}
            ),
            {"addr": nw.Struct([nw.Field("zipcode", nw.UInt8())])},
        ),
        # ... and inside a list's element type.
        (
            json_object_schema(
                {"bytes": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 255}}}
            ),
            {"bytes": nw.List(nw.UInt8())},
        ),
    ],
)
def test_jsonschema_to_schema(spec: dict[str, object], expected_schema: Mapping[str, nw.dtypes.DType]) -> None:
    schema = AnySchema(spec=spec)
    assert schema._nw_schema == nw.Schema(expected_schema)


@pytest.mark.parametrize(
    ("json_schema", "expected_dtype"),
    [
        ({"enum": [1, 2, 3]}, nw.UInt8()),
        ({"const": 5}, nw.UInt8()),
        ({"enum": [1.5, 2.5]}, nw.Float64()),
        ({"enum": [True, False]}, nw.Boolean()),
    ],
)
def test_non_string_enum_const_convert_to_backends(
    json_schema: dict[str, object], expected_dtype: nw.dtypes.DType
) -> None:
    # No backend can lower a non-string `Enum`, so these conversions raise unless the dtype is a scalar.
    pytest.importorskip("polars")
    schema = AnySchema(spec=json_object_schema({"x": json_schema}))
    assert schema._nw_schema == nw.Schema({"x": expected_dtype})
    schema.to_arrow()
    schema.to_polars()


def test_string_enum_is_polars_enum() -> None:
    # String choices stay categorical (a Narwhals `Enum`), which Polars can lower.
    pl = pytest.importorskip("polars")

    schema = AnySchema(spec=json_object_schema({"role": {"enum": ["admin", "user"]}}))
    assert schema._nw_schema == nw.Schema({"role": nw.Enum(["admin", "user"])})
    assert schema.to_polars()["role"] == pl.Enum(["admin", "user"])


def test_optional_nested_model_via_anyof_ref() -> None:
    # The common Pydantic v2 emission for an optional nested model: `anyOf: [{$ref}, {"type": "null"}]`.
    spec = json_object_schema(
        {"address": {"anyOf": [{"$ref": "#/$defs/Address"}, {"type": "null"}]}},
        **{"$defs": {"Address": json_object_schema({"street": {"type": "string"}})}},
    )
    schema = AnySchema(spec=spec)
    assert schema._nw_schema == nw.Schema({"address": nw.Struct([nw.Field("street", nw.String())])})
    assert schema.nullables(named=True) == {"address": True}


def test_nullable_and_description_propagate() -> None:
    spec = json_object_schema(
        {
            "email": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "contact email"},
            "id": {"type": "integer"},
        }
    )
    schema = AnySchema(spec=spec)
    assert schema.nullables(named=True) == {"email": True, "id": False}
    assert schema.descriptions(named=True) == {"email": "contact email", "id": None}


def test_plain_mapping_with_nested_dict_is_not_a_jsonschema() -> None:
    # A nested mapping that is not a JSON Schema must still fail instead of becoming an Object column.
    with pytest.raises(NotImplementedError, match="No parser in the pipeline could handle"):
        AnySchema(spec={"x": {"b": int}})


class _RoundTripAddress(BaseModel):
    """A postal address."""

    zipcode: PositiveInt  # nested constrained int -> must round-trip to UInt64, not Int64
    street: str


class _RoundTripColor(str, Enum):
    """A color."""

    RED = "red"
    BLUE = "blue"


class _RoundTripStatus(IntEnum):
    OK = 200
    NOT_FOUND = 404


class _RoundTripLevel(Enum):
    LOW = -1
    HIGH = 1


class _RoundTripModel(BaseModel):
    """Exercises the nested-constraint, list-of-constrained, enum and optional paths together."""

    id: PositiveInt
    tags: list[str]
    role: Literal["admin", "user"]
    address: _RoundTripAddress
    nickname: str | None
    scores: list[PositiveInt]
    pair: tuple[int, int]
    maybe_address: _RoundTripAddress | None
    color: _RoundTripColor
    status: _RoundTripStatus
    level: _RoundTripLevel
    odd: Literal[1, 3]
    price: Decimal
    maybe_price: Decimal | None
    retries: int = 5
    note: str | None = None
    maybe_ints: list[int | None]  # only the elements are nullable
    maybe_letters: list[Literal["a", None]]  # noqa: PYI061
    maybe_letter: Literal["a", None]  # noqa: PYI061
    maybe_status: _RoundTripStatus | None
    pair_of_addresses: tuple[_RoundTripAddress, _RoundTripAddress]
    small: int | None = Field(json_schema_extra={"anyschema": {"dtype": "Int32"}})  # override keeps the null
    stock: dict[str, PositiveInt]
    maybe_stock: dict[str, int | None] | None
    address_by_name: dict[str, _RoundTripAddress]
    address_by_code: dict[Annotated[str, Field(pattern="^a")], _RoundTripAddress]


class _RoundTripMapKeys(BaseModel):
    """Keys that Pydantic describes with `propertyNames`."""

    by_role: dict[Literal["admin", "user"], int]
    by_const: dict[Literal["admin"], int]
    by_status: dict[_RoundTripStatus, int]
    by_level: dict[_RoundTripLevel, int]
    by_date: dict[date, int]
    by_datetime: dict[datetime, int] = Field(json_schema_extra={"anyschema": {"time_zone": "UTC"}})
    by_bytes: dict[bytes, int]


class _RoundTripLink(BaseModel):
    """Instance data that looks like a `$ref` is not a reference."""

    target: dict[str, Any] = Field(default={"$ref": "https://example.com/a.json"})


class _RoundTripRecursiveWithDtype(BaseModel):
    """Self-referencing model whose recursive field sets its dtype, so it is not parsed."""

    name: str
    child: _RoundTripRecursiveWithDtype | None = Field(None, json_schema_extra={"anyschema": {"dtype": "String"}})


_REQUIRES_PYDANTIC_2_11 = pytest.mark.skipif(
    parse_version(version("pydantic")) < (2, 11),
    reason="Older versions emit no `additionalProperties` for `Any` values",
)
_REQUIRES_PYDANTIC_2_10_3 = pytest.mark.skipif(
    parse_version(version("pydantic")) < (2, 10, 3), reason="Older versions emit no `propertyNames` for some keys"
)
_ROUND_TRIP_MODELS: list[type[BaseModel] | Any] = [
    PydanticStudent,
    PydanticEventWithTimeMetadata,
    PydanticEventWithXAnyschema,
    _RoundTripModel,
    pytest.param(_RoundTripMapKeys, marks=_REQUIRES_PYDANTIC_2_10_3),
    pytest.param(
        _RoundTripLink,
        marks=_REQUIRES_PYDANTIC_2_11,
    ),
    _RoundTripRecursiveWithDtype,
]


@pytest.mark.parametrize("model", _ROUND_TRIP_MODELS, ids=lambda model: model.__name__)
def test_pydantic_json_schema_round_trip(model: type[BaseModel]) -> None:
    from_model = AnySchema(spec=model)
    from_json = AnySchema(spec=model.model_json_schema())
    # Compare the fields in order, so a failure shows which one differs.
    assert list(from_json.fields.items()) == list(from_model.fields.items())


class _MixedLiteral(BaseModel):
    x: Literal[1, "a"]


class _NoneLiteral(BaseModel):
    x: Literal[None]  # noqa: PYI061


@pytest.mark.parametrize("model", [_MixedLiteral, _NoneLiteral])
def test_unsupported_literal_raises_from_model_and_json_schema(model: type[BaseModel]) -> None:
    with pytest.raises(UnsupportedDTypeError, match="single type"):
        AnySchema(spec=model)
    with pytest.raises(UnsupportedDTypeError, match="single type"):
        AnySchema(spec=model.model_json_schema())


class _Permission(IntFlag):
    READ = 1
    WRITE = 2


class _HolidayEnum(Enum):
    NEW_YEAR = date(2020, 1, 1)


class _IntList(RootModel[list[int]]): ...


class _Point(NamedTuple):
    x: int
    y: int


class _MixedPoint(NamedTuple):
    x: int
    label: str


_BoundedInt = Annotated[int, Field(ge=0, lt=100)]
_REQUIRES_PYDANTIC_2_9 = pytest.mark.skipif(
    parse_version(version("pydantic")) < (2, 9), reason="Older versions emit another JSON Schema, or none"
)


# The two tests below keep "Differences from the original Pydantic model" in docs/user-guide/getting-started.md in sync.
@pytest.mark.parametrize(
    ("tp", "from_model", "from_json"),
    [
        (Optional[_BoundedInt], nw.Int64(), nw.UInt8()),
        (list[_BoundedInt], nw.List(nw.Int64()), nw.List(nw.UInt8())),
        (_Permission, nw.Int64(), nw.UInt8()),
        (SecretBytes, nw.Binary(), nw.String()),
        (Base64Bytes, nw.Binary(), nw.String()),
        pytest.param(Literal[b"x"], nw.Binary(), nw.Enum(["x"]), marks=_REQUIRES_PYDANTIC_2_9),
        (Json[list[int]], nw.List(nw.Int64()), nw.String()),
        pytest.param(_HolidayEnum, nw.Date(), nw.Enum(["2020-01-01"]), marks=_REQUIRES_PYDANTIC_2_9),
        (Literal[_RoundTripColor.RED], nw.Enum(["red", "blue"]), nw.Enum(["red"])),
        (_IntList, nw.Struct([nw.Field("root", nw.List(nw.Int64()))]), nw.List(nw.Int64())),
        (_Point, nw.List(nw.Object()), nw.Array(nw.Int64(), shape=2)),
        (dict[int, str], nw.Map(nw.Int64(), nw.String()), nw.Map(nw.String(), nw.String())),
        pytest.param(dict, nw.Struct([]), nw.Map(nw.String(), nw.Object()), marks=_REQUIRES_PYDANTIC_2_11),
    ],
)
def test_documented_dtype_differences_from_model(tp: Any, from_model: DType, from_json: DType) -> None:
    model = create_model("Model", x=(tp, ...))
    assert AnySchema(spec=model).field("x").dtype == from_model
    assert AnySchema(spec=model.model_json_schema()).field("x").dtype == from_json


@pytest.mark.parametrize(
    ("tp", "from_model", "from_json"),
    [
        pytest.param(ByteSize, nw.Int64(), None, marks=_REQUIRES_PYDANTIC_2_9),
        (_MixedPoint, nw.List(nw.Object()), None),
        (Union[float, str], None, nw.Decimal()),
        (Literal[1, 2.5], None, nw.Float64()),  # pyright: ignore[reportInvalidTypeForm]  # pyrefly: ignore[invalid-literal]
        (set[int], None, nw.List(nw.Int64())),
        (AwareDatetime, None, nw.Datetime()),
    ],
)
def test_documented_one_sided_errors(tp: Any, from_model: DType | None, from_json: DType | None) -> None:
    model = create_model("Model", x=(tp, ...))
    for spec, expected in ((model, from_model), (model.model_json_schema(), from_json)):
        if expected is None:
            with pytest.raises((UnsupportedDTypeError, NotImplementedError)):
                AnySchema(spec=spec)
        else:
            assert AnySchema(spec=spec).field("x").dtype == expected


def test_documented_name_and_metadata_differences_from_model() -> None:
    class Model(BaseModel):
        x: int = Field(alias="X", json_schema_extra={"fmt": "abc"})

    assert AnySchema(spec=Model).field("x").metadata == {"fmt": "abc"}
    assert AnySchema(spec=Model.model_json_schema()).field("X").metadata == {}
    assert AnySchema(spec=Model.model_json_schema(by_alias=False)).names() == ("x",)


def test_documented_markers_are_not_in_json_schema() -> None:
    class Model(BaseModel):
        x: Annotated[int, WithAnySchema(dtype="Int8")]

    assert AnySchema(spec=Model).fields["x"].dtype == nw.Int8()
    assert AnySchema(spec=Model.model_json_schema()).fields["x"].dtype == nw.Int64()


def test_property_with_both_namespaces_raises() -> None:
    prop = {"type": "integer", "anyschema": {"dtype": "Int8"}, "x-anyschema": {"unique": True}}
    with pytest.raises(ValueError, match="Field 'x' sets both"):
        AnySchema(spec={"type": "object", "properties": {"x": prop}})


def test_boolean_subschema_is_object() -> None:
    assert AnySchema(spec=json_object_schema({"x": True})).field("x").dtype == nw.Object()


class _RecursiveNode(BaseModel):
    child: _RecursiveNode | None = None


class _RecursiveDictNode(BaseModel):
    children: dict[str, _RecursiveDictNode]


@pytest.mark.parametrize(
    "spec",
    [
        _RecursiveNode.model_json_schema(),
        _RecursiveDictNode.model_json_schema(),
        json_object_schema({"self": {"$ref": "#"}}),
        {
            "allOf": [{"$ref": "#/$defs/Node"}],
            "$defs": {"Node": json_object_schema({"child": {"$ref": "#/$defs/Node"}})},
        },
    ],
)
def test_recursive_json_schema_is_rejected(spec: dict[str, object]) -> None:
    with pytest.raises(UnsupportedDTypeError, match="Recursive JSON Schema reference"):
        AnySchema(spec=spec)


def test_recursive_dict_model_is_rejected() -> None:
    with pytest.raises(UnsupportedDTypeError, match="Recursive type"):
        AnySchema(spec=_RecursiveDictNode)


def test_dtype_override_skips_conflicting_all_of() -> None:
    any_ofs = [{"anyOf": [{"type": "string"}]}, {"anyOf": [{"type": "integer"}]}]
    spec = json_object_schema({"x": {"allOf": any_ofs, "anyschema": {"dtype": "String"}}})
    assert AnySchema(spec=spec).field("x").dtype == nw.String()


def test_custom_step_handles_recursive_reference() -> None:
    class NodeStep(ParserStep):
        def parse(
            self,
            input_type: FieldType,
            constraints: FieldConstraints,  # noqa: ARG002
            metadata: FieldMetadata,  # noqa: ARG002
        ) -> DType | None:
            is_node = isinstance(input_type, dict) and input_type.get("$ref") == "#/$defs/_RecursiveNode"
            return nw.String() if is_node else None

    schema = AnySchema(spec=_RecursiveNode.model_json_schema(), pipeline=ParserPipeline.from_auto(NodeStep()))
    assert schema.field("child").dtype == nw.String()
    assert schema.field("child").nullable
