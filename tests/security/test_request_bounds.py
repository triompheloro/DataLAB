# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every request schema is bounded (WP-M1-14 part b, acceptance criterion 3; NFR-SEC-008;
conventions.md, "Resource shape", rule 3; #70, decision 8).

The generated OpenAPI file is read: in every request body and parameter of every operation, a
string has a maximum length, a set of values, a fixed-size format or a pattern, and a list a
maximum number of items. Responses are not inspected.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import pytest

OPENAPI: Final = Path(__file__).parents[2] / "packages" / "api-client" / "openapi.json"
# Formats whose valid values have a bounded length: an address or network range parses only if
# it is at most a few dozen characters.
FIXED_FORMATS: Final = frozenset(
    {"uuid", "date-time", "date", "time", "duration", "email"}
    | {"ipv4", "ipv6", "ipvanyaddress", "ipvanynetwork", "ipvanyinterface"}
)
METHODS: Final = frozenset({"get", "put", "post", "patch", "delete"})


def bounded_string(schema: dict[str, Any]) -> bool:
    return (
        any(key in schema for key in ("maxLength", "enum", "const", "pattern"))
        or schema.get("format") in FIXED_FORMATS
    )


def unbounded(
    schema: dict[str, Any], where: str, document: dict[str, Any], seen: set[str]
) -> Iterator[str]:
    """The places under `schema` holding an unbounded string or list."""
    reference = schema.get("$ref")
    if reference is not None:
        if reference in seen:
            return
        name = reference.rsplit("/", 1)[-1]
        yield from unbounded(
            document["components"]["schemas"][name], f"{where}→{name}", document, seen | {reference}
        )
        return
    if schema.get("type") == "string" and not bounded_string(schema):
        yield where
    if schema.get("type") == "array" and "maxItems" not in schema:
        yield where
    for part, place in parts(schema, where):
        yield from unbounded(part, place, document, seen)


def parts(schema: dict[str, Any], where: str) -> Iterator[tuple[dict[str, Any], str]]:
    """The schemas directly inside `schema`, with where they are."""
    for key in ("anyOf", "oneOf", "allOf"):
        for index, part in enumerate(schema.get(key, [])):
            yield part, f"{where}/{key}/{index}"
    if schema.get("type") == "array":
        yield schema.get("items", {}), f"{where}[]"
    for name, part in schema.get("properties", {}).items():
        yield part, f"{where}.{name}"
    extra = schema.get("additionalProperties")
    if isinstance(extra, dict):
        yield extra, f"{where}.*"


def faults(document: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            if method not in METHODS:
                continue
            name = f"{method.upper()} {path}"
            for parameter in operation.get("parameters", []):
                where = f"{name} {parameter['in']} {parameter['name']}"
                found += unbounded(parameter.get("schema", {}), where, document, set())
            body = operation.get("requestBody", {}).get("content", {})
            for media in body.values():
                found += unbounded(media.get("schema", {}), f"{name} body", document, set())
    return found


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("T-NET-06")
def test_every_request_string_and_list_is_bounded() -> None:
    document = json.loads(OPENAPI.read_text(encoding="utf-8"))
    assert faults(document) == []


@pytest.mark.req("NFR-SEC-008")
def test_the_inspection_finds_an_unbounded_string_and_list() -> None:
    document = {
        "paths": {
            "/things": {
                "post": {
                    "parameters": [{"in": "query", "name": "q", "schema": {"type": "string"}}],
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}
                        }
                    },
                }
            }
        },
        "components": {
            "schemas": {
                "Thing": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "maxLength": 10},
                        "id": {"type": "string", "format": "uuid"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "kind": {"anyOf": [{"type": "string", "enum": ["a"]}, {"type": "null"}]},
                        "child": {"$ref": "#/components/schemas/Thing"},
                    },
                }
            }
        },
    }
    assert faults(document) == [
        "POST /things query q",
        "POST /things body→Thing.tags",
        "POST /things body→Thing.tags[]",
    ]
