# SPDX-License-Identifier: AGPL-3.0-or-later
"""Step types: the module contract, the loader that discovers and checks them, and the validation
and migration of a step against its type (steps.md, "Step type definition"; WP-M2-09; FR-CODE-004,
NFR-MNT-007).

A step type is one directory, `steps/<language>/<type with "." written "_">/`, holding a package
whose `__init__.py` defines `STEP` (a `StepType`) and whose `translations/en.json` and `fr.json`
give the `title` and the `summary`, the only visible text. `load` imports each directory, checks
it against the contract (steps/README.md) and either lists the type or refuses the directory with
the reason; a refused module never reaches the catalogue and never stops the others from loading.
Nothing here executes user content: the directories are the repository's own source.
"""

import importlib.util
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal, cast

from datalab_common.errors import FieldProblem, ValidationFailedError
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from datalab_query.planner.plan import PlanNode

LANGUAGES: Final = ("sql", "python")
TARGETS: Final = frozenset({"recipe", "notebook", "pipeline"})
CONTROLS: Final = frozenset(
    {
        "column_picker", "columns_picker", "condition_builder", "expression", "select", "number",
        "text", "toggle", "type_picker", "sort_list", "aggregation_list", "join_keys",
        "value_map", "dataset_picker", "code",
    }
)  # fmt: skip
TYPE_NAME: Final = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
STEP_ID: Final = r"^s_[a-z0-9]{6}$"
PLACEHOLDER: Final = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
MAX_ERRORS: Final = 50
# The codes a problem of a step can carry; each has a message in both languages (messages files,
# `fields.<code>`). An invariant of a type chooses among these or adds its own with its messages.
PROBLEM_CODES: Final = frozenset(
    {
        "missing", "unknown_field", "wrong_type", "not_allowed", "too_short", "too_long",
        "too_small", "too_large", "invalid_value", "unknown_step_type", "unsupported_version",
        "not_distinct", "invalid_combination",
    }
)  # fmt: skip
_KEYWORDS: Final = {
    "type": "wrong_type",
    "enum": "not_allowed",
    "const": "not_allowed",
    "minLength": "too_short",
    "minItems": "too_short",
    "minProperties": "too_short",
    "maxLength": "too_long",
    "maxItems": "too_long",
    "maxProperties": "too_long",
    "minimum": "too_small",
    "exclusiveMinimum": "too_small",
    "maximum": "too_large",
    "exclusiveMaximum": "too_large",
}
STEP_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": STEP_ID},
        "type": {"type": "string", "minLength": 1, "maxLength": 100},
        "type_version": {"type": "integer"},
        "name": {"type": "string", "maxLength": 500},
        "enabled": {"type": "boolean"},
        "inputs": {
            "type": "array",
            "maxItems": 64,
            "items": {"type": ["string", "object"], "maxLength": 200},
        },
        "output": {"type": "string", "minLength": 1, "maxLength": 200},
        "params": {"type": "object"},
        "code": {"type": ["string", "null"], "maxLength": 100_000},
        "note": {"type": "string", "maxLength": 5_000},
    },
    "required": ["id", "type", "type_version", "params"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True)
class Problem:
    """One thing wrong with a step, as an invariant of a type reports it: `path` is a JSON
    Pointer from the step (`/params/columns`), `code` a code of `PROBLEM_CODES` or the type's
    own."""

    path: str
    code: str


@dataclass(frozen=True, slots=True)
class PlanContext:
    """What a plan builder may know besides the parameters: the step's code (code steps), the
    names and columns of its inputs, the recipe's parameters and, for code steps, the way to read
    a dataset by name. It holds no data and no connection: a plan is built from parameters only."""

    step_id: str
    index: int
    code: str | None = None
    input_names: tuple[str, ...] = ()
    input_columns: tuple[tuple[str, ...] | None, ...] = ()
    recipe_parameters: Mapping[str, object] = field(default_factory=dict)
    resolver: Callable[[str], Any] | None = None


