# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bundled identity server or an external provider only (WP-M1-06; ADR-0013): what the
operator tool starts and checks, and what the gateway routes, in each mode."""

import importlib.util
import json
import ssl
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType

import pytest
from datalab_common.testing import issue_certificates

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy/compose/compose.yaml"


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


def env_file(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "datalab.env"
    path.write_text("\n".join(["DL_HOSTNAME=localhost", *lines, ""]), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"DL_AUTH_BUNDLED_IDP": "no"}, "DL_AUTH_BUNDLED_IDP: must be true or false"),
        ({"DL_AUTH_BUNDLED_IDP": "false"}, "DL_OIDC_ISSUER: must be one https:// address"),
        (
            {"DL_AUTH_BUNDLED_IDP": "false", "DL_OIDC_ISSUER": "http://sso.example"},
            "DL_OIDC_ISSUER",
        ),
        ({"DL_SMTP_URL": "mail.example.org"}, "DL_SMTP_URL: expected"),
        ({"DL_SMTP_URL": "smtp://user:secret@mail.example.org?from=a@b"}, "DL_SMTP_URL"),
    ],
)
def test_install_refuses_an_invalid_authentication_configuration(
    values: dict[str, str], message: str
) -> None:
    with pytest.raises(tool.OperatorError, match=message):
        tool.check_configuration({"DL_HOSTNAME": "localhost", **values})


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"DL_AUTH_BUNDLED_IDP": "false", "DL_OIDC_ISSUER": "https://sso.example/realms/x"},
        {
            "DL_SMTP_URL": "smtp://datalab%40example.org@mail.example.org:587?from=datalab@example.org"
        },
        {"DL_SMTP_URL": "smtps://mail.example.org?from=datalab@example.org"},
    ],
)
def test_valid_authentication_configurations_pass(values: dict[str, str]) -> None:
    tool.check_configuration({"DL_HOSTNAME": "localhost", **values})


def contexts(tmp_path: Path) -> tuple[object, object]:
    """The tool's context for a bundled installation, and for an external provider only."""
    (tmp_path / "bundled").mkdir()
    (tmp_path / "external").mkdir()
    bundled = tool.Context(env_file(tmp_path / "bundled"), "p")
    external = tool.Context(
        env_file(
            tmp_path / "external", "DL_AUTH_BUNDLED_IDP=false", "DL_OIDC_ISSUER=https://sso.example"
        ),
        "p",
    )
    return bundled, external


@pytest.mark.req("FR-WS-001")
def test_the_identity_server_is_started_only_when_bundled(tmp_path: Path) -> None:
    bundled, external = contexts(tmp_path)
    assert bundled.environment()["COMPOSE_PROFILES"] == "identity,sandbox"  # type: ignore[attr-defined]
    assert "keycloak" in bundled.long_running()  # type: ignore[attr-defined]
    assert external.environment()["COMPOSE_PROFILES"] == "sandbox"  # type: ignore[attr-defined]
    assert "keycloak" not in external.long_running()  # type: ignore[attr-defined]


def services(context: object) -> set[str]:
    result = subprocess.run(  # noqa: S603 - docker with fixed arguments
        [*context.compose("config", "--services")],  # type: ignore[attr-defined]  # the tool's Context
        capture_output=True,
        text=True,
        check=True,
        env=context.environment(),  # type: ignore[attr-defined]  # the tool's Context
        timeout=60,
    )
    return set(result.stdout.split())


@pytest.mark.req("FR-WS-001")
def test_without_the_bundled_server_compose_has_no_identity_container(tmp_path: Path) -> None:
    bundled, external = contexts(tmp_path)
    assert "keycloak" in services(bundled)
    assert "keycloak" not in services(external)
    assert {"gateway", "api", "postgres"} <= services(external)


