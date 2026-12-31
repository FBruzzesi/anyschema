# Architecture

This page provides a deep dive into anyschema's internal design and architecture.
Understanding these concepts will help you extend anyschema and troubleshoot issues.

## TL;DR - Quick Summary

* `anyschema` uses a pipeline architecture with two main phases:

    1. Adapters normalize input specs (Pydantic, dict, etc.) into `(name, type, constraints, metadata)` tuples.
    2. Parser pipeline converts each type to a Narwhals dtype by running parser steps in sequence.

* Parser steps run in order and the first step to handle a type to Narwhals returns:

    1. `ForwardRefStep` - Resolves `ForwardRef('ClassName')`
    2. `UnionTypeStep` - Extracts non-None from `T | None`
    3. `AnnotatedStep` - Separates `Annotated[T, ...]` into type + metadata
    4. `AnnotatedTypesStep` - Refines types based on constraints (e.g., `PositiveInt` -> `UInt64`)
    5. `AttrsTypeStep` - Handles attrs classes
    6. `PydanticTypeStep` - Handles Pydantic-specific types
    7. `SQLAlchemyTypeStep` - Handles SQLAlchemy column types
    8. `JsonSchemaStep` - Converts JSON Schema subschemas (mappings)
    9. `PyTypeStep` - Fallback for standard Python types

* Key concepts:

    * Return `None` if your parser can't handle a type (lets next parser try).
    * Use `self.pipeline.parse(..., constraints=constraints, metadata=metadata)` for recursion (handles nested types
      like `list[YourType]`).
    * Pass metadata through when recursing (`metadata=metadata`).
    * Order matters - specialized parsers before general ones.

* To extend anyschema:

    * Create custom **parser steps** to handle new types.
    * Create custom **adapters** to support new schema formats.
    * See [Advanced Usage](user-guide/advanced.md) for examples.

## Overview

`anyschema` follows a pipeline architecture with two main components:

1. **Spec Adapters**: Convert input specifications into a normalized format.
    For specifications supported directly by anyschema there is no need to create custom adapters.
2. **Parser Pipeline**: A sequence of parser steps that convert types into Narwhals dtypes.

```mermaid
---
config:
  look: handDrawn
  theme: neutral
---
flowchart TD
    A[Input Specification] --> B[Spec Adapter]
    B --> C[ParserPipeline]
    C --> D[Narwhals Schema]
    D --> E[Output Format]

    NA["Pydantic Models<br/>Python mappings or sequences"]
    NB["pydantic_adapter<br/>into_ordered_dict_adapter"]
    NE["pyarrow, polars, pandas, duckdb, ibis or pyspark schema"]

    A -.-> NA
    B -.-> NB
    E -.-> NE

    C -.->|steps| P[Parser Steps]

    subgraph Pipeline["Parser Pipeline Steps"]
        P1[ForwardRefStep] --> P2[UnionTypeStep]
        P2 --> P3[AnnotatedStep]
        P3 --> P4[AnnotatedTypesStep]
        P4 --> P5[AttrsTypeStep]
        P5 --> P6[PydanticTypeStep]
        P6 --> P7[SQLAlchemyTypeStep]
        P7 --> P8[JsonSchemaStep]
        P8 --> P9[PyTypeStep]

        N1["Resolves forward references"]
        N2["Extracts non-None types"]
        N3["Separates base type from metadata"]
        N4["Refines types based on constraints"]
        N5["Handles attrs classes"]
        N6["Handles Pydantic-specific types"]
        N7["Handles SQLAlchemy column types"]
        N8["Converts JSON Schema subschemas"]
        N9["Fallback for standard Python types"]

        P1 -.-> N1
        P2 -.-> N2
        P3 -.-> N3
        P4 -.-> N4
        P5 -.-> N5
        P6 -.-> N6
        P7 -.-> N7
        P8 -.-> N8
        P9 -.-> N9
    end

    P -.-> P1

    style A fill:#e1f5ff
    style B fill:#fff4e6
    style C fill:#f3e5f5
    style D fill:#e8f5e9
    style E fill:#e1f5ff
    style NA fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style NB fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style NE fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style N1 fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style N2 fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style N3 fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style N4 fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style N5 fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style N6 fill:#fff,stroke:#999,stroke-dasharray: 5 5
    style P fill:#f3e5f5
```

