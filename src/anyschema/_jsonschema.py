"""JSON Schema helpers shared by `jsonschema_adapter` and `JsonSchemaStep`."""

from __future__ import annotations

from collections.abc import Mapping
from functools import reduce
from typing import TYPE_CHECKING, Final

from typing_extensions import TypeIs

from anyschema._metadata import get_anyschema_value_by_key, set_anyschema_meta

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator

    from anyschema.typing import FieldMetadata, JsonSchema

__all__ = (
    "RefInliner",
    "allows_null",
    "conflicting_all_of_keyword",
    "extract_field_metadata",
    "is_null_only",
    "is_subschema_mapping",
    "map_key_schema",
    "map_value_schemas",
    "merge_all_of",
    "union_branches",
)

_NAMED_SUBSCHEMAS_KEYWORDS: Final = frozenset({"properties", "patternProperties"})
"""Keywords that map names (or patterns) to subschemas. The others hold one subschema or a list."""

_MAP_KEYWORDS: Final = frozenset({"additionalProperties", "patternProperties", "propertyNames"})
"""Keywords that hold the key and value schemas of a mapping. Ignored next to `properties`."""

_SUBSCHEMA_KEYWORDS: Final = (
    frozenset({"items", "prefixItems", "anyOf", "oneOf", "allOf", "properties"}) | _MAP_KEYWORDS
)
"""Keywords whose subschemas are inlined.

`default`, `examples`, `const` and `enum` are left out: they hold instance data, where a `"$ref"` key is not a
reference.
"""

_DEFINITION_ONLY_KEYWORDS: Final = frozenset({"title", "description", "anyschema", "x-anyschema"})
"""Keywords that describe the definition, not the field that references it."""


# `TypeIs[JsonSchema]` narrows to `Mapping[str, Any]`, a bare `isinstance` to `Mapping[Unknown, Unknown]`.
def is_subschema_mapping(value: object) -> TypeIs[JsonSchema]:
    """Whether `value` is a mapping, as opposed to a boolean subschema or any other value."""
    return isinstance(value, Mapping)


class RefInliner:
    """Replaces the local `$ref`s of a JSON Schema document with the definitions they point to.

    Keywords next to a `$ref` override the referenced ones, except `properties` and `patternProperties`, which are
    merged by name. The definition's `title`, `description` and anyschema metadata are dropped.

    Arguments:
        root: The document that `$ref` pointers are resolved against.
    """

    def __init__(self, root: JsonSchema) -> None:
        self._root = root
        self._direct_refs: dict[str, frozenset[str]] = {}
        self._inlined_definitions: dict[str, JsonSchema] = {}

    def inline(self, value: object) -> object:
        """Inline the `$ref`s in a subschema or a list of subschemas, and replace `true` with its equivalent `{}`.

        A `$ref` to a recursive definition is kept, since it has no finite expansion.

        Raises:
            ValueError: If a `$ref` is not local (`#...`) or cannot be resolved.
        """
        if value is True:
            return {}
        if isinstance(value, list):
            return [self.inline(item) for item in value]
        return self._inline_schema(value) if is_subschema_mapping(value) else value

    def follow_refs(self, schema: JsonSchema, _followed: tuple[str, ...] = ()) -> JsonSchema:
        """Follow the `$ref` of `schema` itself and of its `allOf` items, even a recursive one, and merge the result.

        `$ref`s in `properties`, `items` and other subschemas are left as they are.
        """
        if isinstance(ref := schema.get("$ref"), str) and ref not in _followed:
            merged = _merge_keywords(self._definition(ref), _without(schema, {"$ref"}))
            return self.follow_refs(merged, (*_followed, ref))
        if isinstance(all_of := schema.get("allOf"), list):
            items = [self.follow_refs(item, _followed) for item in all_of if is_subschema_mapping(item)]
            return merge_all_of({**schema, "allOf": items})
        return schema

    def _definition(self, ref: str) -> JsonSchema:
        return _without(_resolve_json_pointer(self._root, ref), _DEFINITION_ONLY_KEYWORDS)

    def _inline_schema(self, schema: JsonSchema) -> JsonSchema:
        if isinstance(ref := schema.get("$ref"), str):
            if self._is_recursive(ref):
                return schema
            if ref not in self._inlined_definitions:
                self._inlined_definitions[ref] = self._inline_schema(self._definition(ref))
            return _merge_keywords(self._inlined_definitions[ref], self._inline_schema(_without(schema, {"$ref"})))
        inlined_keywords: dict[str, object] = {}
        for keyword in _dtype_keywords(schema):
            subschemas = schema[keyword]
            if keyword in _NAMED_SUBSCHEMAS_KEYWORDS and is_subschema_mapping(subschemas):
                inlined_keywords[keyword] = {name: self.inline(subschema) for name, subschema in subschemas.items()}
            else:
                inlined_keywords[keyword] = self.inline(subschemas)
        return {**schema, **inlined_keywords}

    def _is_recursive(self, ref: str) -> bool:
        """Whether the definition of `ref` contains `ref`, directly or through other definitions."""
        seen: set[str] = set()
        to_visit = {ref}
        while to_visit:
            current = to_visit.pop()
            if current not in self._direct_refs:
                self._direct_refs[current] = frozenset(_iter_refs(self._definition(current)))
            if ref in self._direct_refs[current]:
                return True
            seen.add(current)
            to_visit |= self._direct_refs[current] - seen
        return False


