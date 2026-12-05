# SPDX-License-Identifier: AGPL-3.0-or-later
import re
from pathlib import Path

import pytest
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.database import DatabaseSettings
from datalab_launcher.settings import LauncherSettings
from datalab_query.executor.settings import QuerySettings

EXAMPLE = Path(__file__).resolve().parents[3] / "deploy/compose/datalab.env.example"
GATEWAY = {
    "DL_TLS_MODE",
    "DL_ACME_CA",
    "DL_ALLOWED_CLIENT_RANGES",
    "DL_TRUSTED_PROXIES",
    "DL_CSP_REPORT_ONLY",
}
# Read by the operator tool and the identity server's entry point (images/keycloak) only.
IDENTITY = {"DL_SMTP_URL"}
ENTRY = re.compile(
    r"^# (?P<doc>[^-\n].*)\n#?(?P<name>DL_[A-Z0-9_]+)=(?P<default>.*)$", re.MULTILINE
)


@pytest.mark.req("NFR-OPS-003")
def test_the_example_file_documents_every_variable_with_its_default() -> None:
    documented = {
        match["name"]: (match["doc"], match["default"])
        for match in ENTRY.finditer(EXAMPLE.read_text(encoding="utf-8"))
    }
    declared = {
        variable.name: (variable.description, variable.default or "")
        for settings in (ApiSettings, DatabaseSettings, LauncherSettings, QuerySettings)
        for variable in config.variables(settings)
    }
    # The gateway and the identity server read their variables themselves (their entry points);
    # the services' are declared by their settings classes.
    assert {name: documented[name] for name in declared} == declared
    assert set(documented) - set(declared) == GATEWAY | IDENTITY


@pytest.mark.req("NFR-OPS-003")
def test_the_example_file_loads_as_a_valid_configuration(tmp_path: Path) -> None:
    active = tmp_path / "datalab.env"
    text = EXAMPLE.read_text(encoding="utf-8")
    active.write_text(re.sub(r"^#(DL_)", r"\1", text, flags=re.MULTILINE), encoding="utf-8")
    for settings in (ApiSettings, DatabaseSettings, LauncherSettings, QuerySettings):
        loaded = config.load(settings, {"DL_CONFIG_FILE": str(active)})
        assert loaded == config.load(settings, {})


@pytest.mark.req("NFR-OPS-003")
def test_the_example_file_explains_the_configuration_file_variable() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert f"# {config.CONFIG_FILE_VARIABLE} names a file" in text
