# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import NotRequired, TypedDict

import pytest
from datalab_common import errors, i18n
from pydantic import ConfigDict, TypeAdapter

pytestmark = pytest.mark.req("NFR-REL-007")

REFERENCE = "4bf92f3577b34da6a3ce929d0e0e4736"


# The problem JSON of API conventions, "Errors", written independently of the implementation.
class PositionSchema(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid", strict=True)  # type: ignore[misc]  # read by pydantic
    start: int
    end: int


class ErrorEntrySchema(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid", strict=True)  # type: ignore[misc]  # read by pydantic
    path: str
    code: str
    message: str
    position: NotRequired[PositionSchema]


class ProblemSchema(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid", strict=True)  # type: ignore[misc]  # read by pydantic
    type: str
    title: str
    status: int
    code: str
    detail: str
    reference: str
    errors: NotRequired[list[ErrorEntrySchema]]


PROBLEM = TypeAdapter(ProblemSchema)


def check_contract(body: dict[str, object]) -> None:
    PROBLEM.validate_python(body)
    code = body["code"]
    assert isinstance(code, str)
    assert code.islower()
    assert " " not in code
    assert body["type"] == f"https://datalab.invalid/errors/{code.replace('_', '-')}"
    assert body["reference"] == REFERENCE


@pytest.mark.parametrize("kind", sorted(errors.all_codes()))
def test_every_error_code_gives_problem_json_matching_the_contract(kind: str) -> None:
    classes: list[type[errors.DataLabError]] = [errors.DataLabError, *_subclasses()]
    error_class = next(cls for cls in classes if cls.code == kind)
    built = errors.problem(error_class(), reference=REFERENCE, language="en")
    check_contract(built.body)
    assert built.status == error_class.status
    assert ("errors" in built.body) == (built.status in {400, 422})


def _subclasses() -> list[type[errors.DataLabError]]:
    found: list[type[errors.DataLabError]] = []
    pending = list(errors.DataLabError.__subclasses__())
    while pending:
        kind = pending.pop()
        found.append(kind)
        pending.extend(kind.__subclasses__())
    return found


def test_field_problems_carry_a_pointer_a_message_and_a_range() -> None:
    error = errors.ValidationFailedError(
        problems=(
            errors.FieldProblem(
                "/measures/0/expression", "unknown_column", "invalid_value", errors.Position(4, 11)
            ),
            errors.FieldProblem("/name", "missing", "missing"),
        )
    )
    built = errors.problem(error, reference=REFERENCE, language="fr")
    check_contract(built.body)
    assert built.body["errors"] == [
        {
            "path": "/measures/0/expression",
            "code": "unknown_column",
            "message": "Cette valeur n'est pas valide",
            "position": {"start": 4, "end": 11},
        },
        {"path": "/name", "code": "missing", "message": "Ce champ est obligatoire"},
    ]
    assert built.headers["Content-Language"] == "fr"


def test_the_developer_message_never_reaches_the_body() -> None:
    built = errors.problem(
        errors.InternalError("SELECT * FROM secret_table at /var/lib/x"),
        reference=REFERENCE,
        language="en",
    )
    assert "secret_table" not in str(built.body)
    assert built.body["title"] == "Something went wrong on the server"


def test_retry_after_is_sent_for_rate_limits_and_unavailability() -> None:
    limited = errors.problem(
        errors.RateLimitedError(retry_after=30), reference=REFERENCE, language="en"
    )
    assert limited.headers["Retry-After"] == "30"
    conflict = errors.problem(
        errors.ConflictError(retry_after=30), reference=REFERENCE, language="en"
    )
    assert "Retry-After" not in conflict.headers


@pytest.mark.req("NFR-USE-004")
def test_every_code_has_a_title_and_a_detail_in_english_and_french() -> None:
    for language in i18n.LANGUAGES:
        for code in errors.all_codes():
            assert i18n.message(language, f"errors.{code}.title")
            assert i18n.message(language, f"errors.{code}.detail")


@pytest.mark.req("NFR-USE-004")
def test_the_message_files_define_the_same_keys() -> None:
    def keys(tree: object, prefix: str = "") -> set[str]:
        if not isinstance(tree, dict):
            return {prefix}
        return set().union(*(keys(value, f"{prefix}.{name}") for name, value in tree.items()))

    assert keys(i18n.catalogue("en")) == keys(i18n.catalogue("fr"))


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "en"),
        ("", "en"),
        ("fr-FR,fr;q=0.9,en;q=0.8", "fr"),
        ("de, en;q=0.5, fr;q=0.7", "fr"),
        ("en, fr", "en"),
        ("fr;q=bad, en;q=0.1", "en"),
        ("fr;q=0", "en"),
        ("de", "en"),
    ],
)
def test_the_language_follows_accept_language(header: str | None, expected: str) -> None:
    assert i18n.negotiate(header) == expected


def test_an_unknown_message_key_is_an_error() -> None:
    with pytest.raises(KeyError):
        i18n.message("en", "errors.no_such_code.title")
    with pytest.raises(KeyError):
        i18n.message("en", "errors")
    assert i18n.message("xx", "fields.missing") == "This field is required"