@dataclass(frozen=True)
class StepType:
    """The module contract (steps/README.md). `validate` states the invariants a JSON Schema
    cannot; `plan` turns parameters into a plan node over its inputs; generators and matchers per
    target are filled by WP-M2-24 and the type work packages."""

    type: str
    version: int
    language: Literal["sql", "python"]
    targets: tuple[str, ...]
    category: str
    params_schema: dict[str, Any]
    form: tuple[dict[str, Any], ...]
    requirements: tuple[str, ...]
    validate: Callable[[Mapping[str, Any]], Sequence[Problem]]
    plan: Callable[[Mapping[str, Any], Sequence[PlanNode], PlanContext], PlanNode]
    migrations: Mapping[int, Callable[[dict[str, Any]], dict[str, Any]]] = field(
        default_factory=dict
    )
    generators: Mapping[str, Callable[..., str]] = field(default_factory=dict)
    matchers: Mapping[str, Callable[..., Any]] = field(default_factory=dict)
    # A code step carries its text in the step's `code`, not in its parameters.
    takes_code: bool = False


@dataclass(frozen=True)
class LoadedType:
    definition: StepType
    title: dict[str, str]
    summary: dict[str, str]


def loaded(definition: StepType, title: dict[str, str], summary: dict[str, str]) -> LoadedType:
    return LoadedType(definition, title, summary)


@dataclass(frozen=True)
class Refusal:
    directory: str
    reason: str


class StepTypeRefusedError(Exception):
    """A directory does not honour the contract (strict loading)."""

    def __init__(self, directory: str, reason: str) -> None:
        super().__init__(f"{directory}: {reason}")
        self.directory = directory
        self.reason = reason


@dataclass
class StepRegistry:
    types: dict[str, LoadedType] = field(default_factory=dict)
    refusals: list[Refusal] = field(default_factory=list)

    def get(self, name: str) -> LoadedType | None:
        return self.types.get(name)

    def listed(self) -> list[LoadedType]:
        return [self.types[name] for name in sorted(self.types)]


# --- Loading ----------------------------------------------------------------------------------


def load(root: Path, *, strict: bool = False) -> StepRegistry:
    """Every valid step type under `root/sql` and `root/python`. With `strict`, the first
    directory that is not valid raises `StepTypeRefusedError`; otherwise it is recorded in
    `refusals` and passed over."""
    registry = StepRegistry()
    for language in LANGUAGES:
        folder = root / language
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue
            name = f"{language}/{entry.name}"
            try:
                found = _load_directory(entry, language)
                if found.definition.type in registry.types:
                    raise _ReasonError("another directory already defines this type")
            except _ReasonError as refused:
                if strict:
                    raise StepTypeRefusedError(name, str(refused)) from None
                registry.refusals.append(Refusal(name, str(refused)))
                continue
            registry.types[found.definition.type] = found
    return registry


class _ReasonError(Exception):
    """Why a directory is refused, in a sentence for the developer."""


def _load_directory(directory: Path, language: str) -> LoadedType:
    definition = _import(directory, language)
    _check_definition(definition, directory, language)
    title, summary = _translations(directory, definition)
    return LoadedType(definition, title, summary)


def _import(directory: Path, language: str) -> StepType:
    init = directory / "__init__.py"
    if not init.is_file():
        raise _ReasonError("the directory has no __init__.py")
    name = f"datalab_steps_{language}_{directory.name}"
    spec = importlib.util.spec_from_file_location(
        name, init, submodule_search_locations=[str(directory)]
    )
    if spec is None or spec.loader is None:
        raise _ReasonError("the directory cannot be imported")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:  # a module's own failure is a refusal, not a crash of the loader
        sys.modules.pop(name, None)
        raise _ReasonError(f"the module could not be imported ({type(error).__name__})") from None
    definition = getattr(module, "STEP", None)
    if not isinstance(definition, StepType):
        raise _ReasonError("STEP is missing or is not a StepType")
    return definition


