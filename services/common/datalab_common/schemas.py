# SPDX-License-Identifier: AGPL-3.0-or-later
"""The base of every request schema (NFR-SEC-008; conventions.md, "Resource shape", rule 3;
#70, decision 8).

A request model refuses fields it does not declare, so that no server-controlled field can be
slipped in (mass assignment, `T-API-01`). Every string and list it declares must be bounded:
`tests/security/test_request_bounds.py` reads the generated OpenAPI file and fails on any that
is not.
"""

from pydantic import BaseModel, ConfigDict


class Request(BaseModel):
    """A request body: unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")
