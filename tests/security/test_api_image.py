# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API image carries the document core without its test-only kind (WP-M1-37, criterion of the
sheet "datalab-core in the API image"; #158, decision 8; #155, decision 5).

The build itself fails when `kinds()` is not empty; these checks keep that guard from being
removed and keep the settings it relies on in place.
"""

import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "images/api/Dockerfile").read_text(encoding="utf-8")
BINDING = ROOT / "crates/dl-py/pyproject.toml"


@pytest.mark.req("T-API-08")
def test_the_development_build_has_the_scratch_kind_and_the_image_removes_it() -> None:
    maturin = tomllib.loads(BINDING.read_text(encoding="utf-8"))["tool"]["maturin"]
    # The line the image removes is the one that holds the setting, spelled as the image expects.
    assert maturin["features"] == ["scratch"]
    assert 'features = ["scratch"]' in BINDING.read_text(encoding="utf-8").splitlines()
    assert "sed -i '/^features = \\[\"scratch\"\\]$/d' crates/dl-py/pyproject.toml" in DOCKERFILE


@pytest.mark.req("T-API-08")
def test_the_image_build_fails_when_the_test_kind_is_still_in() -> None:
    assert "datalab_core.kinds()" in DOCKERFILE
    assert 'expected="[]"' in DOCKERFILE
    # The default build is the one without the kind (#158, decision 20).
    assert "ARG DL_TEST_KINDS=off" in DOCKERFILE


@pytest.mark.req("T-API-08")
def test_the_image_stays_non_root_and_without_a_compiler() -> None:
    final = DOCKERFILE.split("FROM python:3.14-slim-trixie", 2)[2]
    assert "USER 10001:10001" in final
    assert "cargo" not in final.replace("--from=build", "")
    assert "gcc" not in final
