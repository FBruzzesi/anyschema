from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from importlib.metadata import version
from typing import Literal, Sequence

import attrs
import narwhals as nw
import pytest
from narwhals.utils import parse_version
from pydantic import AwareDatetime, BaseModel, Field, FutureDatetime, NaiveDatetime, PastDate, PastDatetime, PositiveInt
from pyspark.sql import SparkSession
from sqlalchemy import ARRAY, BigInteger, Boolean, Column, Date, DateTime, Float, Integer, MetaData, String, Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from anyschema.parsers import ParserPipeline

# SQLAlchemy 2.1 maps `Mapped[float]` to `Double` (was `Float` in 2.0)
SQLALCHEMY_GE_2_1 = parse_version(version("sqlalchemy")) >= (2, 1)


def json_object_schema(properties: dict[str, object], **extra: object) -> dict[str, object]:
    """Build a JSON Schema object with the given `properties` and extra top-level keywords."""
    return {"type": "object", "properties": properties, **extra}


@pytest.fixture(scope="session")
def auto_pipeline() -> ParserPipeline:
    """Fixture to get the auto pipeline."""
    return ParserPipeline("auto")


@pytest.fixture
def nw_schema() -> nw.Schema:
    return nw.Schema(
        {
            "array": nw.Array(nw.Int32(), 3),
            "boolean": nw.Boolean(),
            "categorical": nw.Categorical(),
            "date": nw.Date(),
            "datetime": nw.Datetime(),
            "decimal": nw.Decimal(),
            "duration": nw.Duration(),
            "enum": nw.Enum(["foo", "bar"]),
            "float32": nw.Float32(),
            "float64": nw.Float64(),
            "int8": nw.Int8(),
            "int16": nw.Int16(),
            "int32": nw.Int32(),
            "int64": nw.Int64(),
            "int128": nw.Int128(),
            "list": nw.List(nw.Float32()),
            "object": nw.Object(),
            "string": nw.String(),
            "struct": nw.Struct(fields=[nw.Field("field_1", nw.String()), nw.Field("field_2", nw.Boolean())]),
            "uint8": nw.UInt8(),
            "uint16": nw.UInt16(),
            "uint32": nw.UInt32(),
            "uint64": nw.UInt64(),
            "uint128": nw.UInt128(),
            "unknown": nw.Unknown(),
        }
    )


@pytest.fixture(scope="session")
def pyspark_session() -> SparkSession:
    return (
        SparkSession.builder.appName("unit-tests")
        .master("local[1]")
        .config("spark.ui.enabled", "false")
        .config("spark.default.parallelism", "1")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )


class PydanticStudent(BaseModel):
    name: str = Field(description="Student full name")
    date_of_birth: PastDate
    age: PositiveInt = Field(description="Student age in years")
    classes: list[str]
    has_graduated: bool


@pytest.fixture(scope="session")
def pydantic_student_cls() -> type[PydanticStudent]:
    return PydanticStudent


class PydanticEventWithTimeMetadata(BaseModel):
    """Pydantic model with datetime fields that have time metadata."""

    name: str
    created_at: datetime
    scheduled_at: datetime = Field(json_schema_extra={"anyschema": {"time_zone": "UTC"}})
    started_at: datetime = Field(json_schema_extra={"anyschema": {"time_unit": "ms"}})
    completed_at: datetime = Field(json_schema_extra={"anyschema": {"time_zone": "Europe/Berlin", "time_unit": "ns"}})


class PydanticSpecialDatetimeWithMetadata(BaseModel):
    """Pydantic model with special datetime types and metadata."""

    aware: AwareDatetime = Field(json_schema_extra={"anyschema": {"time_zone": "UTC"}})
    aware_ms: AwareDatetime = Field(json_schema_extra={"anyschema": {"time_zone": "Asia/Tokyo", "time_unit": "ms"}})
    naive_ms: NaiveDatetime = Field(json_schema_extra={"anyschema": {"time_unit": "ms"}})
    past_utc: PastDatetime = Field(json_schema_extra={"anyschema": {"time_zone": "UTC"}})
    future_ns: FutureDatetime = Field(json_schema_extra={"anyschema": {"time_unit": "ns"}})


