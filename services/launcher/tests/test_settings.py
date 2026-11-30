# SPDX-License-Identifier: AGPL-3.0-or-later
"""Development mode and the registry of images (NFR-SEC-020; #185, decisions 2 and 5)."""

import pytest
from datalab_common import config
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.testing import BASE, PARSER, environment


@pytest.mark.req("NFR-SEC-020")
def test_development_mode_is_refused_without_the_operator_setting() -> None:
    values = environment()
    values.pop("DL_LAUNCHER_ALLOW_DEVELOPMENT")
    with pytest.raises(config.ConfigurationError, match="DL_LAUNCHER_ALLOW_DEVELOPMENT"):
        config.load(LauncherSettings, values)


@pytest.mark.req("NFR-SEC-020")
def test_development_mode_is_allowed_with_the_operator_setting() -> None:
    found = config.load(LauncherSettings, environment())
    assert found.runtime == "development"
    assert found.images == (("base", BASE), ("parser", PARSER))


@pytest.mark.req("NFR-SEC-001")
def test_the_launcher_does_not_start_without_internal_tls() -> None:
    with pytest.raises(config.ConfigurationError, match="DL_INTERNAL_TLS"):
        config.load(LauncherSettings, environment(DL_INTERNAL_TLS="off"))


@pytest.mark.req("T-LCH-03")
@pytest.mark.parametrize(
    "images",
    ["base=ubuntu:latest", "base=sha256:abc", f"other={BASE}", f"base={BASE},base={BASE}", "base"],
)
def test_an_image_that_is_not_a_pinned_digest_is_refused(images: str) -> None:
    with pytest.raises(config.ConfigurationError, match="DL_LAUNCHER_IMAGES"):
        config.load(LauncherSettings, environment(DL_LAUNCHER_IMAGES=images))


@pytest.mark.req("T-LCH-03")
def test_a_repository_digest_is_a_pinned_digest() -> None:
    reference = "registry.example/datalab/sandbox-base@sha256:" + "d" * 64
    found = config.load(LauncherSettings, environment(DL_LAUNCHER_IMAGES=f"base={reference}"))
    assert found.images == (("base", reference),)