def _check_definition(step: StepType, directory: Path, language: str) -> None:
    _check_identity(step, directory, language)
    _check_schema(step)
    for index, control in enumerate(step.form):
        _check_control(step, index, control)
    if not all(isinstance(item, str) and item for item in step.requirements):
        raise _ReasonError("requirements must be identifiers")
    if not callable(step.validate) or not callable(step.plan):
        raise _ReasonError("validate and plan must be functions")
    if set(step.migrations) != set(range(1, step.version)):
        raise _ReasonError("migrations must cover every version before the current one, once")
    for table, label in ((step.generators, "generators"), (step.matchers, "matchers")):
        if not set(table) <= set(step.targets) or not all(
            callable(item) for item in table.values()
        ):
            raise _ReasonError(f"{label} are functions, one per target of the type")
    if not all(callable(item) for item in step.migrations.values()):
        raise _ReasonError("a migration must be a function")


def _check_identity(step: StepType, directory: Path, language: str) -> None:
    if not TYPE_NAME.fullmatch(step.type):
        raise _ReasonError("type is not a valid identifier such as rows.filter")
    if directory.name != step.type.replace(".", "_"):
        raise _ReasonError(f"the directory must be named {step.type.replace('.', '_')}")
    if step.language not in LANGUAGES:
        raise _ReasonError("language is neither sql nor python")
    # `steps/sql` holds the recipe steps, `steps/python` the notebook and pipeline ones.
    if ("recipe" in step.targets) != (language == "sql"):
        raise _ReasonError("a recipe step belongs in steps/sql and any other step in steps/python")
    if not isinstance(step.version, int) or isinstance(step.version, bool) or step.version < 1:
        raise _ReasonError("version is a whole number from 1")
    if not step.targets or not set(step.targets) <= TARGETS:
        raise _ReasonError("targets must name one or more of " + ", ".join(sorted(TARGETS)))
    if not step.category or not isinstance(step.category, str):
        raise _ReasonError("category is missing")


def _check_schema(step: StepType) -> None:
    schema = step.params_schema
    if not isinstance(schema, dict):
        raise _ReasonError("params_schema must be a JSON Schema object")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        raise _ReasonError("params_schema is not a valid JSON Schema") from None
    if schema.get("type") != "object":
        raise _ReasonError("params_schema must describe an object")


def _check_control(step: StepType, index: int, control: dict[str, Any]) -> None:
    if not isinstance(control, dict) or control.get("control") not in CONTROLS:
        raise _ReasonError(f"form[{index}] names no known control")
    param = control.get("param")
    properties = step.params_schema.get("properties", {})
    # The one control that is not bound to a parameter is the code of a code step.
    if param not in properties and not (step.takes_code and param == "code"):
        raise _ReasonError(f"form[{index}] binds a parameter the schema does not have")


