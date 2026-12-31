from __future__ import annotations

from typing import Annotated, Any, ForwardRef, Optional, Union

import narwhals as nw
import pytest
from annotated_types import Gt

from anyschema import WithAnySchema
from anyschema.parsers import AnnotatedStep, ForwardRefStep, ParserPipeline, PyTypeStep
from anyschema.parsers._annotated import extract_field_markers, field_contains_none


@pytest.fixture(scope="module")
def annotated_parser() -> AnnotatedStep:
    """Create an AnnotatedStep instance with pipeline set."""
    annotated_parser = AnnotatedStep()
    py_parser = PyTypeStep()
    _ = ParserPipeline([annotated_parser, py_parser])
    return annotated_parser


@pytest.mark.parametrize(
    ("input_type", "expected"),
    [
        (Annotated[int, "meta"], nw.Int64()),
        (Annotated[str, "meta"], nw.String()),
        (Annotated[float, "meta"], nw.Float64()),
        (Annotated[bool, "meta"], nw.Boolean()),
        (Annotated[list[int], "meta"], nw.List(nw.Int64())),
        (Annotated[list[str], "meta"], nw.List(nw.String())),
        (Annotated[tuple[int, ...], "meta"], nw.List(nw.Int64())),
        (Annotated[tuple[str, str, str], "meta"], nw.Array(nw.String(), shape=3)),
    ],
)
def test_parse_annotated(annotated_parser: AnnotatedStep, input_type: type, expected: nw.dtypes.DType) -> None:
    result = annotated_parser.parse(input_type, (), {})
    assert result == expected


@pytest.mark.parametrize(
    "metadata_items",
    [
        ("meta1",),
        ("meta1", "meta2"),
        ("meta1", "meta2", "meta3"),
        ({"key": "value"},),
        (["item1", "item2"],),
        (1, 2, 3),
    ],
)
def test_parse_annotated_various_metadata(annotated_parser: AnnotatedStep, metadata_items: tuple[Any, ...]) -> None:
    """Parametrized test for Annotated with various metadata."""
    input_type = Annotated[int, metadata_items]
    result = annotated_parser.parse(input_type, (), {})
    assert result == nw.Int64()


@pytest.mark.parametrize("input_type", [int, str, list[int], tuple[str, ...]])
def test_parse_non_annotated(annotated_parser: AnnotatedStep, input_type: type) -> None:
    result = annotated_parser.parse(input_type, (), {})
    assert result is None


def test_parse_annotated_with_class_metadata(annotated_parser: AnnotatedStep) -> None:
    class CustomMetadata:
        def __init__(self, value: str) -> None:
            self.value = value

    result = annotated_parser.parse(Annotated[int, CustomMetadata("test")], (), {})
    assert result == nw.Int64()


def test_parse_annotated_with_callable_metadata(annotated_parser: AnnotatedStep) -> None:
    result = annotated_parser.parse(Annotated[int, lambda x: x > 0], (), {})
    assert result == nw.Int64()


A = WithAnySchema(description="a")
B = WithAnySchema(custom={"foo": "b"})
D = WithAnySchema(dtype="Int32")


@pytest.mark.parametrize(
    ("tp", "expected_type", "expected_markers", "expected_nullable"),
    [
        (int, int, (), False),
        (Optional[int], Optional[int], (), True),
        (Annotated[int, Gt(0)], Annotated[int, Gt(0)], (), False),
        (Annotated[int, A], int, (A,), False),
        (Annotated[int, A, B, D], int, (A, B, D), False),
        (Annotated[int, Gt(0), A], Annotated[int, Gt(0)], (A,), False),
        (Annotated[int, A] | None, Optional[int], (A,), True),  # pyright: ignore[reportOperatorIssue]
        (Optional[Annotated[int, Gt(0), A]], Optional[Annotated[int, Gt(0)]], (A,), True),
        (Annotated[int | None, A], Optional[int], (A,), True),
        (Annotated[Annotated[int, A] | None, B], Optional[int], (A, B), True),
        (Annotated[Annotated[int, D, A], B], int, (D, A, B), False),
        # `Annotated` layers after the `| None` are field level; a second `| None` layer is not.
        (Annotated[Annotated[Annotated[int, A] | None, B] | None, D], Optional[Annotated[int, A]], (B, D), True),
        # Nested markers are untouched
        (list[Annotated[int, A]], list[Annotated[int, A]], (), False),
        (Annotated[list[Annotated[int, D]], A], list[Annotated[int, D]], (A,), False),
        # Unsupported unions are untouched (UnionTypeStep raises later)
        (Union[Annotated[int, A], str], Union[Annotated[int, A], str], (), False),
    ],
)
def test_extract_field_markers(
    tp: Any, expected_type: Any, expected_markers: tuple[Any, ...], *, expected_nullable: bool
) -> None:
    result_type, markers = extract_field_markers(tp)
    assert result_type == expected_type
    assert markers == expected_markers
    assert field_contains_none(result_type) is expected_nullable


def test_extract_field_markers_returns_input_unchanged_without_markers() -> None:
    tp = int | None
    assert extract_field_markers(tp)[0] is tp


REF = ForwardRef("Annotated[int, D]")
OPTIONAL_REF = ForwardRef("Annotated[Optional[Annotated[int, D]], Gt(0)]")
INT_REF = ForwardRef("int")


@pytest.mark.parametrize(
    ("tp", "expected_type", "expected_markers"),
    [
        (REF, int, (D,)),
        (Optional[REF], Optional[int], (D,)),  # pyrefly: ignore[not-a-type]
        (Annotated[REF, A], int, (D, A)),  # pyrefly: ignore[not-a-type]
        # Only one `| None` layer is field level, also across a reference.
        (Optional[OPTIONAL_REF], Optional[Annotated[Optional[Annotated[int, D]], Gt(0)]], ()),  # pyrefly: ignore[not-a-type]
        (Optional[INT_REF], Optional[int], ()),  # pyrefly: ignore[not-a-type]
        (ForwardRef("Missing"), ForwardRef("Missing"), ()),
    ],
)
def test_extract_field_markers_resolves_field_level_forward_refs(
    tp: Any, expected_type: Any, expected_markers: tuple[Any, ...]
) -> None:
    result_type, markers = extract_field_markers(tp, ForwardRefStep(localns={"D": D}).resolve)
    assert result_type == expected_type
    assert markers == expected_markers
