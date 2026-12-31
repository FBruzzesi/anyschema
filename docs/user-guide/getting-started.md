# Getting Started

This guide will help you get started with `anyschema` and explore its core functionality.

## Basic Usage

`anyschema` accepts specifications in multiple formats including Pydantic models, SQLAlchemy tables, TypedDict,
dataclasses, attrs classes, JSON Schema objects, and plain Python dicts (and more to come, see
[anyschema#11](https://github.com/FBruzzesi/anyschema/issues/11)).

Let's explore each approach and when to use it.

### With Pydantic Models

The most common way to use anyschema is with Pydantic models:

```python exec="true" source="above" session="basic-pydantic"
from anyschema import AnySchema
from pydantic import BaseModel


class User(BaseModel):
    id: int
    username: str
    email: str
    is_active: bool


schema = AnySchema(spec=User)
```

Convert to different schema formats:

=== "pyarrow"

    ```python exec="true" source="above" result="python" session="basic-pydantic"
    print(schema.to_arrow())
    ```

=== "polars"

    ```python exec="true" source="above" result="python" session="basic-pydantic"
    print(schema.to_polars())
    ```

=== "pandas"

    ```python exec="true" source="above" result="python" session="basic-pydantic"
    print(schema.to_pandas())
    ```

=== "duckdb"

    ```python exec="true" source="above" result="python" session="basic-pydantic"
    print(schema.to_duckdb())
    ```

=== "ibis"

    ```python exec="true" source="above" result="python" session="basic-pydantic"
    print(schema.to_ibis())
    ```

The `AnySchema` object also provides access to detailed field information through the `fields` attribute:

```python exec="true" source="above" result="python" session="basic-pydantic"
print(schema.fields["id"])
```

You can also provide field descriptions and other metadata. For Pydantic models, the `description` parameter of
`Field()` is automatically extracted:

```python exec="true" source="above" result="python" session="basic-pydantic-description"
from anyschema import AnySchema
from pydantic import BaseModel, Field


class Product(BaseModel):
    id: int = Field(description="Unique product identifier")
    name: str = Field(description="Product name")
    price: float = Field(description="Product price in USD")


schema = AnySchema(spec=Product)
for field_name, field in schema.fields.items():
    print(f"{field_name}: {field.description!r}")
```

See [Metadata](metadata.md#the-anyfield-class) for more details on the `AnyField` class and [supported metadata keys](metadata.md#supported-metadata-keys).

### With TypedDict

You can use `TypedDict` for a lightweight way to define typed structures:

```python exec="true" source="above" result="python" session="basic-typeddict"
from anyschema import AnySchema
from typing_extensions import TypedDict


class User(TypedDict):
    id: int
    username: str
    email: str
    is_active: bool


schema = AnySchema(spec=User)
print(schema.to_arrow())
```

### With dataclasses

You can also use plain Python dataclasses

```python exec="true" source="above" result="python" session="basic-dataclass"
from anyschema import AnySchema
from dataclasses import dataclass


@dataclass
class User:
    id: int
    username: str
    email: str
    is_active: bool


schema = AnySchema(spec=User)
print(schema.to_arrow())
```

### With attrs classes

[attrs](https://www.attrs.org/en/stable/) provides a powerful way to write classes with less boilerplate:

```python exec="true" source="above" result="python" session="basic-attrs"
from anyschema import AnySchema
from attrs import define


@define
class User:
    id: int
    username: str
    email: str
    is_active: bool


schema = AnySchema(spec=User)
print(schema.to_arrow())
```

### With SQLAlchemy Tables

[SQLAlchemy](https://www.sqlalchemy.org/) provides powerful ORM and Core table definitions that can be used directly:

=== "ORM (DeclarativeBase)"

    ```python exec="true" source="above" result="python" session="basic-sqlalchemy-orm"
    from anyschema import AnySchema
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
    from sqlalchemy import String


    class Base(DeclarativeBase):
        pass


    class User(Base):
        __tablename__ = "user"

        id: Mapped[int] = mapped_column(primary_key=True)
        username: Mapped[str] = mapped_column(String(50))
        email: Mapped[str]
        is_active: Mapped[bool]


    schema = AnySchema(spec=User)
    print(schema.to_arrow())
    ```

=== "Core (Table)"

    ```python exec="true" source="above" result="python" session="basic-sqlalchemy-core"
    from anyschema import AnySchema
    from sqlalchemy import Table, Column, Integer, String, Boolean, MetaData


    metadata = MetaData()
    user_table = Table(
        "user",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("username", String(50)),
        Column("email", String(100)),
        Column("is_active", Boolean),
    )

    schema = AnySchema(spec=user_table)
    print(schema.to_arrow())
    ```

SQLAlchemy support covers numeric types, strings, dates, intervals, binary data, JSON, UUIDs, `Enum`, `ARRAY`, and
the PostgreSQL types `INTERVAL`, `INET`, `CIDR`, `MACADDR` and `HSTORE` (as `Map(String, String)`). Three mappings to
know:

* `ARRAY(..., dimensions=N)` becomes `N` nested `List`s (`dimensions` is the nesting depth, not a length).
* `Enum` uses the labels SQLAlchemy stores: member names by default, or member values with `values_callable`.
* A `TypeDecorator` is parsed as its implementation type (`impl`).

```python exec="true" source="above" result="python" session="sqlalchemy-types"
import enum

from anyschema import AnySchema
from sqlalchemy import ARRAY, Column, Enum, Integer, MetaData, String, Table, TypeDecorator


class Color(enum.Enum):
    RED = "r"
    BLUE = "b"


class Email(TypeDecorator[str]):
    impl = String(100)
    cache_ok = True


table = Table(
    "example",
    MetaData(),
    Column("matrix", ARRAY(Integer, dimensions=2)),
    Column("color", Enum(Color)),
    Column("email", Email()),
)

print(AnySchema(spec=table).to_polars())
```

### With Python Mappings

You can also use plain Python mappings (such as dictionaries):

```python exec="true" source="above" result="python" session="basic-mapping"
from anyschema import AnySchema

spec = {
    "id": int,
    "username": str,
    "email": str,
    "is_active": bool,
}

schema = AnySchema(spec=spec)
print(schema.to_arrow())
```

### With Sequence of Tuples

Or use a sequence of `(name, type)` tuples:

```python exec="true" source="above" result="python" session="basic-sequence"
from anyschema import AnySchema

spec = [
    ("id", int),
    ("username", str),
    ("email", str),
    ("is_active", bool),
]

schema = AnySchema(spec=spec)
print(schema.to_polars())
```

### With JSON Schema

You can build a schema directly from a [JSON Schema](https://json-schema.org/) object, such as the output of
`pydantic.BaseModel.model_json_schema()`. This is handy when the original model classes are no longer available at
runtime but their JSON Schema is:

```python exec="true" source="above" result="python" session="basic-jsonschema"
from anyschema import AnySchema

spec = {
    "type": "object",
    "properties": {
        "id": {"type": "integer"},
        "username": {"type": "string"},
        "email": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "age": {"type": "integer", "exclusiveMinimum": 0},
        "address": {"$ref": "#/$defs/Address"},
    },
    "$defs": {
        "Address": {
            "type": "object",
            "properties": {"street": {"type": "string"}, "zipcode": {"type": "integer"}},
        }
    },
}

schema = AnySchema(spec=spec)
print(schema.to_arrow())
```

Local `$ref`s (including a root `$ref`), `allOf`, nested objects, arrays, enums and integer bounds are supported, so
`exclusiveMinimum: 0` turns `age` into an unsigned integer. An object without `properties` becomes a `Map` when
it has `additionalProperties` or `patternProperties`, and an empty `Struct` otherwise. `Map` keys are `String`, or the
dtype that `propertyNames` describes. A field is nullable
only when its own schema allows `null` (a `null` in `items` makes only the elements nullable), and the `required`
keyword is ignored. `anyschema` metadata applies when it is set on the property itself: inside a `$defs` entry it is
ignored, as for a nested model. A recursive `$ref` raises `UnsupportedDTypeError`, as a self-referencing model does (see
[Recursive definitions](#recursive-definitions)). To start from a raw JSON document, decode it with `json.loads` first.

!!! note "Differences from the original Pydantic model"

    A JSON Schema carries less information than the model it came from. The examples below assume the default
    `mode="validation"`: `mode="serialization"` emits `Decimal` as a plain string, which becomes `String`.

    Different dtype:

    | Model field | From the model | From its JSON Schema |
    |-------------|----------------|----------------------|
    | `Annotated[int, Field(ge=0, lt=100)]` inside `Optional[...]` or `list[...]` | `Int64` | `UInt8` (bounds apply) |
    | `Flag`, `IntFlag` | `Int64` | smallest int dtype that fits the members |
    | `SecretBytes`, `Base64Bytes` | `Binary` | `String` |
    | `Literal[b"x"]` | `Binary` | `Enum` of strings |
    | `Json[T]` | dtype of `T` | `String` |
    | `Enum` with `date` values | `Date` | `Enum` of ISO strings |
    | `Literal[Color.RED]` | `Enum` of all `Color` values | `Enum` of `"red"` |
    | nested `RootModel[T]` | `Struct` with a `root` field | dtype of `T` |
    | `NamedTuple` with one item type | `List(Object)` | `Array` |
    | `dict[K, V]` with `int`, `float`, `bool`, `Decimal`, `tuple` or `Literal[1]` keys | `Map(K, V)` | `Map(String, V)` |
    | `dict[K, V]` with string `Literal`, `Enum`, date, time or `bytes` keys and Pydantic < 2.10.3 | `Map(K, V)` | `Map(String, V)` |
    | bare `dict` | `Struct({})` | `Map(String, Object)` (`Struct({})` with Pydantic < 2.11) |
    | `dict[str, Any]` with Pydantic < 2.11 | `Map(String, Object)` | `Struct({})` |

    Raises on one side only:

    - `ByteSize` and a `NamedTuple` with mixed item types raise from the JSON Schema.
    - `float | str` (read as `Decimal`), `Literal[1, 2.5]` (`Float64`, as JSON does not tell `1` from `1.0`) and
        `set[T]` (`List`) raise from the model.
    - `dict` keys that are nullable or `Any` raise from the model and become `String` from the JSON Schema.
    - `AwareDatetime` raises from the model and becomes a `Datetime` without time zone from the JSON Schema. Set
        `time_zone` through `json_schema_extra={"anyschema": {...}}` to keep it.

    Different names and metadata:

    - `model_json_schema()` names fields by their alias. Pass `by_alias=False` to keep the Python field names.
    - Custom `json_schema_extra` keys outside `anyschema`/`x-anyschema` are not read into the field metadata.
    - Pydantic does not write [`WithAnySchema`][anyschema.WithAnySchema] markers to the JSON Schema. Use
        `json_schema_extra={"anyschema": {...}}` to keep that metadata.

Each property subschema is converted by the [`JsonSchemaStep`][api-jsonschema-step] parser step, which recurses
through the pipeline for nested subschemas. To customize how a fragment is converted (e.g. map
`{"type": "string", "format": "uuid"}` to a different dtype), add a [custom parser step](advanced.md) that handles
that mapping and returns `None` otherwise.

#### Recursive definitions

A definition that contains itself, directly or through other definitions, has no finite dtype. Its `$ref` is not inlined:
the parser steps receive it as is, for example `{"$ref": "#/$defs/Node"}`, and `JsonSchemaStep` raises
`UnsupportedDTypeError`. The rest of the field is still converted, so an array of nodes reaches the steps as
`{"type": "array", "items": {"$ref": "#/$defs/Node"}}`.

To convert such a schema, set the field `dtype` in its metadata, or handle the `$ref` in a custom step. Check the
`"$ref"` key rather than the whole mapping, which can hold other keywords such as `title`. This step stores each child
node as a string:

```python exec="true" source="above" result="python" session="recursive-jsonschema"
import narwhals as nw

from anyschema import AnySchema
from anyschema.parsers import ParserPipeline, ParserStep


class NodeAsStringStep(ParserStep):
    def parse(self, input_type, constraints, metadata):
        if isinstance(input_type, dict) and input_type.get("$ref") == "#/$defs/Node":
            return nw.String()
        return None


spec = {
    "$ref": "#/$defs/Node",
    "$defs": {
        "Node": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "children": {"type": "array", "items": {"$ref": "#/$defs/Node"}},
            },
        }
    },
}

schema = AnySchema(spec=spec, pipeline=ParserPipeline.from_auto(NodeAsStringStep()))
print(schema.to_arrow())
```

## Understanding nullability

One of the key features of `anyschema` is accurate nullability tracking:

* When you declare a field as `str`, it's non-nullable.
* When you declare it as `str | None` (or `Optional[str]`), it's nullable.
* When you declare it as `list[str | None]`, it's non-nullable: only its elements can be null.

This distinction is especially valuable when working with PyArrow, which supports `not null` constraints:

```python exec="true" source="above" result="python" session="nullability-intro"
from pydantic import BaseModel
from anyschema import AnySchema
import pyarrow as pa


class User(BaseModel):
    name: str  # Non-nullable
    email: str | None  # Nullable


users = [
    User(name="Alice", email="alice@example.com"),
    User(name="Bob", email=None),
]

# Without anyschema: both fields nullable (PyArrow default)
default_table = pa.Table.from_pylist([user.model_dump() for user in users])
print("Default PyArrow schema: both fields are nullable")
print(default_table.schema)

# With anyschema: explicit nullability from type annotations
schema = AnySchema(spec=User)
explicit_table = pa.Table.from_pylist(
    [user.model_dump() for user in users],
    schema=schema.to_arrow(),
)
print("\nWith anyschema: name is not nullable, email is")
print(explicit_table.schema)
```

Notice how `name` is now marked as `not null`, accurately reflecting the constraint from your Pydantic model!

This also means that if you try to validate data with `name=None`, Pydantic will reject it:

```python exec="true" source="above" result="python" session="nullability-intro"
try:
    User(name=None, email="nobody@example.com")
except Exception as e:
    print(f"Validation error: {e}")
```

See the [Metadata guide](metadata.md#nullable) for more details on nullable semantics and how to override
type-based inference.

## Nested Types

You can use nested structures with Pydantic models, TypedDict, dataclasses, or attrs classes:

=== "Pydantic"

    ```python exec="true" source="above" session="nested-pydantic"
    from anyschema import AnySchema
    from pydantic import BaseModel


    class Address(BaseModel):
        street: str
        city: str
        country: str


    class Person(BaseModel):
        name: str
        age: int
        addresses: list[Address]


    schema = AnySchema(spec=Person)
    pa_schema = schema.to_arrow()
    print(pa_schema)
    ```

=== "TypedDict"

    ```python exec="true" source="above" result="python" session="nested-typeddict"
    from anyschema import AnySchema
    from typing_extensions import TypedDict


    class Address(TypedDict):
        street: str
        city: str
        country: str


    class Person(TypedDict):
        name: str
        age: int
        addresses: list[Address]


    schema = AnySchema(spec=Person)
    pa_schema = schema.to_arrow()
    print(pa_schema)
    ```

=== "dataclasses"

    ```python exec="true" source="above" result="python" session="nested-dataclass"
    from dataclasses import dataclass

    from anyschema import AnySchema


    @dataclass
    class Address:
        street: str
        city: str
        country: str


    @dataclass
    class Person:
        name: str
        age: int
        addresses: list[Address]


    schema = AnySchema(spec=Person)
    pa_schema = schema.to_arrow()
    print(pa_schema)
    ```

=== "attrs"

    ```python exec="true" source="above" result="python" session="nested-attrs"
    from anyschema import AnySchema
    from attrs import define


    @define
    class Address:
        street: str
        city: str
        country: str


    @define
    class Person:
        name: str
        age: int
        addresses: list[Address]


    schema = AnySchema(spec=Person)
    pa_schema = schema.to_arrow()
    print(pa_schema)
    ```

As you can see, a field (`addresses`) that contains a nested structure is correctly represented as a nested struct in
the schema.

## Mappings and `Any`

Typed mappings become a `Map` dtype: `dict[K, V]`, `Mapping[K, V]`, `MutableMapping[K, V]`, `OrderedDict[K, V]` and
`defaultdict[K, V]` give `Map(K, V)`, and `Counter[K]` gives `Map(K, Int64)`. A bare `dict` or `Mapping` has no key or
value type, so it gives an empty `Struct`. `Any` (and `object`) gives `Object`.

* Map keys cannot be null or `Object`: `dict[str | None, int]` and `dict[Any, int]` raise `UnsupportedDTypeError`.
    Values can: `dict[str, int | None]` gives `Map(String, Int64)`, and the field itself stays non-nullable.
* Keys and values must be supported types themselves: `dict[str, int | str]` raises, as `list[int | str]` does.
* Constraints on a mapping field describe the mapping, not its items. To constrain keys or values, annotate `K` or `V`.

```python exec="true" source="above" result="python" session="mappings"
from typing import Annotated, Any

from anyschema import AnySchema
from annotated_types import Ge
from pydantic import BaseModel


class Inventory(BaseModel):
    stock: dict[str, Annotated[int, Ge(0)]]
    attributes: dict[str, Any]
    extra: dict


print(AnySchema(spec=Inventory).to_polars())
```

Not every backend supports every dtype: polars needs version 1.18 for `Int128`, 1.34 for `UInt128`, 1.36 for
`Float16` and 2.0 for `Map`, and DuckDB and PySpark have no `Float16`. These raise `UnsupportedDTypeError`.
`Object` (from `Any`) works in polars at any depth and in pandas only at the top level. DuckDB, Ibis and PySpark raise
`UnsupportedDTypeError` for it. PyArrow, and pandas for a nested `Object` such as `dict[str, Any]`, raise
`NotImplementedError`. PyArrow and pandas raise `UnsupportedDTypeError` for `Int128`, `UInt128` and `Unknown`.

## Working with (Integer) Constraints

Constraints are processed by the [`AnnotatedTypesStep`][api-annotated-types-step]

parser step, which refines types based on their metadata.
The following examples demonstrate how constraints are handled.

Pydantic's constrained integer types are automatically converted to appropriate unsigned or signed integers:

```python exec="true" source="above" result="python" session="integer-constraints"
from anyschema import AnySchema
from pydantic import BaseModel, PositiveInt, NonNegativeInt


class Metrics(BaseModel):
    count: PositiveInt
    offset: NonNegativeInt
    delta: int


schema = AnySchema(spec=Metrics)
arrow_schema = schema.to_arrow()
print(arrow_schema)
```

### Using Annotated Types

You can also use `typing.Annotated` with constraint metadata:

```python exec="true" source="above" result="python" session="annotated-types"
from typing import Annotated
from anyschema import AnySchema
from pydantic import BaseModel, Field


class Product(BaseModel):
    name: str
    price: Annotated[float, Field(gt=0)]  # Price must be positive
    quantity: Annotated[int, Field(ge=0, lt=100)]  # Quantity must be non-negative, and say we limit it to <100


schema = AnySchema(spec=Product)
print(schema.to_polars())
```

Bounds can be fractional: `Gt(-1.5)` allows `-1`, so it gives a signed integer.

### Overriding dtypes and metadata with `Annotated`

The [`WithAnySchema`][anyschema.WithAnySchema] marker sets a field dtype and metadata directly in the annotation,
for any spec (including TypedDict and plain dicts):

```python exec="true" source="above" result="python" session="annotated-markers-intro"
from typing import Annotated

from anyschema import AnySchema, WithAnySchema

schema = AnySchema(
    spec={
        "id": Annotated[int, WithAnySchema(dtype="Int32")],
        "email": Annotated[str, WithAnySchema(unique=True)],
    }
)
print(schema.to_polars())
print(schema.fields["email"].unique)
```

See [Annotated markers](metadata.md#annotated-markers) for composition, conflict and nullability rules.

## Enums and literals

Dataframe `Enum` dtypes hold strings, so only an `Enum` subclass or a `Literal` whose values are all strings becomes an
`Enum` dtype. Int values get the smallest integer dtype that fits them, the same way [integer bounds](#using-annotated-types)
do: `IntEnum` members `200` and `404` give `UInt16`, `Literal[1, 3]` gives `UInt8`. Other values get the dtype of their
type: `Literal[True, False]` gives `Boolean`. `Flag` and `IntFlag` enums give `Int64`, because their members combine
into values that are not listed (`READ | WRITE`).

```python exec="true" source="above" result="python" session="enums-literals"
from enum import Enum, IntEnum
from typing import Literal
from anyschema import AnySchema


class Color(str, Enum):
    RED = "red"
    BLUE = "blue"


class HttpStatus(IntEnum):
    OK = 200
    NOT_FOUND = 404


schema = AnySchema(
    spec={
        "color": Color,
        "status": HttpStatus,
        "size": Literal["S", "M", None],
        "retries": Literal[1, 3],
    }
)
print(schema.to_polars())
```

A `None` value makes the field nullable: `Literal["S", "M", None]` works like `Optional[Literal["S", "M"]]`. This
holds at the field level only: `list[Literal["S", None]]` is not nullable, only its elements are.

An `Enum` or `Literal` whose values mix types (`Literal["a", 1]`) raises `UnsupportedDTypeError`. Set the dtype
explicitly with `{"anyschema": {"dtype": ...}}` field metadata (see [metadata](metadata.md)).

## Supported Pydantic Types

Dataframe schemas cannot express Pydantic's validation rules, so anyschema maps each Pydantic type to the dtype of
the value it holds. The mapping is the same for every Pydantic 2.x release, although some types only exist in newer
releases.

`uuid.UUID`, `pathlib` paths and `ipaddress` types map to `String` in any spec, not only in Pydantic models.

### pydantic.types

| Pydantic Type | Narwhals DType |
|---------------|----------------|
| `SecretStr` | `String` |
| `SecretBytes` | `Binary` |
| `FilePath`, `DirectoryPath`, `NewPath` | `String` |
| `UUID1` to `UUID8` | `String` |
| `PositiveInt`, `NonNegativeInt` | `UInt64` |
| `NegativeInt`, `NonPositiveInt` | `Int64` |
| `PositiveFloat`, `NegativeFloat`, etc. | `Float64` |
| `StrictStr`, `StrictBytes` | `String`, `Binary` |

See the [Pydantic types reference](https://docs.pydantic.dev/latest/api/types/) and
[Working with (Integer) Constraints](#working-with-integer-constraints) for how other integer bounds are mapped.

### pydantic.networks

| Pydantic Type | Narwhals DType |
|---------------|----------------|
| `AnyUrl`, `HttpUrl`, `AnyHttpUrl`, `WebsocketUrl`, `FileUrl`, `FtpUrl`, etc. | `String` |
| `PostgresDsn`, `MySQLDsn`, `RedisDsn`, etc. | `String` |
| `EmailStr`, `NameEmail` | `String` |
| `IPvAnyAddress`, `IPvAnyInterface`, `IPvAnyNetwork` | `String` |

See the [Pydantic networks reference](https://docs.pydantic.dev/latest/api/networks/).

### pydantic-extra-types

| Pydantic Type | Narwhals DType |
|---------------|----------------|
| `Color` | `String` |
| `Latitude`, `Longitude` | `Float64` |
| `CountryAlpha2`, `CountryAlpha3`, etc. | `String` |
| `PhoneNumber`, `Currency`, `MacAddress`, `ISBN` | `String` |
| `LanguageAlpha2`, `LanguageName`, `TimeZoneName` | `String` |

`Color` here is `pydantic_extra_types.color.Color`. The deprecated `pydantic.color.Color` is not supported.
See the [pydantic-extra-types repository](https://github.com/pydantic/pydantic-extra-types).

### Example with Network Types

```python exec="true" source="above" result="python" session="network-types"
from anyschema import AnySchema
from pydantic import BaseModel, SecretStr
from pydantic.networks import HttpUrl, PostgresDsn


class ServerConfig(BaseModel):
    name: str
    homepage: HttpUrl
    database_url: PostgresDsn
    api_key: SecretStr


schema = AnySchema(spec=ServerConfig)
print(schema.to_arrow())
```

## Using Narwhals Directly

You can also work with Narwhals schemas directly (and pass them to `AnySchema`, which acts as a no-op in this case):

```python exec="true" source="above" session="narwhals"
from narwhals.schema import Schema
import narwhals as nw
from anyschema import AnySchema

# Create a Narwhals schema
nw_schema = Schema(
    {
        "id": nw.Int64(),
        "name": nw.String(),
        "scores": nw.List(nw.Float64()),
    }
)

schema = AnySchema(spec=nw_schema)
```

## Pandas output format

!!! abstract "pandas schema"
    Unlike pyarrow and polars, pandas does not have a native schema representation.
    Therefore our output is a dictionary mapping column names to dtypes.

<!-- rumdl-disable MD005 -->
!!! warning "pandas multiple `dtype_backend`'s"
    pandas supports multiple dtype backends that affect types nullability:

    - `None` (default): Uses standard NumPy dtypes (not nullable).
    - `"numpy_nullable"`* Uses pandas nullable dtypes (e.g., `Int64` instead of `int64`).
    - `"pyarrow"`: Uses PyArrow-backed dtypes (better performance, native nullable support).

    You can specify which backend to use via the `dtype_backend` parameter, either for all fields together, or for each
    field individually.

<!-- rumdl-enable MD005 -->

Let's see it in practice:

```python exec="true" source="above" result="python" session="pandas-format"
from anyschema import AnySchema
from pydantic import BaseModel, PositiveInt, NonNegativeInt


class Metrics(BaseModel):
    count: PositiveInt
    offset: NonNegativeInt
    delta: int


schema = AnySchema(spec=Metrics)
pd_schema = schema.to_pandas(
    dtype_backend=(
        "pyarrow",  # `count` will be mapped to a pyarrow dtype
        "numpy_nullable",  # `offset` will be mapped to a pandas nullable numpy dtype
        None,  # `delta` will be mapped to the default pandas numpy dtype
    )
)
print(pd_schema)
```

## DuckDB output format

!!! abstract "duckdb schema"
    DuckDB has no schema object either, so `to_duckdb()` returns a dictionary mapping column names to `DuckDBPyType`
    objects. DuckDB types carry no nullability or metadata, so only data types are converted.

!!! warning "Timezone-aware datetimes"
    DuckDB stores the time zone on the connection, not on the type. Every timezone-aware datetime becomes
    `TIMESTAMPTZ`, whatever its time zone, and only microsecond precision is supported.

Categorical, Float16, Object and Unknown dtypes have no DuckDB equivalent and raise `UnsupportedDTypeError`, also
when nested inside a List, Array, Struct or Map.

```python exec="true" source="above" result="python" session="duckdb-format"
from datetime import datetime

import duckdb
from anyschema import AnySchema
from pydantic import BaseModel, Field


class Event(BaseModel):
    id: int
    tags: list[str]
    created_at: datetime
    updated_at: datetime = Field(json_schema_extra={"anyschema": {"time_zone": "Europe/Rome"}})


schema = AnySchema(spec=Event)
duckdb_schema = schema.to_duckdb()
print(duckdb_schema)

columns = ", ".join(f"{name} {dtype}" for name, dtype in duckdb_schema.items())
con = duckdb.connect()
con.sql(f"CREATE TABLE events ({columns})")
print(con.sql("DESCRIBE events"))
```

## Ibis output format

!!! abstract "ibis schema"
    `to_ibis()` returns an `ibis.Schema`. Each field keeps its nullability, and non-nullable types print with a
    leading `!`. Nested element and struct field types are always nullable. Field metadata is dropped, because Ibis
    schemas cannot store it.

Int128, UInt128, Categorical, Enum, Object and Unknown dtypes have no Ibis equivalent and raise
`UnsupportedDTypeError`, also when nested inside a List, Array, Struct or Map.

```python exec="true" source="above" result="python" session="ibis-format"
from datetime import datetime

import ibis
from anyschema import AnySchema
from pydantic import BaseModel


class Event(BaseModel):
    id: int
    tags: list[str]
    created_at: datetime
    note: str | None


schema = AnySchema(spec=Event)
ibis_schema = schema.to_ibis()
print(ibis_schema)

events = ibis.table(ibis_schema, name="events")
print(ibis.to_sql(events.select("id", "note"), dialect="duckdb"))
```

## Error Handling

anyschema will raise exceptions for unsupported types:

```python
from anyschema import AnySchema

try:
    # This will fail - set is not supported
    schema = AnySchema(spec={"invalid": set})
    arrow_schema = schema.to_arrow()
except NotImplementedError as e:
    print(f"Error: {e}")
    # Error: No parser in the pipeline could handle type: builtins.set
```

For Union types with more than two members (excluding None), an error is raised:

```python
from anyschema import AnySchema
from anyschema.exceptions import UnsupportedDTypeError

try:
    # Union[int, str, float] is not supported
    schema = AnySchema(spec={"field": int | str | float})
except UnsupportedDTypeError as e:
    print(f"Error: {e}")
```

[api-annotated-types-step]: ../api-reference/parsers.md#anyschema.parsers.annotated_types.AnnotatedTypesStep
[api-jsonschema-step]: ../api-reference/parsers.md#anyschema.parsers.JsonSchemaStep
