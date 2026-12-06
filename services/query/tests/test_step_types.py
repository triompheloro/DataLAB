# SPDX-License-Identifier: AGPL-3.0-or-later
"""The step type framework: discovery, the module contract, validation and migration
(WP-M2-09; FR-CODE-004, FR-PREP-047; steps.md, "Step type definition")."""

from pathlib import Path
from typing import Any

import pytest
from datalab_common.errors import ValidationFailedError
from datalab_query.planner.steptypes import (
    StepRegistry,
    StepTypeRefusedError,
    check_step,
    load,
    require_valid,
)

from .steptypes_kit import write_type

REPO_STEPS = Path(__file__).resolve().parents[3] / "steps"


def step(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "id": "s_8f2k1q",
        "type": "fixture.keep",
        "type_version": 2,
        "enabled": True,
        "params": {"columns": ["id", "label"]},
    }
    return {**found, **changes}


@pytest.fixture
def steps_root(tmp_path: Path) -> Path:
    root = tmp_path / "steps"
    write_type(root)
    return root


def paths(error: pytest.ExceptionInfo[ValidationFailedError]) -> dict[str, str]:
    return {item.path: item.code for item in error.value.problems}


# --- Acceptance criterion 1: discovery and refusal at load ------------------------------------


@pytest.mark.req("FR-CODE-004")
def test_a_valid_directory_appears_in_the_catalogue_without_another_change(
    steps_root: Path,
) -> None:
    found = load(steps_root)
    assert found.refusals == []
    kept = found.types["fixture.keep"]
    assert kept.definition.language == "sql"
    assert kept.definition.targets == ("recipe", "notebook")
    assert kept.title == {"en": "Keep columns", "fr": "Garder des colonnes"}
    assert kept.summary == {"en": "Keep {columns}", "fr": "Garder {columns}"}


@pytest.mark.req("FR-CODE-004")
def test_adding_a_second_directory_adds_a_second_type(steps_root: Path) -> None:
    write_type(steps_root, "fixture_other", TYPE='"fixture.other"')
    assert sorted(load(steps_root).types) == ["fixture.keep", "fixture.other"]


@pytest.mark.req("FR-CODE-004")
def test_the_shipped_catalogue_holds_the_two_code_step_types() -> None:
    found = load(REPO_STEPS)
    assert found.refusals == []
    assert found.types["code.sql"].definition.language == "sql"
    assert found.types["code.python"].definition.targets == ("recipe",)


INVALID = {
    "no_step_object": ("module", "STEP is missing"),
    "bad_schema": ("SCHEMA", "{'type': 'nonsense'}"),
    "schema_not_object": ("SCHEMA", "{'type': 'array'}"),
    "version_zero": ("VERSION", "0"),
    "language_unknown": ("LANGUAGE", '"cobol"'),
    "no_targets": ("TARGETS", "()"),
    "unknown_target": ("TARGETS", '("recipe", "moon")'),
    "type_name_invalid": ("TYPE", '"Not A Type"'),
    "validate_not_callable": ("VALIDATE", "3"),
    "plan_not_callable": ("PLAN", "None"),
    "migration_gap": ("MIGRATIONS", "{}"),
    "form_unknown_control": ("FORM", '({"control": "sparkle", "param": "columns"},)'),
    "form_unknown_param": ("FORM", '({"control": "columns_picker", "param": "nothing"},)'),
}


@pytest.mark.req("FR-CODE-004")
@pytest.mark.parametrize("case", sorted(INVALID))
def test_an_invalid_module_is_refused_at_load_with_the_reason(tmp_path: Path, case: str) -> None:
    constant, text = INVALID[case]
    root = tmp_path / "steps"
    if constant == "module":
        write_type(root, module="# SPDX-License-Identifier: AGPL-3.0-or-later\nOTHER = 1\n")
    else:
        overrides: dict[str, Any] = {constant: text}
        write_type(root, **overrides)
    found = load(root)
    assert "fixture.keep" not in found.types
    assert [refusal.directory for refusal in found.refusals] == ["sql/fixture_keep"]
    assert found.refusals[0].reason  # a sentence, naming what is wrong
    with pytest.raises(StepTypeRefusedError) as raised:
        load(root, strict=True)
    assert raised.value.directory == "sql/fixture_keep"