def _dtype_keywords(schema: JsonSchema) -> frozenset[str]:
    """Return the keywords of `schema` whose subschemas affect its dtype: a recursive `$ref` in others is harmless."""
    keywords = _SUBSCHEMA_KEYWORDS & schema.keys()
    return keywords - _MAP_KEYWORDS if "properties" in schema else keywords


def map_key_schema(schema: JsonSchema) -> JsonSchema:
    """Return the key schema of a mapping: its `propertyNames`, as a string unless they set a `type`."""
    property_names = schema.get("propertyNames")
    return {"type": "string", **(property_names if is_subschema_mapping(property_names) else {})}


def map_value_schemas(schema: JsonSchema) -> list[JsonSchema]:
    """Return the value schemas of a mapping, such as `dict[str, T]`. Empty for an object with `properties`."""
    if "properties" in schema:
        return []
    # Pydantic emits `patternProperties` when the key type has a `pattern`, `additionalProperties` otherwise.
    by_pattern = schema.get("patternProperties")
    subschemas = [*by_pattern.values()] if is_subschema_mapping(by_pattern) else []
    subschemas.append(schema.get("additionalProperties"))
    return [
        {} if subschema is True else subschema
        for subschema in subschemas
        if subschema is True or is_subschema_mapping(subschema)
    ]


def _iter_refs(value: object) -> Iterator[str]:
    """Yield the `$ref`s in a subschema or a list of subschemas, without following them."""
    if isinstance(value, list):
        for item in value:
            yield from _iter_refs(item)
    elif is_subschema_mapping(value):
        if isinstance(ref := value.get("$ref"), str):
            yield ref
        for keyword in _dtype_keywords(value):
            subschemas = value[keyword]
            if keyword in _NAMED_SUBSCHEMAS_KEYWORDS and is_subschema_mapping(subschemas):
                subschemas = list(subschemas.values())
            yield from _iter_refs(subschemas)


def _without(schema: JsonSchema, keywords: Collection[str]) -> JsonSchema:
    return {key: value for key, value in schema.items() if key not in keywords}


def _resolve_json_pointer(root: JsonSchema, ref: str) -> JsonSchema:
    """Resolve a local JSON pointer such as `#/$defs/Address` against `root`."""
    if ref != "#" and not ref.startswith("#/"):
        msg = f"Only local JSON Schema references (starting with '#') are supported, found: {ref!r}."
        raise ValueError(msg)

    target: object = root
    for token in ref[2:].split("/") if ref != "#" else ():
        key = token.replace("~1", "/").replace("~0", "~")  # RFC 6901 escaping
        if not is_subschema_mapping(target) or key not in target:
            msg = f"Could not resolve JSON Schema reference: {ref!r}."
            raise ValueError(msg)
        target = target[key]

    if not is_subschema_mapping(target):
        msg = f"JSON Schema reference {ref!r} does not point to a schema object."
        raise ValueError(msg)
    return target


