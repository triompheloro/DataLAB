# SPDX-License-Identifier: AGPL-3.0-or-later
"""DataLab's Rust core, for the Python services (crates/dl-py; #155).

The document functions give the same results as the native crate and the WebAssembly build
(FR-COLLAB-003). A stored document is its root state and the states of its blocks, each given as
(path, index, state).
"""

from typing import final

type StoredBlock = tuple[str, int, bytes]

@final
class Problem:
    """Why a document call is refused."""

    @property
    def code(self) -> str:
        """The rule broken, such as `too_long` or `unknown_field`."""

    @property
    def node(self) -> str:
        """The node's path from the content's root; empty for the whole document."""

    @property
    def limit(self) -> int | None:
        """The limit of a size rule (`too_many`, `too_long`), or the version concerned."""

class DocumentError(ValueError):
    """A document call refused; `args[0]` is the Problem."""

def kinds() -> list[str]:
    """The document kinds this build knows."""

def parse_expression(expression: str) -> str:
    """Parses an expression of the language. The result is JSON text: `{"ok": true, "tree": …,
    "canonical": …, "has_equals": …, "sexp": …}`, or `{"ok": false, "error": {code, start, end,
    params, message}}` with the first error; positions count characters. Keys are sorted, so the
    text is the same as the WebAssembly build gives."""

def check_expression(expression: str, schema: str, context: str, owner: str | None = None) -> str:
    """Type checks an expression against a schema (JSON text: `datasets` with their `columns`,
    `measures`, `names`, each with a `name` and a `type`), in `context` (`cell`, `row` or
    `aggregate`), `owner` being the dataset that owns the expression. The result is JSON text
    `{"type": …, "diagnostics": […]}`; the type is null when the expression does not parse.
    Raises ValueError with the code `invalid_schema` or `unknown_context`."""

def compile_expression(expression: str, schema: str, owner: str | None = None) -> str:
    """Compiles an expression of a row context (a calculated column, a filter, a rule) against a
    schema (as `check_expression`), `owner` being the dataset that owns it. The result is JSON
    text: `{"ok": true, "type": …, "plan": …}` with the plan expression of the planner package, or
    `{"ok": false, "diagnostics": […]}`: the diagnostics of the checker (nothing is compiled
    then), or one `not_compiled` for a construct this version does not generate. Raises ValueError
    with the code `invalid_schema`."""

def function_signatures() -> str:
    """The signature table of the function library, as JSON text."""

def create(kind: str, client: int) -> bytes:
    """The state of a new, empty document of `kind`."""

def validate(
    kind: str,
    root: bytes,
    blocks: list[StoredBlock],
    update: bytes,
    block: tuple[str, int] | None = None,
) -> Problem | None:
    """Whether `update` to the root, or to `block`, is accepted: None, or why not."""

def materialise(kind: str, root: bytes, blocks: list[StoredBlock]) -> bytes:
    """The materialised content as JSON bytes: keys sorted, no spaces."""

def merge_updates(updates: list[bytes]) -> bytes:
    """Several updates of one part, such as a stored state and the updates after it, merged into
    one state."""

def replace(kind: str, root: bytes, content: bytes, client: int) -> bytes:
    """The update that turns the stored root state into the document holding `content` (JSON
    bytes, as `materialise` gives them), written as `client`, an id the state never used. Applied
    to the state, it gives exactly that content, as one update on the same root. Refused with
    `not_loaded` when the content has cells or the state names a block, and with `header` when the
    state is of an older schema version, with `client_used` when `client` already wrote to the
    state and with `client_range` when it is above 2^53 - 1 (as Yjs ids are)."""

def diff(kind: str, a: bytes, b: bytes) -> bytes:
    """What differs between two materialised contents, as JSON bytes: a list sorted by anchor of
    `{"path": ..., "change": "added" | "removed" | "changed"}`. An anchor is field names and
    element ids joined by `/`, such as `items/i_abc123/text` or `grid/12:3`."""
