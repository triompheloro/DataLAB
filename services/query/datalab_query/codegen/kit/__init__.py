# SPDX-License-Identifier: AGPL-3.0-or-later
"""The test kit of the step types (WP-M2-24): fixture types for SQL and Python, seeded parameter
sets, a small database, and the checks every step type's tests call (round trip, determinism,
equivalence with the plan node, mutation). It is test material: nothing in a service imports it."""

from datalab_query.codegen.kit.checks import (
    Mutant,
    MutationReport,
    determinism,
    equivalence,
    mutants,
    mutation,
    round_trip,
    same_parameters,
)
from datalab_query.codegen.kit.data import Tables
from datalab_query.codegen.kit.params import CONTEXTS, parameter_sets
from datalab_query.codegen.kit.python_types import PYTHON_TYPES
from datalab_query.codegen.kit.sql_types import SQL_TYPES
from datalab_query.planner.steptypes import StepRegistry, StepType, loaded

FIXTURE_TYPES: tuple[StepType, ...] = (*SQL_TYPES, *PYTHON_TYPES)


def fixture_registry(*extra: StepType) -> StepRegistry:
    """The fixture types, and any others, as a registry; the code step types are not in it."""
    found = StepRegistry()
    for definition in (*FIXTURE_TYPES, *extra):
        names = {"en": definition.type, "fr": definition.type}
        found.types[definition.type] = loaded(definition, names, names)
    return found


__all__ = [
    "CONTEXTS",
    "FIXTURE_TYPES",
    "Mutant",
    "MutationReport",
    "Tables",
    "determinism",
    "equivalence",
    "fixture_registry",
    "mutants",
    "mutation",
    "parameter_sets",
    "round_trip",
    "same_parameters",
]