def extract_field_metadata(schema: object) -> FieldMetadata:
    """Build field metadata from a property subschema.

    Copies the `anyschema` and `x-anyschema` namespaces, and `description` unless a namespace sets it.
    """
    if not is_subschema_mapping(schema):
        return {}
    metadata: FieldMetadata = {
        namespace: dict(schema[namespace])
        for namespace in ("anyschema", "x-anyschema")
        if is_subschema_mapping(schema.get(namespace))
    }
    if (description := schema.get("description")) is not None and (
        get_anyschema_value_by_key(metadata, key="description") is None
    ):
        set_anyschema_meta(metadata, key="description", value=description)
    return metadata


def _merge_keywords(base: JsonSchema, overrides: JsonSchema) -> JsonSchema:
    """Merge two schemas. `overrides` wins, but `properties` and `patternProperties` are merged by name."""
    merged = {**base, **overrides}
    for keyword in _NAMED_SUBSCHEMAS_KEYWORDS & base.keys() & overrides.keys():
        if is_subschema_mapping(base[keyword]) and is_subschema_mapping(overrides[keyword]):
            merged[keyword] = {**base[keyword], **overrides[keyword]}
    return merged


def merge_all_of(schema: JsonSchema) -> JsonSchema:
    """Merge the `allOf` items, in order, then the keywords next to it, into one schema without `allOf`."""
    # shortcut: the last value of a repeated keyword wins, which is not an intersection (e.g. two `minimum`s). The dtype
    # can then be wider than needed.
    return reduce(_merge_keywords, _all_of_parts(schema))


def _all_of_parts(schema: JsonSchema) -> Iterator[JsonSchema]:
    """Yield the `allOf` items, nested ones included, then the keywords next to them."""
    for item in schema.get("allOf", ()):
        yield from _all_of_parts(item)
    yield _without(schema, {"allOf"})


def conflicting_all_of_keyword(schema: JsonSchema) -> str | None:
    """Return `anyOf` or `oneOf` if several parts of an `allOf` set it to different values, else None.

    `merge_all_of` would keep only the last value.
    """
    parts = list(_all_of_parts(schema))
    for keyword in ("anyOf", "oneOf"):
        values = [part[keyword] for part in parts if keyword in part]
        if any(value != values[0] for value in values):
            return keyword
    return None


def union_branches(schema: JsonSchema) -> list[JsonSchema] | None:
    """Return the branches of `anyOf`, `oneOf` or a `type` list, or the merged `allOf` as a single branch, else None.

    Each branch also gets the keywords next to the union, merged as in `_merge_keywords`: its own win.
    """
    for keyword in ("anyOf", "oneOf"):
        if isinstance(branches := schema.get(keyword), list):
            siblings = _without(schema, {keyword})
            return [_merge_keywords(siblings, branch) for branch in branches]
    if isinstance(schema.get("allOf"), list):
        return [merge_all_of(schema)]
    if isinstance(json_type := schema.get("type"), list):
        return [{**schema, "type": type_name} for type_name in json_type]
    return None


def is_null_only(schema: JsonSchema) -> bool:
    """Whether `null` is the only value that `schema` allows."""
    return (
        schema.get("type") == "null" or ("const" in schema and schema["const"] is None) or schema.get("enum") == [None]
    )


def allows_null(schema: JsonSchema) -> bool:
    """Whether `schema` itself allows `null`. A `null` inside `items` or `properties` does not count."""
    if is_null_only(schema):
        return True
    if (branches := union_branches(schema)) is not None:
        return any(allows_null(branch) for branch in branches)
    return "const" not in schema and isinstance(values := schema.get("enum"), list) and None in values