@pytest.mark.req("FR-CODE-004")
def test_a_module_that_fails_to_import_is_refused_not_fatal(tmp_path: Path) -> None:
    root = tmp_path / "steps"
    write_type(root, module="raise RuntimeError('broken')\n")
    write_type(root, "fixture_ok", TYPE='"fixture.ok"')
    found = load(root)
    assert sorted(found.types) == ["fixture.ok"]
    assert found.refusals[0].directory == "sql/fixture_keep"


@pytest.mark.req("FR-CODE-004")
def test_a_missing_or_incomplete_translation_refuses_the_module(tmp_path: Path) -> None:
    cases: dict[str, dict[str, dict[str, str]]] = {
        "no_french": {"en": {"title": "T", "summary": "S"}},
        "no_title": {"en": {"summary": "S"}, "fr": {"summary": "S"}},
        "other_keys": {
            "en": {"title": "T", "summary": "S"},
            "fr": {"title": "T", "summary": "S", "extra": "x"},
        },
        "unknown_placeholder": {
            "en": {"title": "T", "summary": "Keep {nothing}"},
            "fr": {"title": "T", "summary": "Garder {nothing}"},
        },
        "none": {},
    }
    for name, texts in cases.items():
        root = tmp_path / name
        write_type(root, translations=texts)
        found = load(root)
        assert found.types == {}, name
        assert len(found.refusals) == 1, name


@pytest.mark.req("FR-CODE-004")
def test_a_directory_in_the_wrong_language_folder_or_with_another_name_is_refused(
    tmp_path: Path,
) -> None:
    write_type(tmp_path / "a", language_folder="python")  # a SQL type in the python folder
    write_type(tmp_path / "b", "other_name")  # the name must be the type's with `_` for `.`
    assert load(tmp_path / "a").types == {}
    assert load(tmp_path / "b").types == {}
    assert "directory" in load(tmp_path / "b").refusals[0].reason


@pytest.mark.req("FR-CODE-004")
def test_two_directories_claiming_one_type_are_both_refused(tmp_path: Path) -> None:
    write_type(tmp_path, "fixture_keep")
    write_type(tmp_path, "fixture_copy")  # same TYPE, another directory name
    found = load(tmp_path)
    assert "fixture.keep" not in found.types or len(found.refusals) >= 1
    assert any("fixture_copy" in refusal.directory for refusal in found.refusals)


@pytest.mark.req("FR-CODE-004")
def test_files_and_hidden_directories_are_passed_over(steps_root: Path) -> None:
    (steps_root / "sql" / ".gitkeep").write_text("")
    (steps_root / "sql" / "__pycache__").mkdir()
    (steps_root / "sql" / "README.md").write_text("notes")
    found = load(steps_root)
    assert sorted(found.types) == ["fixture.keep"]
    assert found.refusals == []


# --- Acceptance criterion 2: parameters, with the field named ----------------------------------


def registry(steps_root: Path) -> StepRegistry:
    return load(steps_root)


@pytest.mark.req("FR-PREP-047")
def test_a_valid_step_passes_and_the_defaults_are_not_invented(steps_root: Path) -> None:
    migrated, problems = check_step(registry(steps_root), step())
    assert problems == []
    assert migrated["params"] == {"columns": ["id", "label"]}


