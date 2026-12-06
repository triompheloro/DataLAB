# SPDX-License-Identifier: AGPL-3.0-or-later
"""The step type catalogue through the API (WP-M2-09; FR-CODE-004, FR-PREP-047, NFR-MNT-007):
a directory with a valid module is listed without another change, an invalid one is not, and a
step with parameters that break its schema or an invariant is refused with the field named."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from datalab_api.prepare import service as prepare
from datalab_common import errors
from datalab_common.errors import ValidationFailedError
from datalab_query.planner.steptypes import load

from .conftest import ORIGIN, ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
URL = "/api/v1/step-types"
MODULE = """# SPDX-License-Identifier: AGPL-3.0-or-later
from datalab_query.planner.plan import Column, Project, ProjectItem
from datalab_query.planner.steptypes import Problem, StepType


def validate(params):
    if len(set(params["columns"])) != len(params["columns"]):
        return [Problem("/params/columns", "not_distinct")]
    return []


def plan(params, inputs, context):
    items = tuple(ProjectItem(expression=Column(name=n), alias=n) for n in params["columns"])
    return Project(input=inputs[0], items=items)


STEP = StepType(
    type="columns.select",
    version=1,
    language="sql",
    targets=("recipe", "notebook"),
    category="columns",
    params_schema={
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"columns": {"type": "array", "minItems": 1, "items": {"type": "string"}}},
        "required": ["columns"],
        "additionalProperties": False,
    },
    form=({"control": "columns_picker", "param": "columns", "columns_from": "input"},),
    requirements=("FR-PREP-040",),
    validate=validate,
    plan=plan,
)
"""


def write(root: Path, directory: str, source: str, titles: bool = True) -> None:
    folder = root / "sql" / directory
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text(source)
    if titles:
        (folder / "translations").mkdir()
        (folder / "translations" / "en.json").write_text(
            json.dumps({"title": "Keep columns", "summary": "Keep {columns}"})
        )
        (folder / "translations" / "fr.json").write_text(
            json.dumps({"title": "Garder des colonnes", "summary": "Garder {columns}"})
        )


def use(api: ApiSite, root: Path) -> None:
    app: Any = api.transport.app
    app.state.steps_path = root


@pytest.mark.req("FR-CODE-004")
@pytest.mark.req("NFR-MNT-007")
async def test_a_directory_with_a_valid_module_is_listed_without_another_change(
    api_site: ApiSite, tmp_path: Path
) -> None:
    root = tmp_path / "steps"
    write(root, "columns_select", MODULE)
    use(api_site, root)
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        listed = await ada.get(URL)
    assert listed.status_code == 200
    assert_conforms(listed, "GET", URL)
    [item] = listed.json()["items"]
    assert item["type"] == "columns.select"
    assert item["version"] == 1
    assert item["language"] == "sql"
    assert item["targets"] == ["recipe", "notebook"]
    assert item["category"] == "columns"
    assert item["title"] == {"en": "Keep columns", "fr": "Garder des colonnes"}
    assert item["summary"] == {"en": "Keep {columns}", "fr": "Garder {columns}"}
    assert item["params_schema"]["required"] == ["columns"]
    assert item["form"][0]["control"] == "columns_picker"
    assert item["requirements"] == ["FR-PREP-040"]


@pytest.mark.req("FR-CODE-004")
async def test_an_invalid_module_is_not_listed(api_site: ApiSite, tmp_path: Path) -> None:
    root = tmp_path / "steps"
    write(root, "columns_select", MODULE)
    write(root, "broken", MODULE.replace('type="columns.select"', 'type="Not Valid"'))
    write(root, "no_titles", MODULE.replace("columns.select", "columns.other"), titles=False)
    use(api_site, root)
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        listed = await ada.get(URL)
    assert [item["type"] for item in listed.json()["items"]] == ["columns.select"]


@pytest.mark.req("FR-PREP-047")
async def test_the_shipped_catalogue_lists_the_code_steps(api_site: ApiSite) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        listed = await ada.get(URL)
    types = {item["type"]: item for item in listed.json()["items"]}
    assert {"code.sql", "code.python"} <= set(types)
    assert types["code.sql"]["language"] == "sql"
    assert types["code.python"]["targets"] == ["recipe"]
    assert types["code.sql"]["form"] == [{"control": "code", "param": "code", "language": "sql"}]


@pytest.mark.req("FR-PREP-047")
async def test_the_catalogue_needs_a_session(api_site: ApiSite) -> None:
    async with httpx.AsyncClient(transport=api_site.transport, base_url=ORIGIN) as anonymous:
        assert (await anonymous.get(URL)).status_code == 401


# --- Validation: generate, preview and publish call this -------------------------------------


def step(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "id": "s_8f2k1q",
        "type": "columns.select",
        "type_version": 1,
        "enabled": True,
        "params": {"columns": ["id"]},
    }
    return {**found, **changes}


@pytest.mark.req("FR-PREP-047")
async def test_a_step_violating_the_schema_or_an_invariant_is_refused_naming_the_field(
    api_site: ApiSite, tmp_path: Path
) -> None:
    root = tmp_path / "steps"
    write(root, "columns_select", MODULE)
    catalogue = load(root)
    prepare.require_valid_step(catalogue, step(), "/step")
    cases = {
        "/step/params/columns": (step(params={"columns": []}), "too_short"),
        "/step/params/columns/0": (step(params={"columns": [3]}), "wrong_type"),
        "/step/params/other": (step(params={"columns": ["a"], "other": 1}), "unknown_field"),
        "/step/params/columns#": (step(params={"columns": ["a", "a"]}), "not_distinct"),
    }
    for path, (document, code) in cases.items():
        with pytest.raises(ValidationFailedError) as raised:
            prepare.require_valid_step(catalogue, document, "/step")
        assert [(p.path, p.code) for p in raised.value.problems] == [(path.rstrip("#"), code)]


@pytest.mark.req("FR-PREP-047")
async def test_the_refusal_is_in_the_error_format_in_both_languages(
    api_site: ApiSite, tmp_path: Path
) -> None:
    root = tmp_path / "steps"
    write(root, "columns_select", MODULE)
    with pytest.raises(ValidationFailedError) as raised:
        prepare.require_valid_step(load(root), step(params={"columns": []}), "/step")
    body: dict[str, Any] = {
        language: errors.problem(raised.value, reference="r", language=language).body
        for language in ("en", "fr")
    }
    entry = {language: body[language]["errors"][0] for language in body}
    assert entry["en"]["path"] == entry["fr"]["path"] == "/step/params/columns"
    assert entry["en"]["code"] == "too_short"
    assert entry["en"]["message"] and entry["fr"]["message"]
    assert entry["en"]["message"] != entry["fr"]["message"]