class PydanticEventWithXAnyschema(BaseModel):
    """Pydantic model using x-anyschema prefix (OpenAPI compatibility)."""

    name: str
    created_at: datetime = Field(json_schema_extra={"x-anyschema": {"time_zone": "UTC"}})
    started_at: datetime = Field(json_schema_extra={"x-anyschema": {"time_unit": "ms"}})


@attrs.define
class AttrsAddress:
    street: str
    city: str


@attrs.define
class AttrsPerson:
    name: str
    age: int
    date_of_birth: date
    is_active: bool
    classes: list[str]
    grades: list[float]


@attrs.frozen
class AttrsPersonFrozen:
    name: str
    age: int
    date_of_birth: date


@attrs.define
class AttrsBase:
    foo: str
    bar: int


@attrs.define
class AttrsDerived(AttrsBase):
    baz: float


@attrs.define
class AttrsBookWithMetadata:
    title: str = attrs.field(metadata={"description": "Book title"})
    author: str = attrs.field(metadata={"max_length": 100})


@attrs.define
class AttrsPersonWithLiterals:
    username: str
    role: Literal["admin", "user", "guest"]
    status: Literal["active", "inactive", "pending"]


@attrs.define
class AttrsEventWithTimeMetadata:
    """Attrs class with datetime fields that have time metadata."""

    name: str
    created_at: datetime
    scheduled_at: datetime = attrs.field(metadata={"anyschema": {"time_zone": "UTC"}})
    started_at: datetime = attrs.field(metadata={"anyschema": {"time_unit": "ms"}})
    completed_at: datetime = attrs.field(metadata={"anyschema": {"time_zone": "Europe/Berlin", "time_unit": "ns"}})


@attrs.define
class AttrsEventWithXAnyschema:
    """Attrs class using x-anyschema prefix (OpenAPI compatibility)."""

    name: str
    created_at: datetime = attrs.field(metadata={"x-anyschema": {"time_zone": "UTC"}})
    started_at: datetime = attrs.field(metadata={"x-anyschema": {"time_unit": "ms"}})


class PydanticZipcode(BaseModel):
    zipcode: PositiveInt


@attrs.define
class AttrsAddressWithPydantic:
    street: str
    city: str
    zipcode: PydanticZipcode


@dataclass
class DataclassEventWithTimeMetadata:
    """Dataclass with datetime fields that have time metadata."""

    name: str = field(metadata={"anyschema": {"description": "Event name"}})
    created_at: datetime
    scheduled_at: datetime = field(metadata={"anyschema": {"time_zone": "UTC", "description": "Scheduled time"}})
    started_at: datetime = field(metadata={"anyschema": {"time_unit": "ms"}})
    completed_at: datetime = field(metadata={"anyschema": {"time_zone": "Europe/Berlin", "time_unit": "ns"}})


def create_missing_decorator_test_case() -> tuple[type, str]:
    """Create a test case for missing decorator inheritance issue.

    Returns:
        A tuple of (child_class, expected_error_message) for testing.
    """

    @attrs.define
    class Base:
        foo: str

    class ChildWithoutDecorator(Base):
        bar: int

    expected_msg = (
        "Class 'ChildWithoutDecorator' has annotations ('bar') that are not attrs fields. "
        "If this class inherits from an attrs class, you must also decorate it with @attrs.define "
        "or @attrs.frozen to properly define these fields."
    )

    return ChildWithoutDecorator, expected_msg


class SQLAlchemyBase(DeclarativeBase):
    pass


class SimpleUserORM(SQLAlchemyBase):
    __tablename__ = "simple_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str | None]


class UserWithTypesORM(SQLAlchemyBase):
    __tablename__ = "user_with_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    age: Mapped[int] = mapped_column(Integer, nullable=True)
    score: Mapped[float | None]


class ProductORM(SQLAlchemyBase):
    """ORM model with multiple field types for testing."""

    __tablename__ = "product_orm"
    id: Mapped[int] = mapped_column(primary_key=True, unique=True)
    name: Mapped[str]
    price: Mapped[float]
    in_stock: Mapped[bool]