SCHEMA_CASES = {
    "required": (step(params={}), {"/params/columns": "missing"}),
    "wrong_type": (step(params={"columns": "id"}), {"/params/columns": "wrong_type"}),
    "too_few": (step(params={"columns": []}), {"/params/columns": "too_short"}),
    "item_wrong": (step(params={"columns": ["a", 3]}), {"/params/columns/1": "wrong_type"}),
    "item_empty": (step(params={"columns": [""]}), {"/params/columns/0": "too_short"}),
    "not_in_list": (
        step(params={"columns": ["a"], "mode": "other"}),
        {"/params/mode": "not_allowed"},
    ),
    "extra_field": (
        step(params={"columns": ["a"], "bogus": 1}),
        {"/params/bogus": "unknown_field"},
    ),
}


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("case", sorted(SCHEMA_CASES))
def test_a_step_violating_the_schema_is_refused_naming_the_field(
    steps_root: Path, case: str
) -> None:
    document, expected = SCHEMA_CASES[case]
    with pytest.raises(ValidationFailedError) as raised:
        require_valid(registry(steps_root), document, "/steps/3")
    assert paths(raised) == {f"/steps/3{path}": code for path, code in expected.items()}


@pytest.mark.req("FR-PREP-047")
def test_an_invariant_the_schema_cannot_state_is_refused_naming_the_field(
    steps_root: Path,
) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        require_valid(registry(steps_root), step(params={"columns": ["a", "a"]}), "/steps/0")
    assert paths(raised) == {"/steps/0/params/columns": "not_distinct"}


@pytest.mark.req("FR-PREP-047")
def test_a_broken_validate_function_is_refused_as_an_error_not_accepted(
    tmp_path: Path,
) -> None:
    write_type(tmp_path, VALIDATE="lambda params: 1 / 0")
    with pytest.raises(ValidationFailedError) as raised:
        require_valid(load(tmp_path), step(), "/steps/0")
    assert paths(raised) == {"/steps/0/params": "invalid_value"}


STEP_CASES = {
    "unknown_type": (step(type="nothing.here"), {"/steps/0/type": "unknown_step_type"}),
    "newer_version": (step(type_version=3), {"/steps/0/type_version": "unsupported_version"}),
    "no_version": (step(type_version=0), {"/steps/0/type_version": "unsupported_version"}),
    "bad_id": (step(id="s_ABCDEF"), {"/steps/0/id": "invalid_value"}),
    "enabled_not_boolean": (step(enabled="yes"), {"/steps/0/enabled": "wrong_type"}),
    "extra_member": (step(colour="red"), {"/steps/0/colour": "unknown_field"}),
    "params_missing": (
        {k: v for k, v in step().items() if k != "params"},
        {"/steps/0/params": "missing"},
    ),
}


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("case", sorted(STEP_CASES))
def test_the_step_object_itself_is_validated(steps_root: Path, case: str) -> None:
    document, expected = STEP_CASES[case]
    with pytest.raises(ValidationFailedError) as raised:
        require_valid(registry(steps_root), document, "/steps/0")
    assert paths(raised) == expected


@pytest.mark.req("FR-PREP-047")
def test_an_older_type_version_is_migrated_before_it_is_validated(steps_root: Path) -> None:
    migrated, problems = check_step(registry(steps_root), step(type_version=1))
    assert problems == []
    assert migrated["type_version"] == 2
    assert migrated["params"]["mode"] == "keep"


@pytest.mark.req("FR-PREP-047")
def test_a_migrated_step_is_still_validated_against_the_current_schema(
    steps_root: Path,
) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        require_valid(registry(steps_root), step(type_version=1, params={}), "/steps/0")
    assert "/steps/0/params/columns" in paths(raised)


@pytest.mark.req("FR-PREP-047")
def test_a_failing_migration_refuses_the_step(tmp_path: Path) -> None:
    write_type(tmp_path, MIGRATIONS="{1: lambda p: p['nothing']}")
    with pytest.raises(ValidationFailedError) as raised:
        require_valid(load(tmp_path), step(type_version=1), "/steps/0")
    assert paths(raised) == {"/steps/0/type_version": "unsupported_version"}
