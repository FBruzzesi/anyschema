from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum, Flag
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

import narwhals as nw
import typing_extensions
from typing_extensions import get_args, get_origin  # noqa: UP035

from anyschema._dependencies import is_dataclass, is_typed_dict
from anyschema._metadata import get_anyschema_value_by_key
from anyschema._utils import int_dtype_from_bounds
from anyschema.adapters import dataclass_adapter, typed_dict_adapter
from anyschema.exceptions import UnsupportedDTypeError
from anyschema.parsers._annotated import field_contains_none
from anyschema.parsers._base import ParserStep, parse_struct

if TYPE_CHECKING:
    from narwhals.dtypes import DType

    from anyschema.parsers._pipeline import ParserPipeline
    from anyschema.typing import FieldConstraints, FieldMetadata, FieldType

# `IPv4Interface`/`IPv6Interface` subclass the `Address` types
_STDLIB_STRING_TYPES = (str, UUID, PurePath, IPv4Address, IPv6Address, IPv4Network, IPv6Network)
_MAPPING_ORIGINS = frozenset({dict, Mapping, MutableMapping, OrderedDict, defaultdict, Counter})


class PyTypeStep(ParserStep):
    """Parser for Python builtin types.

    Handles:

    - `int`, `float`, `decimal`, `str`, `bytes`, `bool`, `date`, `datetime`, `timedelta`, `time`
    - `object` and `Any`, as Object
    - `Enum` and `Literal`: string values give an `Enum` dtype, int values the smallest int dtype that fits them
        (`Literal[1, 2]` gives `UInt8`), other values the dtype of their type. `Flag` enums give `Int64`.
    - `UUID`, `pathlib` paths and `ipaddress` types, as String
    - generics: `list[T]`, `Sequence[T]`, `Iterable[T]`, `tuple[T, ...]`
    - typed mappings (`dict[K, V]`, `Mapping[K, V]`, `MutableMapping[K, V]`, `OrderedDict[K, V]`,
        `defaultdict[K, V]`, `Counter[K]`), as `Map`. Keys cannot be nullable or Object. Field constraints do not apply
        to the items: annotate `K` and `V` instead.
    - bare mappings (`dict`, `Mapping`, ...), as an empty Struct
    - typed dictionaries (`TypedDict`) and dataclasses
    """

    def parse(self, input_type: FieldType, constraints: FieldConstraints, metadata: FieldMetadata) -> DType | None:  # noqa: C901, PLR0912
        """Parse Python type annotations into Narwhals dtypes.

        Arguments:
            input_type: The type to parse.
            constraints: Constraints associated with the type.
            metadata: Custom metadata dictionary.

        Returns:
            A Narwhals DType if this parser can handle the type, None otherwise.
        """
        # Before the class checks: on Python 3.10 `list[int]` passes `isinstance(input_type, type)`, but `issubclass`
        # raises for it.
        if (origin := get_origin(input_type)) is not None:
            return self._parse_generic(input_type, origin, constraints, metadata)

        # Before the class checks: `Any` is a class on Python 3.11+.
        if input_type is object or input_type is Any or input_type is typing_extensions.Any:
            return nw.Object()

        if isinstance(input_type, type):
            # The order matters:
            #   * issubclass(MyEnum(str, Enum), str) -> True
            #   * issubclass(bool, int) -> True
            #   * issubclass(TypedDict, dict) -> True
            #   * issubclass(datetime, date) -> True
            if issubclass(input_type, Flag):  # Members combine (`READ | WRITE`), so the values are unbounded.
                return nw.Int64()
            if issubclass(input_type, Enum):
                return parse_enum_values(
                    self.pipeline, [member.value for member in input_type], input_type, constraints, metadata
                )
            if issubclass(input_type, _STDLIB_STRING_TYPES):
                return nw.String()
            if issubclass(input_type, bool):
                return nw.Boolean()
            if issubclass(input_type, int):
                return nw.Int64()
            if issubclass(input_type, float):
                return nw.Float64()
            if issubclass(input_type, datetime):
                return nw.Datetime(
                    time_unit=get_anyschema_value_by_key(metadata, key="time_unit", default="us"),
                    time_zone=get_anyschema_value_by_key(metadata, key="time_zone"),
                )
            if issubclass(input_type, date):
                return nw.Date()
            if issubclass(input_type, timedelta):
                return nw.Duration()
            if issubclass(input_type, time):
                return nw.Time()
            if issubclass(input_type, Decimal):
                return nw.Decimal(
                    precision=get_anyschema_value_by_key(metadata, key="precision"),
                    scale=get_anyschema_value_by_key(metadata, key="scale") or 0,
                )
            if issubclass(input_type, bytes):
                return nw.Binary()
            if is_typed_dict(input_type):
                return parse_struct(self.pipeline, typed_dict_adapter(input_type))
            if is_dataclass(input_type):
                return parse_struct(self.pipeline, dataclass_adapter(input_type))
            if issubclass(input_type, Mapping):
                return nw.Struct([])
            # TODO(FBruzzesi): https://github.com/FBruzzesi/anyschema/issues/56
            if issubclass(input_type, (set, frozenset)):
                return None
            if issubclass(input_type, (list, tuple, Sequence, Iterable)):
                return nw.List(nw.Object())

        return None

    def _parse_generic(
        self, input_type: FieldType, origin: Any, constraints: FieldConstraints, metadata: FieldMetadata
    ) -> DType | None:
        """Parse generic types like `list[int]`, `dict[str, int]` and `Literal[...]`.

        Arguments:
            input_type: The generic type to parse.
            origin: result of `get_origin(input_type)`, passed to avoid recomputing it.
            constraints: Constraints associated with the type.
            metadata: Custom metadata dictionary.

        Returns:
            A Narwhals DType if this parser can handle the type, None otherwise.
        """
        if origin is Literal:
            # `parse_into_field` makes a field-level `Literal[..., None]` nullable.
            values = [value for value in get_args(input_type) if value is not None]
            return parse_enum_values(self.pipeline, values, input_type, constraints, metadata)

        if origin in _MAPPING_ORIGINS:
            return self._parse_mapping(input_type, origin, metadata)

        if origin not in {list, Sequence, Iterable, tuple}:
            return None

        if not (args := get_args(input_type)):  # Bare `typing.List`, `typing.Sequence`, ...
            return nw.List(nw.Object())

        inner_dtype = self.pipeline.parse(args[0], constraints=constraints, metadata=metadata, strict=True)

        if origin is tuple and args[-1] is not Ellipsis:  # Fixed length: `tuple[T, T]`
            # Compare dtypes, not types: two `WithAnySchema(dtype="Int8")` markers are not equal.
            if any(self.pipeline.parse(arg, constraints, metadata) != inner_dtype for arg in args[1:]):
                msg = f"Tuple with mixed types is not supported: {input_type}"
                raise UnsupportedDTypeError(msg)
            return nw.Array(inner_dtype, shape=len(args))

        return nw.List(inner_dtype)

    def _parse_mapping(self, input_type: FieldType, origin: object, metadata: FieldMetadata) -> DType:
        """Parse a typed mapping into a `Map`, and a bare one (`typing.Dict`) into an empty `Struct`.

        Raises:
            UnsupportedDTypeError: If the key is nullable or an `Object`, or the number of type arguments is wrong.
        """
        if not (args := get_args(input_type)):
            return nw.Struct([])
        if origin is Counter:
            args = (*args, int)
        if len(args) != 2:  # noqa: PLR2004
            msg = f"Mapping needs one key and one value type: {input_type}"
            raise UnsupportedDTypeError(msg)
        key_type, value_type = args
        # shortcut: no forward-ref resolver, so a string key such as `"str | None"` passes. Add one if users hit it.
        if field_contains_none(key_type):
            msg = f"Map keys cannot be null: {input_type}"
            raise UnsupportedDTypeError(msg)
        key_dtype = self.pipeline.parse(key_type, constraints=(), metadata=metadata, strict=True)
        value_dtype = self.pipeline.parse(value_type, constraints=(), metadata=metadata, strict=True)
        return make_map(key_dtype, value_dtype, input_type)