def _translations(directory: Path, step: StepType) -> tuple[dict[str, str], dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for language in ("en", "fr"):
        path = directory / "translations" / f"{language}.json"
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            raise _ReasonError(f"translations/{language}.json is missing or not JSON") from None
        valid = isinstance(content, dict) and all(
            isinstance(key, str) and isinstance(text, str) for key, text in content.items()
        )
        if not valid or set(content) != {"title", "summary"} or not content["title"]:
            raise _ReasonError(
                f"translations/{language}.json must hold a title and a summary, only"
            )
        found[language] = content
    properties = set(step.params_schema.get("properties", {}))
    for language, texts in found.items():
        unknown = set(PLACEHOLDER.findall(texts["summary"])) - properties
        if unknown:
            raise _ReasonError(f"the {language} summary names parameters the schema does not have")
    return (
        {language: texts["title"] for language, texts in found.items()},
        {language: texts["summary"] for language, texts in found.items()},
    )


# --- Validation and migration -----------------------------------------------------------------


def _pointer(parts: Sequence[object]) -> str:
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def schema_problems(schema: Mapping[str, Any], instance: object, base: str) -> list[FieldProblem]:
    """The problems of `instance` against `schema`, one per field, named by a JSON Pointer from
    `base`. A schema's own `$schema` is not followed anywhere."""
    found: list[FieldProblem] = []
    validator = Draft202012Validator(dict(schema))
    errors = sorted(validator.iter_errors(instance), key=lambda e: [str(p) for p in e.path])
    for error in errors[:MAX_ERRORS]:
        found.extend(_problems_of(error, base))
    return found[:MAX_ERRORS]


def _problems_of(error: ValidationError, base: str) -> list[FieldProblem]:
    where = base + _pointer(list(error.absolute_path))
    keyword = str(error.validator)
    expected = cast("Any", error.validator_value)
    if keyword == "required" and isinstance(error.instance, dict):
        return [
            FieldProblem(f"{where}/{name}", "missing", "missing")
            for name in expected
            if name not in error.instance
        ]
    if keyword == "additionalProperties" and isinstance(error.instance, dict):
        known = set(cast("Mapping[str, Any]", error.schema).get("properties", {}))
        return [
            FieldProblem(f"{where}{_pointer([name])}", "unknown_field", "unknown_field")
            for name in sorted(error.instance, key=str)
            if name not in known
        ]
    code = _KEYWORDS.get(keyword, "invalid_value")
    return [FieldProblem(where, code, code)]


def check_step(
    registry: StepRegistry, step: Mapping[str, Any], path: str = "", *, params: bool = True
) -> tuple[dict[str, Any], list[FieldProblem]]:
    """The step migrated to the current version of its type, and what is wrong with it: the
    step object itself, its type and version, its parameters against the schema and the type's
    invariants, and the code a code step must carry. With `params=False` the parameters are not
    checked (a disabled step passes its input through and its parameters do not run)."""
    found = schema_problems(STEP_SCHEMA, step, path)
    # A shape that is wrong cannot be migrated or read further.
    if found or not isinstance(step, dict):
        return dict(step), found
    kind = registry.get(step["type"])
    if kind is None:
        return dict(step), [FieldProblem(f"{path}/type", "unknown_step_type", "unknown_step_type")]
    definition = kind.definition
    migrated, problem = _migrated(definition, dict(step), path)
    if problem is not None:
        return dict(step), [problem]
    if definition.takes_code and not (isinstance(migrated.get("code"), str) and migrated["code"]):
        found.append(FieldProblem(f"{path}/code", "missing", "missing"))
    if params:
        found.extend(_param_problems(definition, migrated, path))
    return migrated, found


def _migrated(
    definition: StepType, step: dict[str, Any], path: str
) -> tuple[dict[str, Any], FieldProblem | None]:
    version = step["type_version"]
    refused = FieldProblem(f"{path}/type_version", "unsupported_version", "unsupported_version")
    if version < 1 or version > definition.version:
        return step, refused
    while version < definition.version:
        try:
            step = {**step, "params": definition.migrations[version](dict(step["params"]))}
        except Exception:  # a migration that fails refuses the step: its parameters are not read
            return step, refused
        version += 1
    return {**step, "type_version": version}, None


def _param_problems(definition: StepType, step: Mapping[str, Any], path: str) -> list[FieldProblem]:
    found = schema_problems(definition.params_schema, step["params"], f"{path}/params")
    if found:
        return found
    try:
        invariants = list(definition.validate(step["params"]))
    except Exception:  # a validator that fails refuses the parameters rather than accepting them
        return [FieldProblem(f"{path}/params", "invalid_value", "invalid_value")]
    return [FieldProblem(path + item.path, item.code, item.code) for item in invariants]


def require_valid(
    registry: StepRegistry, step: Mapping[str, Any], path: str = ""
) -> dict[str, Any]:
    """The migrated step; a step that is not valid is a `ValidationFailedError` naming each
    field. What generate, preview and publish call."""
    migrated, problems = check_step(registry, step, path)
    if problems:
        raise ValidationFailedError(problems=tuple(problems))
    return migrated
