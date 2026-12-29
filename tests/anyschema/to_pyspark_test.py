from __future__ import annotations

from typing import TYPE_CHECKING, Any

import narwhals as nw
import pytest
from narwhals import Schema
from pydantic import BaseModel
from pydantic import Field as PydanticField
from pyspark.sql import types

from anyschema import AnySchema
from anyschema.exceptions import UnsupportedDTypeError

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

    from anyschema.typing import Spec


class User(BaseModel):
    id: int = PydanticField(
        json_schema_extra={
            "anyschema": {"nullable": False},
            "description": "User ID",  # Description outside anyschema namespace will end up in Field metadata
        }
    )
    username: str = PydanticField(json_schema_extra={"anyschema": {"nullable": True}})
    email: str | None


class Product(BaseModel):
    name: str | None = PydanticField(
        json_schema_extra={
            "anyschema": {"nullable": False, "description": "Product name"},
            "max_length": 100,
        }
    )
    price: float = PydanticField(
        json_schema_extra={
            "anyschema": {"nullable": True},
            "currency": "USD",
            "min": 0,
        }
    )


def test_nw_schema_to_pyspark(pyspark_session: SparkSession, nw_schema: Schema) -> None:  # noqa: ARG001
    unsupported_dtypes = {
        "categorical",
        "decimal",
        "duration",
        "enum",
        "int128",
        "object",
        "time",
        "uint128",
        "uint64",
        "uint32",
        "uint16",
        "uint8",
        "unknown",
    }

    model = Schema({k: v for k, v in nw_schema.items() if k not in unsupported_dtypes})
    anyschema = AnySchema(spec=model)
    spark_schema = anyschema.to_pyspark()

    assert isinstance(spark_schema, types.StructType)

    names_and_dtypes = (
        ("array", types.ArrayType(types.IntegerType())),
        ("boolean", types.BooleanType()),
        ("date", types.DateType()),
        ("datetime", types.TimestampNTZType()),
        ("float32", types.FloatType()),
        ("float64", types.DoubleType()),
        ("int8", types.ByteType()),
        ("int16", types.ShortType()),
        ("int32", types.IntegerType()),
        ("int64", types.LongType()),
        ("list", types.ArrayType(types.FloatType())),
        ("string", types.StringType()),
        (
            "struct",
            types.StructType(
                fields=[
                    types.StructField("field_1", types.StringType(), nullable=True, metadata=None),
                    types.StructField("field_2", types.BooleanType(), nullable=True, metadata=None),
                ]
            ),
        ),
    )

    for field, (name, dtype) in zip(spark_schema, names_and_dtypes, strict=True):
        assert field.name == name
        assert field.dataType == dtype
        assert field.nullable is False
        assert field.metadata == {}


@pytest.mark.parametrize(
    ("spec", "expected_nullable"),
    [
        ({"id": int, "name": str, "email": None | str}, (False, False, True)),
        (User, (False, True, True)),
        (Product, (False, True)),
    ],
)
def test_to_pyspark_nullable_flags(
    pyspark_session: SparkSession,  # noqa: ARG001
    spec: Spec,
    expected_nullable: tuple[bool, ...],
) -> None:
    schema = AnySchema(spec=spec)
    spark_schema = schema.to_pyspark()

    for field, nullable in zip(spark_schema, expected_nullable, strict=True):
        assert field.nullable is nullable


@pytest.mark.parametrize(
    ("spec", "expected_metadata"),
    [
        ({"id": int, "name": str, "email": None | str}, (None, None, None)),
        (User, ({"description": "User ID"}, None, None)),
        (Product, ({"max_length": 100}, {"currency": "USD", "min": 0})),
    ],
)
def test_to_pyspark_with_metadata(
    pyspark_session: SparkSession,  # noqa: ARG001
    spec: Spec,
    expected_metadata: tuple[dict[str, Any], ...],
) -> None:
    schema = AnySchema(spec=spec)
    spark_schema = schema.to_pyspark()

    for field, _metadata in zip(spark_schema, expected_metadata, strict=True):
        assert field.metadata == (_metadata or {})


def test_to_pyspark_without_time_zone_does_not_start_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from pyspark.sql import SparkSession

    monkeypatch.setattr(SparkSession.Builder, "getOrCreate", lambda _: pytest.fail("Spark session was started"))
    spec = Schema({"dt": nw.Datetime("us"), "nested": nw.List(nw.Struct({"x": nw.Int64()}))})

    spark_schema = AnySchema(spec=spec).to_pyspark()

    assert [field.dataType for field in spark_schema] == [
        types.TimestampNTZType(),
        types.ArrayType(types.StructType([types.StructField("x", types.LongType())])),
    ]


def test_to_pyspark_nested_time_zone(pyspark_session: SparkSession) -> None:  # noqa: ARG001
    spec = Schema({"ts": nw.List(nw.Datetime("us", time_zone="UTC"))})

    spark_schema = AnySchema(spec=spec).to_pyspark()

    assert spark_schema["ts"].dataType == types.ArrayType(types.TimestampType())


def test_to_pyspark_map() -> None:
    spark_schema = AnySchema(spec=Schema({"m": nw.Map(nw.String(), nw.Int64())})).to_pyspark()

    assert spark_schema["m"].dataType == types.MapType(types.StringType(), types.LongType())


def test_to_pyspark_time_zone_in_map(pyspark_session: SparkSession) -> None:  # noqa: ARG001
    utc = nw.Datetime("us", time_zone="UTC")

    value_schema = AnySchema(spec=Schema({"m": nw.Map(nw.String(), utc)})).to_pyspark()
    key_schema = AnySchema(spec=Schema({"m": nw.Map(utc, nw.String())})).to_pyspark()

    assert value_schema["m"].dataType == types.MapType(types.StringType(), types.TimestampType())
    assert key_schema["m"].dataType == types.MapType(types.TimestampType(), types.StringType())


@pytest.mark.parametrize(
    "dtype",
    [
        nw.Float16(),
        nw.Map(nw.String(), nw.Float16()),
        nw.Enum(["a"]),
        nw.Object(),
        nw.Unknown(),
        nw.Map(nw.String(), nw.Object()),
        nw.Datetime("ns"),
        nw.List(nw.Datetime("ms")),
    ],
)
def test_to_pyspark_unsupported_dtype_raises(dtype: nw.dtypes.DType) -> None:
    schema = AnySchema(spec=Schema({"x": dtype}))

    with pytest.raises(UnsupportedDTypeError, match=r"has no PySpark equivalent \(field 'x'\)"):
        schema.to_pyspark()
