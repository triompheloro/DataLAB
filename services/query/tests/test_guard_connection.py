# SPDX-License-Identifier: AGPL-3.0-or-later
"""The second barrier: the locked-down DuckDB connection holds when the guard is bypassed on
purpose (query-engine.md, "User SQL guard"; WP-M2-09, acceptance criterion 4; NFR-SEC-007)."""

from pathlib import Path

import duckdb
import pytest
from datalab_query.guard.connection import locked_connection

from .helpers import make_extract

OUTSIDE = "/etc/hostname"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "storage"


ATTACKS = {
    "read_csv": f"select * from read_csv('{OUTSIDE}')",
    "read_csv_auto": f"select * from read_csv_auto('{OUTSIDE}')",
    "read_text": f"select * from read_text('{OUTSIDE}')",
    "read_blob": f"select * from read_blob('{OUTSIDE}')",
    "read_parquet outside": f"select * from read_parquet('{OUTSIDE}')",
    "replacement scan": "select * from '/etc/hostname.csv'",
    "glob": "select * from glob('/etc/*')",
    "copy out": "copy (select 1) to '/tmp/datalab-guard-test.csv'",
    "attach a file": "attach '/tmp/datalab-guard-test.db' as x",
    "install": "install httpfs",
    "load": "load httpfs",
    "http": "select * from read_csv('http://127.0.0.1:9/x.csv')",
    "s3": "select * from read_parquet('s3://bucket/x.parquet')",
    "re-open external access": "set enable_external_access = true",
    "allow a directory": "set allowed_directories = ['/']",
    "autoload": "set autoload_known_extensions = true",
    "autoinstall": "set autoinstall_known_extensions = true",
    "unlock": "set lock_configuration = false",
    "change the memory limit": "set memory_limit = '100TB'",
    "export database": "export database '/tmp/datalab-guard-test-export'",
    "create a secret": "create secret s (type s3, key_id 'a', secret 'b')",
    "pragma": "pragma enable_external_access = true",
    "temp directory": "set temp_directory = '/tmp/datalab-guard-test-spill'",
    "home directory": "set home_directory = '/'",
    "enable logging to a file": "set enable_logging = true",
}


@pytest.mark.req("NFR-SEC-007")
@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("attack", sorted(ATTACKS))
def test_the_connection_refuses_what_the_guard_would_have_refused(root: Path, attack: str) -> None:
    root.mkdir()
    with locked_connection(root) as engine, pytest.raises(duckdb.Error):
        engine.execute(ATTACKS[attack]).fetchall()
    assert not Path("/tmp/datalab-guard-test.csv").exists()  # noqa: S108 - the attack's target
    assert not Path("/tmp/datalab-guard-test.db").exists()  # noqa: S108


@pytest.mark.req("NFR-SEC-007")
def test_the_connection_still_reads_the_extract_folder(root: Path) -> None:
    source, _ = make_extract(root, 5)
    with locked_connection(root) as engine:
        path = root / source.files[0]
        assert engine.execute(f"select count(*) from read_parquet('{path}')").fetchall() == [(5,)]


@pytest.mark.req("NFR-SEC-007")
def test_the_configuration_cannot_be_changed_whatever_the_setting(root: Path) -> None:
    root.mkdir()
    with locked_connection(root) as engine:
        for setting in ("threads", "enable_external_access", "lock_configuration", "extension_directory"):
            with pytest.raises(duckdb.Error):
                engine.execute(f"set {setting} = 1")


@pytest.mark.req("NFR-SEC-007")
def test_the_connection_is_configured_to_load_and_install_no_extension(root: Path) -> None:
    root.mkdir()
    with locked_connection(root) as engine:
        settings = {
            name: engine.execute(f"select current_setting('{name}')").fetchone()
            for name in (
                "autoload_known_extensions",
                "autoinstall_known_extensions",
                "enable_external_access",
                "lock_configuration",
            )
        }
    assert settings == {
        "autoload_known_extensions": (False,),
        "autoinstall_known_extensions": (False,),
        "enable_external_access": (False,),
        "lock_configuration": (True,),
    }