## Core Components

### Spec Adapters

Spec adapters are functions that convert various input formats into a unified representation, namely an iterable of
`(name, type, constraints, metadata)` tuples.

See the [API Reference](api-reference/adapters.md) for detailed documentation.

### Parser Pipeline

The [`ParserPipeline`][api-parser-pipeline] orchestrates multiple parser steps, executing each step
in sequence until one successfully handles the type (or raises an error).

```python exec="true" source="above" result="python" session="parser-pipeline"
from anyschema.parsers import ParserPipeline, PyTypeStep

pipeline = ParserPipeline(steps=[PyTypeStep()])

dtype = pipeline.parse(int, constraints=(), metadata={})
print(dtype)
```

### Parser Steps

Each parser step is responsible for handling specific type patterns.
Steps inherit from the [`ParserStep`][api-parser-step] abstract base class.

| Step | Purpose | Handles | Order |
|------|---------|---------|-------|
| `ForwardRefStep` | Resolves forward references before any type inspection can happen | `ForwardRef('ClassName')` | Must be first |
| `UnionTypeStep` | Extracts non-None types from Optional/Union types (dataframe libraries don't have Union types) | `Union[T, None]`, `T | None`, `Optional[T]` | Early - simplifies downstream parsers |
| `AnnotatedStep` | Separates base types from their constraints/metadata for independent processing; applies the `dtype` of nested `WithAnySchema` markers | `Annotated[T, metadata1, ...]` | Before type-specific parsers |
| `AnnotatedTypesStep` | Refines types based on constraints (e.g., positive integers become unsigned types) | Types with `annotated_types` or Pydantic constraints | After `AnnotatedStep`, before type parsers |
| `PydanticTypeStep` | Handles Pydantic-specific types that need special processing beyond Python type inspection | Pydantic types like `FutureDate`, `HttpUrl`, `SecretStr` | After metadata extraction, before fallback |
| `JsonSchemaStep` | Converts JSON Schema (sub)schemas yielded by `jsonschema_adapter`, recursing through the pipeline for nested ones | Mappings such as `{"type": "integer", "minimum": 0}`, `anyOf`/`oneOf` with `null`, `enum`/`const` | Before `PyTypeStep` |
| `PyTypeStep` | Fallback parser for all standard Python types | Basic (`int`, `str`, `bool`), temporal (`date`, `datetime`), container (`list[T]`, `tuple[T, ...]`, bare `typing.List`), mapping (typed ones such as `dict[K, V]` become `Map`, bare ones an empty `Struct`), struct (`TypedDict`, dataclasses), `Any` and `object` as `Object`, enums (`Enum` and `Literal` with string values become `Enum`, int values the smallest int dtype that fits them, other values their own dtype; `Flag` enums give `Int64`), other (`Decimal`, `UUID`, `Path`, `ipaddress` types) | Must be last |

### Parser Order and Rationale

The order of parsers is critical:

```python
steps = (
    ForwardRefStep(),  # 1. Resolve forward references first, before any type inspection
    UnionTypeStep(),  # 2. Extract non-None types from Optional/Union, it simplifies all downstream parsers
    AnnotatedStep(),  # 3. Extract metadata from Annotated, it should happen before type-specific logic
    AnnotatedTypesStep(),  # 4. Refine types based on metadata in `annotated_types` library
    AttrsTypeStep(),  # 5. Handle attrs classes (only if attrs is installed)
    PydanticTypeStep(),  # 6. Handle Pydantic-specific types before falling back to Python types
    SQLAlchemyTypeStep(),  # 7. Handle SQLAlchemy column types (only if SQLAlchemy is installed)
    JsonSchemaStep(),  # 8. Convert JSON Schema subschemas, which are mappings rather than types
    PyTypeStep(),  # 9. The catch-all fallback for standard Python types
)
```

## Benefits of This Architecture

With this architecture we aim to achieve multiple goals at once:

* **Modularity**: Each parser has a single, well-defined responsibility.
* **Composability**: Parsers can be re-ordered, reused, mixed and matched.
* **Extensibility**: New parsers can be added without modifying existing code.
* **Recursion Simplification**: Union/Optional extraction happens once, simplifying other parsers.
* **Metadata Flow**: Metadata is preserved and passed through the pipeline.

## Creating Custom Components

This architecture is designed to be easily extensible and customizable, both in terms of adding new parser steps and
creating custom adapters.

### Adding Custom Parser Steps

You can extend the parser pipeline in two ways:

1. Using [`ParserPipeline.with_steps`][api-parser-pipeline] method (recommended): Extend the pipeline
    with custom steps:

    ```python
    from anyschema import AnySchema
    from anyschema.parsers import ParserPipeline, ParserStep
    import narwhals as nw


    class MyCustomStep(ParserStep):
        def parse(self, input_type, constraints, metadata):
            # Your custom parsing logic
            ...


    # Extend the auto pipeline with custom step
    custom_pipeline = ParserPipeline.from_auto(steps=MyCustomStep())

    # Use it with AnySchema
    schema = AnySchema(spec=my_spec, pipeline=custom_pipeline)
    ```

    By default, `with_steps` positions your custom step right after the last preprocessing step found
    (trying `AnnotatedStep`, `UnionTypeStep`, `ForwardRefStep` in that order), ensuring it runs after
    type preprocessing but before library-specific or fallback parsers.

2. Building from scratch: Create a pipeline with explicit steps:

    ```python
    from anyschema.parsers import ParserPipeline, PyTypeStep

    custom_pipeline = ParserPipeline(steps=[MyCustomStep(), PyTypeStep()])
    schema = AnySchema(spec=my_spec, pipeline=custom_pipeline)
    ```

Learn how to extend `anyschema` with custom functionality. For more detailed examples, see the
[Advanced Usage](user-guide/advanced.md) guide.

## Metadata Preservation

Metadata flows through the pipeline:

```python
from typing import Annotated
from pydantic import BaseModel, Field, PositiveInt


class Product(BaseModel):
    quantity: PositiveInt  # PositiveInt is itself an Annotated type with constraints
```

The pipeline processes this as:

1. `pydantic_adapter` extracts: `("quantity", int, (Gt(gt=0),), {})`
2. `AnnotatedStep` extracts constraints: `(Gt(gt=0),)` and passes through
3. `AnnotatedTypesStep` refines based on constraints and converts to `UInt64` (instead of `Int64`)

Custom steps may write field-level keys into `metadata`, e.g. `nullable` (see [Nullability](#nullability)).
`parse_into_field` hands the steps a shallow copy of the field metadata, and the nested `anyschema` dict is replaced
rather than edited, so the user's spec is never modified and fields that share one metadata dict stay independent.

### `Annotated` markers

[`WithAnySchema`][anyschema.WithAnySchema] markers are handled in two places:

1. `ParserPipeline.parse_into_field` strips the **field-level** markers (the `Annotated` layers of the field type,
    optionally wrapped in a single `| None`, with forward references resolved by the pipeline's `ForwardRefStep`),
    merges them in order (last wins), raises if they set a key that the adapter metadata also sets, and adds them to
    the metadata. The existing `dtype` override then runs on the stripped type.
2. `AnnotatedStep` handles **nested** markers: the last `dtype` sets the dtype of that element, and a marker
    setting any other key raises `NotImplementedError`, since nested elements have no field metadata. Markers never
    reach the steps that follow.

Pydantic moves the outermost `Annotated` extras of a field into `FieldInfo.metadata`, so `pydantic_adapter` puts the
markers back into the field type. Both places above then see Pydantic fields like any other spec.

See [Annotated markers](user-guide/metadata.md#annotated-markers) for the user-facing rules.

### Nullability

`ParserPipeline.parse_into_field` sets `AnyField.nullable` from the `nullable` metadata key, read after parsing. If the
key is missing or `None`, the field is nullable when its field-level type contains `None`: the `Annotated` layers,
optionally wrapped in a single `| None` (or a `Literal` with a `None` value), with forward references resolved by the
pipeline's `ForwardRefStep`. The built-in steps never set the key: `UnionTypeStep` and `PyTypeStep` also parse nested
types, and the `| None` in `list[T | None]` belongs to the elements, not the field. A custom step may still set it.

## Recursion and Nested Types

Parser steps can recursively call the pipeline for nested types:

```python
from anyschema import AnySchema
from pydantic import BaseModel


class Address(BaseModel):
    street: str
    city: str


class Person(BaseModel):
    name: str
    addresses: list[Address]  # Nested type!
```

Processing flow:

1. `pydantic_adapter` yields: `("addresses", list[Address], (), {})`
2. `PyTypeStep` sees `list[T]` and recursively calls: `pipeline.parse(Address, constraints=(), metadata={})`
3. The pipeline handles `Address` as a Pydantic model (which is considered a `Struct`)
4. Result: `List(Struct([('street', String), ('city', String)]))`

## Complete Flow Example

Let's trace a complete example through the system:

```python
from pydantic import BaseModel, PositiveInt
from anyschema import AnySchema


class Student(BaseModel):
    name: str
    age: PositiveInt
    classes: list[str] | None


schema = AnySchema(spec=Student)
```

Complete processing flow:

1. Spec Adapter: (`pydantic_adapter`):

    * Extracts: `("name", str, (), {})`
    * Extracts: `("age", PositiveInt, (), {})`
    * Extracts: `("classes", list[str] | None, (), {})`

2. Parser pipeline for `name: str`:

    * `ForwardRefStep`: Not a `ForwardRef` -> returns `None`
    * `UnionTypeStep`: Not a `Union` -> returns `None`
    * `AnnotatedStep`: Not `Annotated` -> returns `None`
    * `AnnotatedTypesStep`: No metadata -> returns `None`
    * `PydanticTypeStep`: Not a Pydantic type -> returns `None`
    * `PyTypeStep`: `str` -> returns `String()`
    * **Result**: `String()`

3. Parser pipeline for `age: PositiveInt`:
    * `ForwardRefStep`: Not a `ForwardRef` -> returns `None`
    * `UnionTypeStep`: Not a `Union` -> returns `None`
    * `AnnotatedStep`: `PositiveInt` is `Annotated[int, ...]` -> extracts `int` with metadata
    * Recursively parse `int` with metadata:

        * `AnnotatedTypesStep`: Metadata indicates positive constraint -> returns `UInt64()`
        * **Result**: `UInt64()`

4. Parse `classes: list[str] | None`:

    * `ForwardRefStep`: Not a `ForwardRef` -> returns `None`
    * `UnionTypeStep`: Is a `Union`! Extracts `list[str]` (non-None type)
    * Recursively parse `list[str]`:

        * `ForwardRefStep`: Not a `ForwardRef` -> returns `None`
        * `UnionTypeStep`: Not a `Union` -> returns `None`
        * `AnnotatedStep`: Not `Annotated` -> returns `None`
        * `AnnotatedTypesStep`: No metadata -> returns `None`
        * `PydanticTypeStep`: Not a Pydantic type -> returns `None`
        * `PyTypeStep`: `list[str]` -> recursively parse `str` (within the generic) -> returns `List(String())`
        * **Result**: `List(String())`, and `parse_into_field` marks the field nullable (field-level `| None`)

5. Final Schema:

    ```python
    Schema({"name": String(), "age": UInt64(), "classes": List(String())})
    ```

[api-parser-pipeline]: api-reference/parsers.md#anyschema.parsers.ParserPipeline
[api-parser-step]: api-reference/parsers.md#anyschema.parsers.ParserStep
