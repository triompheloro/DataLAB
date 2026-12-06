# SPDX-License-Identifier: AGPL-3.0-or-later

"""The second barrier: the locked-down DuckDB connection holds when the guard is bypassed on
purpose (query-engine.md, "User SQL guard"; WP-M2-09, acceptance criterion 4; NFR-SEC-007)."""

from pathlib import Path

import duckdb
import pytest
from datalab_query.guard.connection import locked_connection

from .helpers import make_extract


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "storage"


@pytest.mark.req("NFR-SEC-007")
@pytest.mark.req("FR-PREP-047")
def test_the_connection_refuses_what_the_guard_would_have_refused(root: Path) -> None:
    root.mkdir()
    survived = []
    for statement in (
        "select * from read_csv('/etc/hostname')",
        "select * from read_csv_auto('/etc/hostname')",
        "select * from read_text('/etc/hostname')",
        "select * from read_blob('/etc/hostname')",
        "select * from read_parquet('/etc/hostname')",
        "select * from '/etc/hostname.csv'",
        "select * from glob('/etc/*')",
        "copy (select 1) to '/tmp/datalab-guard-test.csv'",
        "attach '/tmp/datalab-guard-test.db' as x",
        "install httpfs",
        "load httpfs",
        "select * from read_csv('http://127.0.0.1:9/x.csv')",
        "select * from read_parquet('s3://bucket/x.parquet')",
        "set enable_external_access = true",
        "set allowed_directories = ['/']",
        "set autoload_known_extensions = true",
        "set autoinstall_known_extensions = true",
        "set lock_configuration = false",
        "set memory_limit = '100TB'",
        "export database '/tmp/datalab-guard-test-export'",
        "create secret s (type s3, key_id 'a', secret 'b')",
        "pragma enable_external_access = true",
        "set temp_directory = '/tmp/datalab-guard-test-spill'",
        "set home_directory = '/'",
        "set enable_logging = true",
    ):
        with locked_connection(root) as engine:
            try:
                engine.execute(statement).fetchall()
            except duckdb.Error:
                continue
            survived.append(statement)
    assert survived == []
    assert not Path("/tmp/datalab-guard-test.csv").exists()  # noqa: S108 - the attack's target
    assert not Path("/tmp/datalab-guard-test.db").exists()  # noqa: S108


@pytest.mark.req("NFR-SEC-007")
def test_the_connection_still_reads_the_extract_folder(root: Path) -> None:
    source, _ = make_extract(root, 5)
    with locked_connection(root) as engine:
        path = root / source.files[0]
        assert engine.execute("select count(*) from read_parquet(?)", [str(path)]).fetchall() == [
            (5,)
        ]


@pytest.mark.req("NFR-SEC-007")
def test_the_configuration_cannot_be_changed_whatever_the_setting(root: Path) -> None:
    root.mkdir()
    with locked_connection(root) as engine:
        for statement in (
            "set threads = 1",
            "set enable_external_access = 1",
            "set lock_configuration = 1",
            "set extension_directory = '/tmp'",
        ):
            with pytest.raises(duckdb.Error):
                engine.execute(statement)


@pytest.mark.req("NFR-SEC-007")
def test_the_connection_is_configured_to_load_and_install_no_extension(root: Path) -> None:
    root.mkdir()
    with locked_connection(root) as engine:
        settings = {
            name: engine.execute("select current_setting(?)", [name]).fetchone()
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


@pytest.mark.req("NFR-SEC-007")
def test_a_connection_can_be_narrowed_to_the_folders_of_the_plan(root: Path) -> None:
    mine, _ = make_extract(root, 5)
    other, _ = make_extract(root, 3)
    folder = (root / mine.files[0]).parent
    with locked_connection(root, allowed=[folder]) as engine:
        count = engine.execute("select count(*) from read_parquet(?)", [str(root / mine.files[0])])
        assert count.fetchall() == [(5,)]
        with pytest.raises(duckdb.Error):
            engine.execute("select count(*) from read_parquet(?)", [str(root / other.files[0])])
