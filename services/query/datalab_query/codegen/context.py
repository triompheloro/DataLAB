# SPDX-License-Identifier: AGPL-3.0-or-later
"""The context of a generation or a match (steps.md, "Generation and matching"): what the code
needs to know besides the parameters, the names of the inputs and of the output, and the columns
and types of the inputs. Names appear in code exactly as given."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    type: str


@dataclass(frozen=True, slots=True)
class Input:
    name: str
    columns: tuple[Column, ...] = ()


@dataclass(frozen=True, slots=True)
class Context:
    """The first input is `input` in SQL when the step has one input (`{input}`); with several
    inputs each is written `{name}`."""

    inputs: tuple[Input, ...] = field(default_factory=tuple)
    output: str | None = None

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(item.name for item in self.inputs)

    @property
    def references(self) -> tuple[str, ...]:
        """How code names its inputs: `input` for the only one, their names for several."""
        return ("input",) if len(self.inputs) == 1 else self.names

    @classmethod
    def of(cls, *names: str, output: str | None = None) -> Context:
        return cls(tuple(Input(name) for name in names), output)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Context:
        """`{"inputs": [{"name", "columns": [{"name", "type"}]}], "output"}`; also a bare list of
        names for `inputs`."""
        items: Sequence[Any] = data.get("inputs", ())
        found = tuple(
            Input(item)
            if isinstance(item, str)
            else Input(
                item["name"], tuple(Column(c["name"], c["type"]) for c in item.get("columns", ()))
            )
            for item in items
        )
        return cls(found, data.get("output"))