def gateway_identity_routes(*environment: str) -> str:
    options = [part for item in environment for part in ("-e", item)]
    result = subprocess.run(  # noqa: S603 - docker with fixed arguments
        [  # noqa: S607 - the docker command found on PATH
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--tmpfs",
            "/config:uid=10001,gid=10001",
            "-e",
            "DL_HOSTNAME=localhost",
            *options,
            "--entrypoint",
            "sh",
            "datalab/gateway:dev",
            "-c",
            "datalab-gateway validate >/dev/null 2>&1; cat /config/generated/identity.caddy",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return result.stdout


@pytest.fixture(scope="module")
def gateway_image() -> None:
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


@pytest.mark.usefixtures("gateway_image")
def test_the_gateway_routes_the_sign_in_paths_only_when_bundled() -> None:
    routes = gateway_identity_routes()
    assert "reverse_proxy https://keycloak:8443" in routes
    for path in ("/auth/realms/datalab/*", "/auth/resources/*", "/auth/admin/datalab/console/*"):
        assert path in routes
    assert "respond @identity_other 404" in routes
    assert "master" not in routes
    assert gateway_identity_routes("DL_AUTH_BUNDLED_IDP=false").strip() == ""


class Discovery(BaseHTTPRequestHandler):
    issuer = ""

    def do_GET(self) -> None:
        body = json.dumps({"issuer": self.issuer}).encode()
        self.send_response(200 if self.path.endswith("/.well-known/openid-configuration") else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments: object) -> None:
        return


@pytest.fixture
def provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[str, type[Discovery]]]:
    """An HTTPS provider on this host whose certificate the check trusts."""
    root = issue_certificates(tmp_path / "pki", ["localhost"])
    server = HTTPServer(("127.0.0.1", 0), Discovery)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls = tmp_path / "pki" / "localhost" / "tls"
    context.load_cert_chain(tls / "cert.pem", tls / "key.pem")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    monkeypatch.setenv("SSL_CERT_FILE", str(root))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://localhost:{server.server_address[1]}/realms/company", Discovery
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.req("FR-WS-001")
def test_install_checks_that_the_external_provider_answers(
    provider: tuple[str, type[Discovery]], capsys: pytest.CaptureFixture[str]
) -> None:
    issuer, handler = provider
    handler.issuer = issuer
    tool.check_issuer({"DL_OIDC_ISSUER": issuer})
    assert f"Identity provider: {issuer} answers" in capsys.readouterr().out
    handler.issuer = "https://someone-else.example"
    with pytest.raises(tool.OperatorError, match="does not name"):
        tool.check_issuer({"DL_OIDC_ISSUER": issuer})


def test_install_refuses_a_provider_that_does_not_answer() -> None:
    with pytest.raises(tool.OperatorError, match="does not answer"):
        tool.check_issuer({"DL_OIDC_ISSUER": "https://127.0.0.1:9/realms/none"})


@pytest.mark.req("NFR-SEC-035")
def test_the_setup_code_is_random_and_kept_only_as_its_digest() -> None:
    import hashlib
    import re

    first, second = tool.setup_code(), tool.setup_code()
    assert first != second
    assert re.fullmatch(r"[A-Z2-7]{4}(-[A-Z2-7]{4}){7}", first)
    record = json.loads(tool.setup_record(first, 1_000))
    assert record == {
        "sha256": hashlib.sha256(first.replace("-", "").encode()).hexdigest(),
        "expires": 1_000 + 24 * 3600,
    }
    assert first not in tool.setup_record(first, 1_000)


@pytest.mark.req("NFR-SEC-035")
def test_the_setup_code_is_printed_even_when_the_services_do_not_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import argparse

    context = tool.Context(env_file(tmp_path), "p")

    def unhealthy(*arguments: object) -> None:
        raise tool.OperatorError("not healthy after 600 s: keycloak")

    monkeypatch.setattr(tool, "prerequisites", list)
    monkeypatch.setattr(tool, "sandbox_runtime", lambda: True)
    monkeypatch.setattr(tool, "checked", lambda *arguments, **options: b"")
    monkeypatch.setattr(tool, "record_images", lambda *arguments: "")
    monkeypatch.setattr(tool, "store_secrets", lambda *arguments: "ABCD-EFGH")
    monkeypatch.setattr(tool, "wait_until_healthy", unhealthy)
    arguments = argparse.Namespace(
        hostname=None,
        tls_mode="self-signed",
        acme_ca=None,
        acme_root=None,
        certificate=None,
        key=None,
        smtp_password_file=None,
        timeout=1.0,
    )
    with pytest.raises(tool.OperatorError, match="not healthy"):
        tool.install(arguments, context)
    # A later install keeps the secrets and cannot show the code again: it is printed first.
    assert "enter the setup code ABCD-EFGH" in capsys.readouterr().out


def test_install_writes_the_host_name_in_lower_case(tmp_path: Path) -> None:
    path = tmp_path / "datalab.env"
    tool.write_env(path, "DataLab.Corp.Example", "self-signed", None)
    assert tool.read_env(path)["DL_HOSTNAME"] == "datalab.corp.example"
