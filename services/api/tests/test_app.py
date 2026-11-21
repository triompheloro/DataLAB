# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service without a database server; tests/integration starts it with one."""

import json
import shutil
import ssl
from pathlib import Path

import pytest
from datalab_api.__main__ import main
from datalab_api.app import build
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.database import Database
from datalab_common.testing import write_master_key
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

PLANTED = "Planted-Secret-5521"


def settings(storage: Path) -> ApiSettings:
    return config.load(ApiSettings, {"DL_STORAGE_PATH": str(storage)})


def unreachable_database() -> Database:
    # Nothing listens on port 1; connecting fails at once.
    return Database(create_async_engine("postgresql+asyncpg://datalab@127.0.0.1:1/datalab"))


@pytest.fixture
def environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A valid configuration whose database is never reached: migrations are off."""
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    for name in ("database_password", "database_migration_password", "valkey_password"):
        (secrets / name).write_text(PLANTED, encoding="utf-8")
    write_master_key(secrets)
    monkeypatch.setenv("DL_SECRETS_PATH", str(secrets))
    monkeypatch.setenv("DL_STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setenv("DL_DATABASE_MIGRATE", "off")
    monkeypatch.setenv("DL_INTERNAL_TLS", "off")
    monkeypatch.setenv("DL_DATABASE_HOST", "127.0.0.1")
    monkeypatch.setenv("DL_DATABASE_PORT", "1")
    return tmp_path


@pytest.mark.req("NFR-OPS-004")
def test_the_api_is_not_ready_while_the_database_is_unreachable(tmp_path: Path) -> None:
    client = TestClient(build(settings(tmp_path / "storage"), unreachable_database()))
    assert client.get("/healthz").json() == {"status": "ok"}
    response = client.get("/readyz")
    assert (response.status_code, response.json()["checks"]) == (
        503,
        {"storage": "ok", "database": "failed"},
    )


@pytest.mark.req("NFR-OPS-004")
def test_the_api_is_not_ready_without_its_storage_volume(tmp_path: Path) -> None:
    app = build(settings(tmp_path / "storage"), unreachable_database())
    shutil.rmtree(tmp_path / "storage")  # the volume is unmounted
    response = TestClient(app).get("/readyz")
    assert (response.status_code, response.json()["checks"]["storage"]) == (503, "failed")


@pytest.mark.req("NFR-OPS-003")
def test_the_api_reads_the_storage_path() -> None:
    assert config.load(ApiSettings, {}).storage_path == Path("/var/lib/datalab/storage")
    with pytest.raises(config.ConfigurationError, match="DL_STORAGE_PATH"):
        config.load(ApiSettings, {"DL_STORAGE_PATH": "relative"})


@pytest.mark.req("NFR-OPS-003")
def test_an_invalid_value_stops_the_api_naming_the_variable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DL_HTTP_PORT", PLANTED)
    monkeypatch.setenv("DL_STORAGE_PATH", PLANTED)
    assert main() == 2
    out = capsys.readouterr()
    assert out.err.splitlines() == [
        "DataLab api cannot start: invalid configuration",
        "  DL_HTTP_PORT: must be a port number from 1 to 65535",
        "  DL_STORAGE_PATH: must be an absolute path",
    ]
    assert PLANTED not in out.err + out.out


def test_an_unusable_storage_volume_stops_the_api(
    environment: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = environment / "file"
    blocker.write_text("not a folder", encoding="utf-8")
    monkeypatch.setenv("DL_STORAGE_PATH", str(blocker / "storage"))
    assert main() == 1
    line = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (line["event"], line["level"]) == ("service.start_failed", "error")
    assert str(blocker) not in json.dumps(line)


def test_a_valid_configuration_starts_the_servers(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[ApiSettings] = []

    async def fake_serve(app: object, loaded: ApiSettings) -> None:
        started.append(loaded)

    monkeypatch.setattr("datalab_common.server.serve", fake_serve)
    assert main() == 0
    assert started[0].storage_path == environment / "storage"


def test_running_the_module_exits_with_the_status_of_main(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runpy

    async def fake_serve(app: object, loaded: ApiSettings) -> None:
        return None

    monkeypatch.setattr("datalab_common.server.serve", fake_serve)
    with pytest.raises(SystemExit) as exited:
        # By path: the module is already imported by this file, under its own name.
        runpy.run_path(str(Path(main.__code__.co_filename)), run_name="__main__")
    assert exited.value.code == 0


@pytest.mark.req("NFR-OPS-003")
def test_a_missing_database_password_stops_the_api(
    environment: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (environment / "secrets" / "database_password").unlink()
    assert main() == 2
    assert "secret 'database_password' cannot be read" in capsys.readouterr().err


def test_a_missing_valkey_password_stops_the_api(
    environment: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (environment / "secrets" / "valkey_password").unlink()
    assert main() == 2
    assert "secret 'valkey_password' cannot be read" in capsys.readouterr().err


def test_invalid_database_settings_are_reported_with_the_others(
    environment: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DL_HTTP_PORT", "0")
    monkeypatch.setenv("DL_DATABASE_MIGRATE", "sometimes")
    monkeypatch.setenv("DL_DATABASE_POOL_SIZE", "0")
    assert main() == 2
    err = capsys.readouterr().err
    assert "DL_HTTP_PORT" in err
    assert "DL_DATABASE_MIGRATE: must be auto or off" in err
    assert "DL_DATABASE_POOL_SIZE: must be a whole number of at least 1" in err


def test_the_api_stops_when_migrations_cannot_be_applied(
    environment: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DL_DATABASE_MIGRATE", "auto")
    assert main() == 1
    line = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (line["event"], line["level"]) == ("database.migration_failed", "error")
    assert PLANTED not in json.dumps(line)


def test_internal_tls_reaches_the_database_with_the_service_certificate(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datalab_common.testing import issue_certificates

    issue_certificates(environment / "authority", ["api"])
    tls_folder = environment / "authority" / "api" / "tls"
    (environment / "secrets" / "tls").mkdir()
    for name in ("ca.pem", "cert.pem", "key.pem"):
        (environment / "secrets" / "tls" / name).write_bytes((tls_folder / name).read_bytes())
    monkeypatch.setenv("DL_INTERNAL_TLS", "on")
    connected: list[object] = []
    original = Database.connect

    def recording(*arguments: object, **options: object) -> Database:
        connected.append(options.get("tls"))
        return original(*arguments, **options)  # type: ignore[arg-type]  # forwarded as received

    monkeypatch.setattr(Database, "connect", recording)

    async def fake_serve(app: object, loaded: object) -> None:
        return None

    monkeypatch.setattr("datalab_common.server.serve", fake_serve)
    assert main() == 0
    assert connected
    assert all(isinstance(context, ssl.SSLContext) for context in connected)


@pytest.mark.req("NFR-SEC-002")
@pytest.mark.req("T-STO-06")
@pytest.mark.parametrize(
    ("change", "message"), [("missing", "no master key"), ("permissive", "readable by others")]
)
def test_the_api_refuses_to_start_without_a_usable_master_key(
    environment: Path, capsys: pytest.CaptureFixture[str], change: str, message: str
) -> None:
    folder = environment / "secrets" / "keys" / "master"
    if change == "missing":
        (folder / "current").unlink()
    else:
        (folder / f"{'a' * 32}.key").chmod(0o640)
    assert main() == 2
    assert message in capsys.readouterr().err


@pytest.mark.req("FR-WS-052")
def test_the_api_refuses_to_start_without_its_audit_checkpoint_key(
    environment: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (environment / "secrets" / "keys" / "audit_checkpoint.key").chmod(0o644)
    assert main() == 2
    assert "audit checkpoint key" in capsys.readouterr().err


@pytest.mark.req("FR-WS-001")
def test_with_a_public_host_name_the_api_signs_in_with_its_client_secret(
    environment: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from datalab_common.testing import issue_certificates

    secrets = environment / "secrets"
    root = issue_certificates(environment / "pki", ["api"])
    (secrets / "tls").mkdir()
    shutil.copy(root, secrets / "tls" / "ca.pem")
    monkeypatch.setenv("DL_HOSTNAME", "datalab.example")
    started: list[object] = []

    async def fake_serve(app: object, loaded: ApiSettings) -> None:
        state = app.state  # type: ignore[attr-defined]  # the application
        started.extend((state.authentication, state.accounts))

    monkeypatch.setattr("datalab_common.server.serve", fake_serve)
    # Without the client secret, the API does not start.
    assert main() == 2
    assert "oidc_client_secret" in capsys.readouterr().err
    (secrets / "oidc_client_secret").write_text(PLANTED, encoding="utf-8")
    # Nor without the bundled identity server's administration client (#57, decision 15).
    assert main() == 2
    assert "admin_client_secret" in capsys.readouterr().err
    (secrets / "admin_client_secret").write_text(PLANTED + "-admin", encoding="utf-8")
    assert main() == 0
    configured, accounts = started
    assert configured.origin == "https://datalab.example"  # type: ignore[attr-defined]
    assert PLANTED not in repr(configured)
    assert PLANTED not in repr(accounts)


@pytest.mark.req("FR-VER-004")
@pytest.mark.parametrize(("raw", "days"), [(None, 30), ("1", 1), ("3650", 3650)])
def test_the_recycle_bin_keeps_objects_the_configured_days(
    tmp_path: Path, raw: str | None, days: int
) -> None:
    values = {"DL_STORAGE_PATH": str(tmp_path)}
    if raw is not None:
        values["DL_RECYCLE_BIN_DAYS"] = raw
    assert config.load(ApiSettings, values).recycle_bin_days == days


@pytest.mark.req("FR-VER-004")
@pytest.mark.parametrize("raw", ["0", "3651", "-1", "ten", "٣"])
def test_a_recycle_bin_retention_out_of_range_is_refused(tmp_path: Path, raw: str) -> None:
    with pytest.raises(config.ConfigurationError, match="DL_RECYCLE_BIN_DAYS"):
        config.load(ApiSettings, {"DL_STORAGE_PATH": str(tmp_path), "DL_RECYCLE_BIN_DAYS": raw})


@pytest.mark.req("NFR-SEC-022")
def test_the_operators_outgoing_destinations_are_read(tmp_path: Path) -> None:
    values = {"DL_STORAGE_PATH": str(tmp_path), "DL_EGRESS_ALLOW": "mail=smtp.example.org:587"}
    [entry] = config.load(ApiSettings, values).egress_allow
    assert (entry.purpose, entry.host, entry.ports) == (
        "mail",
        "smtp.example.org",
        frozenset({587}),
    )
    assert config.load(ApiSettings, {"DL_STORAGE_PATH": str(tmp_path)}).egress_allow == ()


@pytest.mark.req("NFR-SEC-022")
def test_a_malformed_list_of_outgoing_destinations_stops_the_api(tmp_path: Path) -> None:
    values = {"DL_STORAGE_PATH": str(tmp_path), "DL_EGRESS_ALLOW": "smtp.example.org:587"}
    with pytest.raises(config.ConfigurationError, match="DL_EGRESS_ALLOW"):
        config.load(ApiSettings, values)