def make_map(key_dtype: DType, value_dtype: DType, source: FieldType) -> nw.Map:
    """Build a `Map`.

    Arguments:
        key_dtype: The dtype of the keys.
        value_dtype: The dtype of the values.
        source: The type or schema the mapping comes from, for the error message.

    Raises:
        UnsupportedDTypeError: If the key is an `Object`, for which `nw.Map` raises a bare `TypeError`.
    """
    if isinstance(key_dtype, nw.Object):
        msg = f"Map keys cannot be Object: {source}"
        raise UnsupportedDTypeError(msg)
    return nw.Map(key_dtype, value_dtype)


def parse_enum_values(
    pipeline: ParserPipeline,
    values: Sequence[Any],
    source: FieldType,
    constraints: FieldConstraints,
    metadata: FieldMetadata,
) -> DType:
    """Parse the values of an `Enum`, a `Literal` or a JSON Schema `enum`/`const`.

    Strings give an `Enum` dtype (Narwhals `Enum` categories must be strings), ints the smallest int dtype that
    fits them, and any other type its own dtype.

    Arguments:
        pipeline: The pipeline that parses the type of non-string, non-int values.
        values: The values, without `None`.
        source: The type or schema the values come from, for the error message.
        constraints: Constraints associated with the type.
        metadata: Custom metadata dictionary.

    Returns:
        The Narwhals dtype of the values.

    Raises:
        UnsupportedDTypeError: If there are no values, or they have more than one type.
    """
    value_types = {type(value) for value in values}
    if len(value_types) != 1:
        msg = (
            f"Cannot infer a dtype for {source}: its values must be non-empty and of a single type. "
            "Set the dtype explicitly with `{'anyschema': {'dtype': ...}}` metadata."
        )
        raise UnsupportedDTypeError(msg)
    value_type = value_types.pop()
    if value_type is str:
        return nw.Enum(values)
    if value_type is int:
        return int_dtype_from_bounds(min(values), max(values))
    return pipeline.parse(value_type, constraints=constraints, metadata=metadata)
