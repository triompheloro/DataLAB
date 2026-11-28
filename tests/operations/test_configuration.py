# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operator tool's checks and the gateway's configurations, without a running stack."""

import importlib.util
import io
import subprocess
import tarfile
from pathlib import Path
from types import ModuleType

import pytest
from datalab_common.testing import issue_certificates

ROOT = Path(__file__).resolve().parents[2]


def operator_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "datalab_operator", ROOT / "deploy/cli/datalab_operator.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = operator_tool()


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"DL_ALLOWED_CLIENT_RANGES": "10.0.0.0/33"}, "10.0.0.0/33 is not an address range"),
        ({"DL_TRUSTED_PROXIES": "proxy.example"}, "DL_TRUSTED_PROXIES: proxy.example"),
        ({"DL_TLS_MODE": "letsencrypt"}, "DL_TLS_MODE: must be one of"),
        ({"DL_HOSTNAME": "bad host}"}, "DL_HOSTNAME: must be a host name or an address"),
        ({"DL_TLS_MODE": "auto"}, "DL_ACME_CA: must be one https:// address"),
        (
            {"DL_TLS_MODE": "auto", "DL_ACME_CA": "https://acme.internal/dir\n}"},
            "DL_ACME_CA",
        ),
    ],
)
def test_install_refuses_a_configuration_the_gateway_would_not_start_with(
    values: dict[str, str], message: str
) -> None:
    with pytest.raises(tool.OperatorError, match=message):
        tool.check_configuration({"DL_HOSTNAME": "localhost", **values})


def test_a_valid_configuration_passes_the_checks() -> None:
    tool.check_configuration(
        {
            "DL_HOSTNAME": "localhost",
            "DL_TLS_MODE": "auto",
            "DL_ACME_CA": "https://acme.internal:8443/directory",
            "DL_ALLOWED_CLIENT_RANGES": "10.0.0.0/8, fd00::/8",
            "DL_TRUSTED_PROXIES": "10.0.0.5",
        }
    )


@pytest.mark.parametrize("address", ["http://acme.internal", "https://a b", "https://x\nDL_X=1"])
def test_an_acme_address_must_be_one_https_address(tmp_path: Path, address: str) -> None:
    with pytest.raises(tool.OperatorError, match="one https:// address"):
        tool.write_env(tmp_path / "datalab.env", "localhost", "auto", address)


def test_a_host_name_must_be_a_name_or_an_address(tmp_path: Path) -> None:
    with pytest.raises(tool.OperatorError, match="not a valid name"):
        tool.write_env(tmp_path / "datalab.env", "local host", "self-signed", None)
    tool.write_env(tmp_path / "datalab.env", "10.1.2.3", "self-signed", None)
    assert "DL_HOSTNAME=10.1.2.3" in (tmp_path / "datalab.env").read_text(encoding="utf-8")


def test_a_provided_certificate_must_name_the_host_and_match_its_key(tmp_path: Path) -> None:
    issue_certificates(tmp_path / "a", ["datalab.example"])
    issue_certificates(tmp_path / "b", ["datalab.example"])
    certificate = tmp_path / "a/datalab.example/tls/cert.pem"
    key = tmp_path / "a/datalab.example/tls/key.pem"
    tool.check_provided(certificate, key, "datalab.example")
    with pytest.raises(tool.OperatorError, match=r"does not name other\.example"):
        tool.check_provided(certificate, key, "other.example")
    with pytest.raises(tool.OperatorError, match="does not belong"):
        tool.check_provided(
            certificate, tmp_path / "b/datalab.example/tls/key.pem", "datalab.example"
        )
    with pytest.raises(tool.OperatorError, match="does not exist"):
        tool.check_provided(tmp_path / "missing.pem", key, "datalab.example")


