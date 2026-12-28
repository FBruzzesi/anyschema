from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Annotated, Any, Optional

import narwhals as nw
import pytest

from anyschema import WithAnySchema
from anyschema.exceptions import UnsupportedDTypeError


@pytest.mark.parametrize(
    ("into_dtype", "expected"),
    [
        (nw.Int32(), nw.Int32()),
        ("Int32", nw.Int32()),
        ("List(String)", nw.List(nw.String())),
        (nw.Datetime("ms", "UTC"), nw.Datetime("ms", "UTC")),
    ],
)
def test_with_anyschema_deserializes_dtype(into_dtype: nw.dtypes.DType | str, expected: nw.dtypes.DType) -> None:
    assert WithAnySchema(dtype=into_dtype).dtype == expected


def test_with_anyschema_construction() -> None:
    marker = WithAnySchema(unique=True, dtype="Int32", custom={"foo": "bar"})
    assert marker.anyschema_metadata == {"unique": True, "dtype": nw.Int32()}
    assert marker.custom == {"foo": "bar"}
    assert repr(marker) == "WithAnySchema(unique=True, dtype=Int32, custom={'foo': 'bar'})"
    assert repr(WithAnySchema()) == "WithAnySchema()"
    assert WithAnySchema(unique=True).dtype is None


def test_with_anyschema_copies_custom() -> None:
    custom: dict[str, Any] = {"foo": "bar"}
    marker = WithAnySchema(custom=custom)
    custom["foo"] = "changed"
    assert marker.custom == {"foo": "bar"}


@pytest.mark.parametrize(
    ("kwargs", "exception", "match"),
    [
        ({"is_nullable": True}, TypeError, r"Unknown anyschema metadata key\(s\): 'is_nullable'"),
        ({"foo": 1, "bar": 2}, TypeError, "'bar', 'foo'.*pass other metadata via `custom=`"),
        ({"custom": [("foo", "bar")]}, TypeError, "Expected `custom` to be a mapping"),
        ({"custom": {"anyschema": {"unique": True}}}, TypeError, r"reserved key\(s\) 'anyschema'"),
        ({"custom": {"x-anyschema": {"dtype": "Int8"}, "pii": 1}}, TypeError, r"reserved key\(s\) 'x-anyschema'"),
        ({"dtype": 42}, TypeError, "Expected `dtype` value to be of type"),
        ({"dtype": nw.Int32}, TypeError, "Expected `dtype` value to be of type"),
        ({"dtype": None}, TypeError, "Expected `dtype` value to be of type"),
        ({"dtype": "NotADType"}, UnsupportedDTypeError, "Unable to deserialize 'NotADType'"),
    ],
)
def test_with_anyschema_invalid_raises(kwargs: dict[str, Any], exception: type[Exception], match: str) -> None:
    with pytest.raises(exception, match=match):
        WithAnySchema(**kwargs)


def test_with_anyschema_is_frozen() -> None:
    with pytest.raises(FrozenInstanceError):
        WithAnySchema(dtype="Int32").anyschema_metadata = {}  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        WithAnySchema().custom = {}  # type: ignore[misc]


def test_with_anyschema_compares_by_identity() -> None:
    # `typing` caches `Annotated[...]` by equality: equal markers would be swapped for one another.
    marker = WithAnySchema(unique=True, custom={"foo": [1, 2]})
    assert marker != WithAnySchema(unique=True, custom={"foo": [1, 2]})
    # Unhashable values must not break hashing: Python 3.10 hashes `Union` args.
    assert Optional[Annotated[int, marker]] == Annotated[int, marker] | None  # pyright: ignore[reportOperatorIssue]
