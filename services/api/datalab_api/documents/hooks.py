# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each document kind adds to publication (collaboration.md, "Versions and publishing").

A kind registers, in its own module, a validation that runs before a document is published and an
effect that runs after it has been. The registries are empty in M1: no kind has either yet
(WP-M1-40, "Out of scope").
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import Final

from datalab_common.errors import FieldProblem

# The problems that would block publishing, from the materialised content (JSON bytes); empty when
# the document can be published.
Validator = Callable[[bytes], Sequence[FieldProblem]]
# What follows a publication, from the document and the number of the version published; True when
# it started a refresh that is not finished (the answer is then 202).
Publisher = Callable[[uuid.UUID, int], Awaitable[bool]]

VALIDATORS: Final[dict[str, Validator]] = {}
PUBLISHERS: Final[dict[str, Publisher]] = {}


def problems_of(kind: str, content: bytes) -> Sequence[FieldProblem]:
    """What blocks publishing a document of `kind` whose content is `content`."""
    validator = VALIDATORS.get(kind)
    return validator(content) if validator is not None else ()