def verify(authority: Path, certificate: Path) -> bool:
    result = subprocess.run(  # noqa: S603 - openssl with fixed arguments
        ["openssl", "verify", "-CAfile", str(authority), str(certificate)],  # noqa: S607
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


@pytest.mark.req("NFR-SEC-001")
def test_the_gateway_and_the_probe_are_the_only_certificates_the_api_accepts(
    tmp_path: Path,
) -> None:
    tool.generate(tmp_path, "localhost", "self-signed")
    callers = tmp_path / "api/tls/callers.pem"
    assert verify(callers, tmp_path / "gateway/tls/cert.pem")
    assert verify(callers, tmp_path / "api/tls/probe/cert.pem")
    for service in ("api", "migrate", "postgres", "valkey"):
        assert not verify(callers, tmp_path / f"{service}/tls/cert.pem")
        assert verify(tmp_path / "authority.pem", tmp_path / f"{service}/tls/cert.pem")
    # The gateway's certificate is not one PostgreSQL or Valkey accepts.
    assert not verify(tmp_path / "postgres/tls/ca.pem", tmp_path / "gateway/tls/cert.pem")
    # Both authorities' keys are kept, in a folder no service mounts.
    kept = {path.name for path in (tmp_path / "authority").iterdir()}
    assert {"api-callers.key", "api-callers.pem", "ca.key", "ca.pem"} <= kept


@pytest.mark.req("NFR-SEC-001")
@pytest.mark.req("T-API-15")
def test_the_gateway_and_the_probe_are_the_only_certificates_the_sync_service_accepts(
    tmp_path: Path,
) -> None:
    tool.generate(tmp_path, "localhost", "self-signed")
    callers = tmp_path / "sync/tls/callers.pem"
    assert callers.read_bytes() == (tmp_path / "api/tls/callers.pem").read_bytes()
    assert verify(callers, tmp_path / "gateway/tls/cert.pem")
    assert verify(callers, tmp_path / "sync/tls/probe/cert.pem")
    for service in ("api", "migrate", "postgres", "valkey", "keycloak", "sync"):
        assert not verify(callers, tmp_path / f"{service}/tls/cert.pem")
    # The service's own certificate is the installation's: the gateway and the probe verify it.
    assert verify(tmp_path / "authority.pem", tmp_path / "sync/tls/cert.pem")
    assert verify(tmp_path / "sync/tls/ca.pem", tmp_path / "sync/tls/cert.pem")


@pytest.mark.req("T-API-16")
def test_the_sync_service_has_its_own_login_role_certificate_and_password(tmp_path: Path) -> None:
    tool.generate(tmp_path, "localhost", "self-signed")
    # PostgreSQL maps the certificate to the role by its common name.
    subject = subprocess.run(  # noqa: S603 - openssl with fixed arguments
        ["openssl", "x509", "-noout", "-subject", "-in", str(tmp_path / "sync/tls/cert.pem")],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "CN=datalab_sync_login" in subject.replace(" ", "")
    password = (tmp_path / "sync/database_password").read_text(encoding="utf-8")
    assert password == (tmp_path / "postgres/sync_password").read_text(encoding="utf-8")
    assert password not in {
        (tmp_path / "api/database_password").read_text(encoding="utf-8"),
        (tmp_path / "migrate/database_migration_password").read_text(encoding="utf-8"),
    }


def test_the_completion_marker_is_the_last_entry_of_the_archive(tmp_path: Path) -> None:
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "database_password").write_text("x", encoding="utf-8")
    with tarfile.open(fileobj=io.BytesIO(tool.archive(tmp_path))) as stream:
        members = stream.getmembers()
    assert members[-1].name == ".installed"
    assert {member.mode for member in members if member.isfile()} == {0o400}
    assert {member.uid for member in members} == {10001}


def gateway_validates(secrets: Path, *environment: str) -> subprocess.CompletedProcess[str]:
    options = [part for item in environment for part in ("-e", item)]
    return subprocess.run(  # noqa: S603 - docker with fixed arguments
        [  # noqa: S607 - the docker command found on PATH
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--tmpfs",
            "/config:uid=10001,gid=10001",
            "-v",
            f"{secrets}:/run/secrets/datalab:ro",
            "-e",
            "DL_HOSTNAME=localhost",
            *options,
            "datalab/gateway:dev",
            "validate",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@pytest.fixture(scope="module")
def gateway_secrets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    built = subprocess.run(  # noqa: S603 - docker with fixed arguments
        [  # noqa: S607 - the docker command found on PATH
            "docker",
            "build",
            "-q",
            "-f",
            str(ROOT / "images/gateway/Dockerfile"),
            "-t",
            "datalab/gateway:dev",
            str(ROOT),
        ],
        capture_output=True,
        check=False,
        timeout=900,
    )
    assert built.returncode == 0, built.stderr
    folder = tmp_path_factory.mktemp("gateway")
    tool.generate(folder, "localhost", "self-signed")
    acme_root = folder / "gateway" / "public" / "acme-root.pem"
    acme_root.write_bytes((folder / "authority.pem").read_bytes())
    for path in folder.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    return folder / "gateway"


@pytest.mark.parametrize(
    "environment",
    [
        ("DL_TLS_MODE=self-signed",),
        ("DL_TLS_MODE=provided",),
        ("DL_TLS_MODE=auto", "DL_ACME_CA=https://acme.internal/directory"),
        ("DL_TRUSTED_PROXIES=10.0.0.5,172.16.0.0/12", "DL_ALLOWED_CLIENT_RANGES=10.0.0.0/8"),
    ],
)
def test_the_gateway_configuration_is_valid_in_every_mode(
    gateway_secrets: Path, environment: tuple[str, ...]
) -> None:
    result = gateway_validates(gateway_secrets, *environment)
    assert "Valid configuration" in result.stdout + result.stderr, result.stderr


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        (("DL_TLS_MODE=letsencrypt",), "DL_TLS_MODE: must be auto, provided or self-signed"),
        (("DL_TLS_MODE=auto",), "DL_ACME_CA is required"),
        (("DL_TLS_MODE=auto", "DL_ACME_CA=http://acme.internal"), "must be an https:// address"),
    ],
)
def test_the_gateway_refuses_an_invalid_configuration(
    gateway_secrets: Path, environment: tuple[str, ...], message: str
) -> None:
    result = gateway_validates(gateway_secrets, *environment)
    assert result.returncode != 0
    assert message in result.stderr


class FakeVolume:
    """Stands for docker: the volume exists, and the marker check answers `code`."""

    def __init__(self, code: int) -> None:
        self.code = code
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **options: object) -> subprocess.CompletedProcess[bytes]:
        self.commands.append(list(command))
        code = self.code if "test" in command else 0
        return subprocess.CompletedProcess(command, code, b"", b"")


@pytest.mark.parametrize(("code", "message"), [(1, "is incomplete"), (125, "cannot read")])
def test_secrets_are_never_deleted_when_the_volume_is_incomplete_or_unreadable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: int, message: str
) -> None:
    docker = FakeVolume(code)
    monkeypatch.setattr(tool, "run", docker)
    context = tool.Context(env_file=tmp_path / "datalab.env", project="datalab-x")
    with pytest.raises(tool.OperatorError, match=message):
        tool.store_secrets(context, {"DL_HOSTNAME": "localhost"}, None)
    assert not any("rm" in command or "create" in command for command in docker.commands)


def test_complete_secrets_are_kept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    docker = FakeVolume(0)
    monkeypatch.setattr(tool, "run", docker)
    context = tool.Context(env_file=tmp_path / "datalab.env", project="datalab-x")
    tool.store_secrets(context, {"DL_HOSTNAME": "localhost"}, None)
    assert not any("create" in command for command in docker.commands)
