# SPDX-License-Identifier: AGPL-3.0-or-later
from email.message import Message
from importlib import metadata
from pathlib import Path
from unittest import mock

import licence_check
import pytest
from licence_check import Package

ALLOWED = {"MIT", "Apache-2.0", "GPL-3.0-or-later"}
FIXTURE = Path(__file__).parent / "fixtures" / "licences" / "refused.json"


@pytest.mark.req("NFR-MNT-001")
@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("MIT", True),
        ("GPL-2.0-only", False),
        ("MIT OR GPL-2.0-only", True),
        ("MIT AND GPL-2.0-only", False),
        ("(MIT OR Apache-2.0) AND GPL-3.0-or-later", True),
        ("EPL-2.0 OR GPL-3.0-or-later", True),
        ("Apache-2.0 WITH LLVM-exception", True),
    ],
)
def test_spdx_expressions_are_evaluated(expression: str, expected: bool) -> None:
    assert licence_check.is_allowed(expression, ALLOWED) is expected


@pytest.mark.req("NFR-MNT-001")
@pytest.mark.parametrize("text", ["The MIT License", "MIT OR", "(MIT", ""])
def test_text_that_is_not_an_spdx_expression_is_rejected(text: str) -> None:
    with pytest.raises(licence_check.ExpressionError):
        licence_check.is_allowed(text, ALLOWED)


@pytest.mark.req("NFR-MNT-001")
def test_a_licence_outside_the_allow_list_is_refused_and_named() -> None:
    problems = licence_check.problems([Package("npm", "copyleft-only", "2.0.0", "GPL-2.0-only")])
    assert problems == ["npm copyleft-only 2.0.0: licence 'GPL-2.0-only' is not on the allow-list"]


@pytest.mark.req("NFR-MNT-001")
def test_an_unknown_licence_is_refused_until_recorded() -> None:
    unknown = Package("npm", "mystery", "1.0.0", licence_check.UNKNOWN)
    recorded = Package("npm", "khroma", "2.1.0", licence_check.UNKNOWN)
    assert licence_check.problems([unknown, recorded]) == [
        "npm mystery 1.0.0: licence unknown; record it in tools/licence-records.toml"
    ]


@pytest.mark.req("NFR-MNT-001")
def test_the_command_fails_on_the_refused_fixture(capsys: pytest.CaptureFixture[str]) -> None:
    assert licence_check.main(["licence_check.py", "--packages", str(FIXTURE)]) == 1
    output = capsys.readouterr().out
    assert "copyleft-only" in output
    assert "left-pad" not in output


class FakeDistribution:
    def __init__(self, classifiers: list[str]) -> None:
        self.version = "1.0"
        self.metadata = Message()
        for classifier in classifiers:
            self.metadata["Classifier"] = classifier


@pytest.mark.req("NFR-MNT-001")
@pytest.mark.parametrize(
    ("classifiers", "expected"),
    [
        (["License :: OSI Approved :: MIT License"], "MIT"),
        (
            [
                "License :: OSI Approved :: MIT License",
                "License :: OSI Approved :: GNU General Public License v2 (GPLv2)",
            ],
            licence_check.UNKNOWN,
        ),
        (["License :: OSI Approved :: BSD License"], licence_check.UNKNOWN),
    ],
)
def test_every_licence_classifier_must_be_understood(classifiers: list[str], expected: str) -> None:
    with mock.patch.object(metadata, "distribution", return_value=FakeDistribution(classifiers)):
        assert licence_check.python_licence("demo", "1.0") == expected