class ComplexORM(SQLAlchemyBase):
    """ORM model with various column types for testing."""

    __tablename__ = "complex_orm"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    description: Mapped[str]
    age: Mapped[int]
    score: Mapped[float] = mapped_column(Float)
    is_active: Mapped[bool]
    created_at: Mapped[DateTime] = mapped_column(DateTime)
    birth_date: Mapped[Date] = mapped_column(Date)


# Core Table instances
sql_metadata = MetaData()

user_table = Table(
    "user",
    sql_metadata,
    Column[int]("id", Integer, primary_key=True, nullable=False, doc="Primary key"),
    Column[str]("name", String(50)),
    Column[int]("age", Integer, doc="User age"),
    Column[str]("email", String(100), nullable=True),
)

numeric_table = Table(
    "numeric_table",
    sql_metadata,
    Column[int]("int_col", Integer),
    Column[int]("bigint_col", BigInteger),
    Column[str]("string_col", String(100)),
    Column[float]("float_col", Float()),
)

complex_table = Table(
    "complex_table",
    sql_metadata,
    Column[int]("id", Integer, primary_key=True),
    Column[str]("name", String(50)),
    Column[str]("description", String),
    Column[int]("age", Integer),
    Column[float]("score", Float()),
    Column[bool]("is_active", Boolean),
    Column[datetime]("created_at", DateTime),
    Column[date]("birth_date", Date),
)

bigint_table = Table(
    "bigint_table",
    sql_metadata,
    Column[int]("id", BigInteger, primary_key=True),
    Column[int]("count", BigInteger),
)

array_list_table = Table(
    "array_list_table",
    sql_metadata,
    Column[int]("id", Integer, primary_key=True),
    Column[Sequence[str]]("tags", ARRAY(String)),
    Column[Sequence[float]]("scores", ARRAY(Float())),
)

array_fixed_table = Table(
    "array_fixed_table",
    sql_metadata,
    Column[int]("id", Integer, primary_key=True, unique=True),
    Column[Sequence[float]]("coordinates", ARRAY(Float(), dimensions=3)),
    Column[Sequence[int]]("matrix", ARRAY(Integer, dimensions=2)),
)

hstore_table = Table(
    "hstore_table",
    sql_metadata,
    Column[int]("id", Integer, primary_key=True),
    Column[dict[str, str | None]]("attributes", postgresql.HSTORE()),
)

# Tables with datetime metadata
event_table_with_time_metadata = Table(
    "event_with_time_metadata",
    sql_metadata,
    Column[int]("id", Integer, primary_key=True),
    Column[str]("name", String(100)),
    Column[datetime]("created_at", DateTime),  # No metadata
    Column[datetime]("scheduled_at", DateTime(timezone=True), info={"anyschema": {"time_zone": "UTC"}}),
    Column[datetime]("started_at", DateTime, info={"anyschema": {"time_unit": "ms"}}),
    Column[datetime](
        "completed_at",
        DateTime(timezone=True),
        info={"anyschema": {"time_zone": "Europe/Berlin", "time_unit": "ns"}},
    ),
)


# ORM model with datetime metadata
class EventORMWithTimeMetadata(SQLAlchemyBase):
    """ORM model with datetime fields that have time metadata."""

    __tablename__ = "event_orm_with_time_metadata"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    created_at: Mapped[DateTime] = mapped_column(DateTime)
    scheduled_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), info={"anyschema": {"time_zone": "UTC"}})
    started_at: Mapped[DateTime] = mapped_column(DateTime, info={"anyschema": {"time_unit": "ms"}})
    completed_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), info={"anyschema": {"time_zone": "Europe/Berlin", "time_unit": "ns"}}
    )


# Table with timezone-aware datetime (timezone=True)
event_table_with_tz_aware = Table(
    "event_with_tz_aware",
    sql_metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "timestamp_utc",
        DateTime(timezone=True),
        info={"anyschema": {"time_zone": "UTC"}},
    ),
    Column(
        "timestamp_berlin",
        DateTime(timezone=True),
        info={"anyschema": {"time_zone": "Europe/Berlin", "time_unit": "ms"}},
    ),
)
