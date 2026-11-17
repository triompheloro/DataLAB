# SPDX-License-Identifier: AGPL-3.0-or-later
import re
from pathlib import Path

import pytest
from datalab_api.settings import ApiSettings
from datalab_common import config

EXAMPLE = Path(__file__).resolve().parents[3] / "deploy/compose/datalab.env.example"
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
        for variable in config.variables(ApiSettings)
    }
    assert documented == declared


@pytest.mark.req("NFR-OPS-003")
def test_the_example_file_loads_as_a_valid_configuration(tmp_path: Path) -> None:
    active = tmp_path / "datalab.env"
    text = EXAMPLE.read_text(encoding="utf-8")
    active.write_text(re.sub(r"^#(DL_)", r"\1", text, flags=re.MULTILINE), encoding="utf-8")
    assert config.load(ApiSettings, {"DL_CONFIG_FILE": str(active)}) == config.load(ApiSettings, {})


@pytest.mark.req("NFR-OPS-003")
def test_the_example_file_explains_the_configuration_file_variable() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert f"# {config.CONFIG_FILE_VARIABLE} names a file" in text
