# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `datalab` operator tool (deployment.md, "Installation"): install, status, logs, doctor.

It needs only Python 3 and the commands `docker` (Engine with the Compose plugin) and `openssl`
on the host. `install` checks the prerequisites, writes `datalab.env` when it does not exist,
generates every secret into the secrets volume (NFR-SEC-035), starts the stack, waits until every
service is healthy and prints the address. Running it again keeps the configuration and the
secrets, and brings the stack up to date.

Secrets are generated in a private temporary folder, copied into the volume by a container
running as the DataLab user, and the folder is deleted. They never reach `datalab.env`, the
Compose file or the terminal, with one exception: the one-time setup code of the first
administrator, printed once by the install that generates it (authentication.md, "Tokens") and
kept only as its SHA-256.
"""

import argparse
import base64
import contextlib
import hashlib
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

HERE = Path(__file__).resolve().parent
COMPOSE_DIR = HERE.parent / "compose"
COMPOSE_FILE = COMPOSE_DIR / "compose.yaml"
EXAMPLE = COMPOSE_DIR / "datalab.env.example"
DEFAULT_PROJECT: Final = "datalab"
TLS_MODES: Final = ("auto", "provided", "self-signed")
DEFAULT_RANGES: Final = "10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 fc00::/7 127.0.0.0/8 ::1/128"
MINIMUM_ENGINE: Final = (26, 0)
MINIMUM_COMPOSE: Final = (2, 27)
LONG_RUNNING: Final = ("gateway", "api", "sync", "postgres", "valkey", "launcher")
# The bundled identity server: a Compose profile, started unless DL_AUTH_BUNDLED_IDP=false.
IDENTITY: Final = "keycloak"
IDENTITY_PROFILE: Final = "identity"
# The launcher and the sandbox images: always enabled (sandbox.md, "Launcher").
SANDBOX_PROFILE: Final = "sandbox"
# The sandbox images the operator tool builds, by role; the launcher runs them by digest.
SANDBOX_IMAGES: Final = (
    ("base", "datalab/sandbox-base:dev"),
    ("parser", "datalab/sandbox-parser:dev"),
)
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
BUNDLED_REALM: Final = "/auth/realms/datalab"
ONE_SHOT: Final = ("migrate",)
INSTALLED_MARKER: Final = ".installed"
SMTP_ADDRESS = re.compile(
    r"smtps?://([A-Za-z0-9._%+-]+@)?[A-Za-z0-9.-]+(:\d{1,5})?/?\?from=[A-Za-z0-9._%+@-]+"
)
ACME_ADDRESS = re.compile(r"https://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~/%-]*)?")
HOSTNAME = re.compile(
    r"(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
)


class OperatorError(Exception):
    """Stops a command with a message for the operator."""


@dataclass(frozen=True)
class Context:
    env_file: Path
    project: str

    @property
    def secrets_volume(self) -> str:
        return f"{self.project}_secrets"

    def compose(self, *arguments: str) -> list[str]:
        return [
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--file",
            str(COMPOSE_FILE),
            "--env-file",
            str(self.env_file),
            *arguments,
        ]

    def environment(self) -> dict[str, str]:
        values = read_env(self.env_file) if self.env_file.exists() else {}
        profiles = ",".join(
            [*([IDENTITY_PROFILE] if bundled_identity(values) else []), SANDBOX_PROFILE]
        )
        return {
            **os.environ,
            "DATALAB_ENV_FILE": str(self.env_file),
            "COMPOSE_PROFILES": profiles,
            # The sandbox network's name, and the group of the runtime socket (compose.yaml).
            "COMPOSE_PROJECT_NAME": self.project,
            "DL_DOCKER_GID": docker_socket_group(),
        }

    def long_running(self) -> tuple[str, ...]:
        values = read_env(self.env_file) if self.env_file.exists() else {}
        return (*LONG_RUNNING, IDENTITY) if bundled_identity(values) else LONG_RUNNING


def docker_socket_group() -> str:
    """The group id that owns the container runtime's socket, for the launcher (0 if none)."""
    try:
        return str(Path("/var/run/docker.sock").stat().st_gid)
    except OSError:
        return "0"


def bundled_identity(values: dict[str, str]) -> bool:
    """Whether the bundled identity server runs (DL_AUTH_BUNDLED_IDP, default true)."""
    return values.get("DL_AUTH_BUNDLED_IDP", "true").lower() != "false"


def set_env_value(path: Path, name: str, value: str) -> None:
    """Set `name=value` in the configuration file: in place of the line that sets it, or of the
    commented default the example shows, or at the end."""
    lines = path.read_text(encoding="utf-8").splitlines()
    for wanted in (f"{name}=", f"#{name}="):
        for index, line in enumerate(lines):
            if line.strip().startswith(wanted):
                lines[index] = f"{name}={value}"
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                return
    path.write_text("\n".join([*lines, f"{name}={value}"]) + "\n", encoding="utf-8")


def record_images(context: Context) -> str:
    """Write the digests of the sandbox images just built to DL_LAUNCHER_IMAGES: the launcher
    runs only these, each by digest (T-LCH-03). Run at each install, so that an upgrade that
    rebuilds the images points the launcher at the new ones."""
    found = []
    for role, tag in SANDBOX_IMAGES:
        identifier = (
            checked(["docker", "image", "inspect", "--format", "{{.Id}}", tag], context=context)
            .decode()
            .strip()
        )
        if not IMAGE_ID.fullmatch(identifier):
            raise OperatorError(f"the sandbox image {tag} cannot be identified")
        found.append(f"{role}={identifier}")
    value = ",".join(found)
    set_env_value(context.env_file, "DL_LAUNCHER_IMAGES", value)
    return value


def run(
    command: Sequence[str],
    *,
    context: Context | None = None,
    stdin: bytes | None = None,
    capture: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command of the host (docker, openssl) with fixed arguments."""
    return subprocess.run(  # noqa: S603 - fixed commands; arguments are not shell-interpreted
        list(command),
        input=stdin,
        capture_output=capture,
        check=False,
        env=context.environment() if context else None,
    )


def checked(
    command: Sequence[str], *, context: Context | None = None, stdin: bytes | None = None
) -> bytes:
    result = run(command, context=context, stdin=stdin)
    if result.returncode != 0:
        detail = (result.stderr or b"").decode(errors="replace").strip().splitlines()
        raise OperatorError(
            f"{' '.join(command[:3])} failed: {detail[-1] if detail else 'no output'}"
        )
    return result.stdout or b""


# --- Configuration -----------------------------------------------------------------------


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            name, _, value = stripped.partition("=")
            values[name.strip()] = value.strip().strip("'\"")
    return values


def write_env(path: Path, hostname: str, tls_mode: str, acme_ca: str | None) -> None:
    """Write datalab.env from the example, with the values the installation asked for."""
    if not HOSTNAME.fullmatch(hostname) and not _is_address(hostname):
        raise OperatorError("the host name is not a valid name or address")
    if tls_mode not in TLS_MODES:
        raise OperatorError(f"the TLS mode is one of {', '.join(TLS_MODES)}")
    if tls_mode == "auto" and not acme_ca:
        raise OperatorError("--acme-ca is required with --tls-mode auto")
    if acme_ca is not None and not ACME_ADDRESS.fullmatch(acme_ca):
        raise OperatorError("--acme-ca must be one https:// address")
    # Lower case: host names are compared without case, and the services compare them exactly.
    chosen = [f"DL_HOSTNAME={hostname.lower()}", f"DL_TLS_MODE={tls_mode}"]
    if acme_ca:
        chosen.append(f"DL_ACME_CA={acme_ca}")
    header = "# Written by `datalab install`. It holds no secret.\n" + "\n".join(chosen) + "\n\n"
    path.write_text(header + EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    path.chmod(0o644)


def _is_address(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def ranges(values: dict[str, str]) -> list[str]:
    raw = values.get("DL_ALLOWED_CLIENT_RANGES") or DEFAULT_RANGES
    return [item for item in re.split(r"[,\s]+", raw) if item]


def public_ranges(listed: list[str]) -> tuple[list[str], list[str]]:
    """The listed ranges that contain public addresses, and those that do not parse."""
    public, invalid = [], []
    for item in listed:
        try:
            network = ipaddress.ip_network(item, strict=False)
        except ValueError:
            invalid.append(item)
            continue
        if not (network.is_private or network.is_loopback or network.is_link_local):
            public.append(item)
    return public, invalid


def check_configuration(values: dict[str, str]) -> None:
    """Refuse a configuration the gateway would not start with, before touching the stack."""
    _, invalid = public_ranges(ranges(values))
    proxies = [item for item in re.split(r"[,\s]+", values.get("DL_TRUSTED_PROXIES", "")) if item]
    _, invalid_proxies = public_ranges(proxies)
    problems = [f"DL_ALLOWED_CLIENT_RANGES: {item} is not an address range" for item in invalid]
    hostname = values.get("DL_HOSTNAME", "")
    if not (HOSTNAME.fullmatch(hostname) or _is_address(hostname)):
        problems.append("DL_HOSTNAME: must be a host name or an address")
    problems += [f"DL_TRUSTED_PROXIES: {item} is not an address range" for item in invalid_proxies]
    mode = values.get("DL_TLS_MODE", "self-signed")
    if mode not in TLS_MODES:
        problems.append(f"DL_TLS_MODE: must be one of {', '.join(TLS_MODES)}")
    if mode == "auto" and not ACME_ADDRESS.fullmatch(values.get("DL_ACME_CA", "")):
        problems.append("DL_ACME_CA: must be one https:// address with DL_TLS_MODE=auto")
    problems += identity_problems(values)
    if problems:
        raise OperatorError("invalid configuration: " + "; ".join(problems))


def identity_problems(values: dict[str, str]) -> list[str]:
    bundled = values.get("DL_AUTH_BUNDLED_IDP", "true").lower()
    if bundled not in {"true", "false"}:
        return ["DL_AUTH_BUNDLED_IDP: must be true or false"]
    issuer = values.get("DL_OIDC_ISSUER", "")
    if bundled == "false" and not ACME_ADDRESS.fullmatch(issuer):
        return ["DL_OIDC_ISSUER: must be one https:// address with DL_AUTH_BUNDLED_IDP=false"]
    smtp = values.get("DL_SMTP_URL", "")
    if smtp and not SMTP_ADDRESS.fullmatch(smtp):
        return ["DL_SMTP_URL: expected smtp://[user@]host[:port]?from=address (or smtps://)"]
    return []


def check_issuer(values: dict[str, str]) -> None:
    """In external-only mode, the provider named by DL_OIDC_ISSUER must answer with its
    discovery document and name itself as that issuer (ADR-0013)."""
    issuer = values["DL_OIDC_ISSUER"].rstrip("/")
    address = f"{issuer}/.well-known/openid-configuration"
    try:
        # The operator's own provider, named in datalab.env; https only (identity_problems).
        with urllib.request.urlopen(address, timeout=15) as response:  # noqa: S310
            document = json.loads(response.read(1_000_000))
    except (OSError, ValueError) as error:
        raise OperatorError(f"DL_OIDC_ISSUER: {address} does not answer ({error})") from None
    if not isinstance(document, dict) or str(document.get("issuer", "")).rstrip("/") != issuer:
        raise OperatorError(f"DL_OIDC_ISSUER: {address} does not name {issuer} as its issuer")
    print(f"Identity provider: {issuer} answers")


def check_provided(certificate_file: Path, key_file: Path, hostname: str) -> None:
    """The operator's certificate exists, is valid now, names the host and matches its key."""
    for path in (certificate_file, key_file):
        if not path.is_file():
            raise OperatorError(f"{path} does not exist")
    host_check = "-checkip" if _is_address(hostname) else "-checkhost"
    valid = run(["openssl", "x509", "-in", str(certificate_file), "-noout", "-checkend", "0"])
    if valid.returncode != 0:
        raise OperatorError("the certificate has expired or cannot be read")
    names = run(["openssl", "x509", "-in", str(certificate_file), "-noout", host_check, hostname])
    if names.returncode != 0 or b" does match " not in (names.stdout or b""):
        raise OperatorError(f"the certificate does not name {hostname}")
    from_certificate = checked(
        ["openssl", "x509", "-in", str(certificate_file), "-noout", "-pubkey"]
    )
    from_key = checked(["openssl", "pkey", "-in", str(key_file), "-pubout"])
    if from_certificate != from_key:
        raise OperatorError("the key does not belong to the certificate")


# --- Secrets -----------------------------------------------------------------------------


def password() -> str:
    return secrets.token_urlsafe(32)


SETUP_CODE_LIFETIME: Final = 24 * 3600


def setup_code() -> str:
    """A one-time setup code: 160 random bits in base 32, in groups of four."""
    raw = base64.b32encode(secrets.token_bytes(20)).decode()
    return "-".join(raw[index : index + 4] for index in range(0, len(raw), 4))


def setup_record(code: str, now: float) -> str:
    """What the identity server keeps of the setup code: its SHA-256 and its expiry."""
    digest = hashlib.sha256(code.replace("-", "").upper().encode()).hexdigest()
    return json.dumps({"sha256": digest, "expires": int(now) + SETUP_CODE_LIFETIME})


def openssl(*arguments: str | Path) -> None:
    checked(["openssl", *map(str, arguments)])


def authority(folder: Path, name: str, title: str) -> tuple[Path, Path]:
    """A self-signed authority: `name`.pem and `name`.key in `folder`."""
    root, key = folder / f"{name}.pem", folder / f"{name}.key"
    openssl(
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-nodes",
        "-keyout",
        key,
        "-out",
        root,
        "-days",
        "3650",
        "-subj",
        f"/CN={title}",
        "-addext",
        "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
    )
    return root, key


def certificate(
    target: Path,
    name: str,
    root: Path,
    root_key: Path,
    *,
    days: int = 825,
    common_name: str | None = None,
) -> None:
    """A certificate for `name` in `target`: cert.pem and key.pem, server and client use. Its
    common name is `common_name` when given: PostgreSQL compares it with the role."""
    target.mkdir(parents=True, exist_ok=True)
    alternative = f"IP:{name}" if _is_address(name) else f"DNS:{name}"
    extensions = target / "extensions.cnf"
    extensions.write_text(
        f"subjectAltName={alternative}\nextendedKeyUsage=serverAuth,clientAuth\n"
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n",
        encoding="utf-8",
    )
    request = target / "request.csr"
    openssl(
        "req",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-nodes",
        "-keyout",
        target / "key.pem",
        "-out",
        request,
        "-subj",
        f"/CN={common_name or name}",
    )
    openssl(
        "x509",
        "-req",
        "-in",
        request,
        "-CA",
        root,
        "-CAkey",
        root_key,
        "-CAcreateserial",
        "-out",
        target / "cert.pem",
        "-days",
        str(days),
        "-extfile",
        extensions,
    )
    request.unlink()
    extensions.unlink()


def launcher_secrets(folder: Path, keep: Path, root: Path, root_key: Path) -> None:
    """The launcher's certificates. It starts containers, so it accepts only the API service and
    the worker: its callers' authority (kept in `keep`) issues their client certificate
    (`api/launcher-client/`) and the launcher's own probe's."""
    launch, launch_key = authority(keep, "launcher-callers", "DataLab launcher callers")
    certificate(folder / "launcher" / "tls", "launcher", root, root_key)
    shutil.copy(root, folder / "launcher" / "tls" / "ca.pem")
    shutil.copy(launch, folder / "launcher" / "tls" / "callers.pem")
    certificate(folder / "launcher" / "tls" / "probe", "launcher-probe", launch, launch_key)
    certificate(folder / "api" / "launcher-client", "api", launch, launch_key)


def generate(
    folder: Path,
    hostname: str,
    tls_mode: str,
    provided: tuple[Path, Path] | None = None,
    acme_root: Path | None = None,
    smtp_password: str | None = None,
) -> str:
    """Every secret of an installation, laid out as the secrets volume: one folder per service.
    Returns the first administrator's setup code, which is kept only as its digest.

    - Passwords of PostgreSQL's roles (owner, services, the sync service's, the identity
      server's) and of Valkey.
    - The installation's authority, which issues each service's certificate. Its key stays in
      `authority/`, which no service mounts, so later certificates can be issued.
    - The authority of the API's callers, which issues the gateway's certificate and the API's
      own health probe's: the API accepts only those (secrets-and-crypto.md, "TLS": only the
      expected peers). PostgreSQL maps certificate names to roles; Valkey's password is given
      only to the services that use it.
    - The gateway's public certificate (self-signed mode) or the operator's (provided mode).
    - The master key, token signing key and audit checkpoint key of "Key hierarchy".
    - The identity server's: its database password, its bootstrap administrator's password (of
      the `master` realm, which the gateway never exposes), the API client's secret, shared with
      the API, and the mail server's password when one was given.

    The marker that says the secrets are complete is not written here: see `archive`."""
    keep = folder / "authority"
    keep.mkdir()
    root, root_key = authority(keep, "ca", "DataLab installation authority")
    callers, callers_key = authority(keep, "api-callers", "DataLab API callers")
    # PostgreSQL accepts each role only from the certificate whose common name is that role.
    roles = {
        "api": "datalab",
        "migrate": "datalab_owner",
        "keycloak": "keycloak",
        "sync": "datalab_sync_login",
    }
    for service in ("api", "migrate", "sync", "postgres", "valkey", "keycloak"):
        certificate(
            folder / service / "tls", service, root, root_key, common_name=roles.get(service)
        )
        shutil.copy(root, folder / service / "tls" / "ca.pem")
    # The API accepts calls only from certificates of its callers' authority.
    shutil.copy(callers, folder / "api" / "tls" / "callers.pem")
    certificate(folder / "api" / "tls" / "probe", "api-probe", callers, callers_key)
    # The sync service, like the API, accepts calls only from the gateway and its own health probe.
    shutil.copy(callers, folder / "sync" / "tls" / "callers.pem")
    certificate(folder / "sync" / "tls" / "probe", "sync-probe", callers, callers_key)
    certificate(folder / "gateway" / "tls", "gateway", callers, callers_key)
    launcher_secrets(folder, keep, root, root_key)
    shutil.copy(root, folder / "gateway" / "tls" / "ca.pem")

    owner, services, superuser, valkey = password(), password(), password(), password()
    identity, client, administration, sync = password(), password(), password(), password()
    files = {
        "postgres/keycloak_password": identity,
        "keycloak/database_password": identity,
        "keycloak/admin_password": password(),
        "keycloak/oidc_client_secret": client,
        "api/oidc_client_secret": client,
        # The API's administration client of the realm: invitations (#57, decision 15).
        "keycloak/admin_client_secret": administration,
        "api/admin_client_secret": administration,
        "postgres/superuser_password": superuser,
        "postgres/owner_password": owner,
        "postgres/services_password": services,
        "migrate/database_migration_password": owner,
        "api/database_password": services,
        # The sync service's login role, a member of datalab_sync (#158, decision 6).
        "postgres/sync_password": sync,
        "sync/database_password": sync,
        "valkey/password": valkey,
        # The rate limits' counters (authentication.md, "Rate limits").
        "api/valkey_password": valkey,
        "valkey/valkey.conf": valkey_configuration(valkey),
    }
    for name, content in files.items():
        (folder / name).write_text(content, encoding="utf-8")

    # The identity server's JDBC driver reads its client key in PKCS #8 DER form.
    keycloak_tls = folder / "keycloak" / "tls"
    openssl(
        "pkcs8",
        "-topk8",
        "-nocrypt",
        "-outform",
        "DER",
        "-in",
        keycloak_tls / "key.pem",
        "-out",
        keycloak_tls / "key.pk8",
    )
    if smtp_password is not None:
        (folder / "keycloak" / "smtp_password").write_text(smtp_password, encoding="utf-8")
    code = setup_code()
    (folder / "keycloak" / "setup_code").write_text(
        setup_record(code, time.time()), encoding="utf-8"
    )

    keys = folder / "api" / "keys"
    keys.mkdir()
    master = keys / "master"
    master.mkdir()
    first = secrets.token_hex(16)
    (master / f"{first}.key").write_bytes(secrets.token_bytes(32))
    (master / "current").write_text(first + "\n", encoding="utf-8")
    (keys / "audit_checkpoint.key").write_bytes(secrets.token_bytes(32))
    openssl("genpkey", "-algorithm", "ed25519", "-out", keys / "token_signing.pem")

    public = folder / "gateway" / "public"
    if tls_mode == "self-signed":
        certificate(public, hostname, root, root_key, days=397)
    elif tls_mode == "provided":
        if provided is None:
            raise OperatorError("--certificate and --key are required with --tls-mode provided")
        public.mkdir()
        shutil.copy(provided[0], public / "cert.pem")
        shutil.copy(provided[1], public / "key.pem")
    elif acme_root is not None:
        public.mkdir()
        shutil.copy(acme_root, public / "acme-root.pem")
    shutil.copy(root, folder / "authority.pem")
    return code


def valkey_configuration(secret: str) -> str:
    folder = "/run/secrets/datalab/tls"
    return "\n".join(
        [
            "# Written by `datalab install`: TLS only, a password, no persistence.",
            "port 0",
            "tls-port 6379",
            f"tls-cert-file {folder}/cert.pem",
            f"tls-key-file {folder}/key.pem",
            f"tls-ca-cert-file {folder}/ca.pem",
            "tls-auth-clients yes",
            "tls-protocols TLSv1.3",
            "bind * -::*",
            "protected-mode yes",
            'save ""',
            "appendonly no",
            f"requirepass {secret}",
            "",
        ]
    )


def archive(folder: Path, *, marker: bool = True) -> bytes:
    """The generated secrets as a tar stream: folders 0700, files 0400, owned by the reader.
    The marker that says the secrets are complete comes last, so an interrupted copy is not
    taken for a complete one by the next install."""
    buffer = io.BytesIO()

    def entry(info: tarfile.TarInfo, directory: bool) -> tarfile.TarInfo:
        info.uid = info.gid = 10001
        info.uname = info.gname = "datalab"
        info.mode = 0o700 if directory else 0o400
        return info

    with tarfile.open(fileobj=buffer, mode="w") as stream:
        for path in sorted(folder.rglob("*")):
            info = entry(
                stream.gettarinfo(str(path), arcname=str(path.relative_to(folder))), path.is_dir()
            )
            if path.is_dir():
                stream.addfile(info)
            else:
                with path.open("rb") as content:
                    stream.addfile(info, content)
        if marker:
            done = entry(tarfile.TarInfo(INSTALLED_MARKER), directory=False)
            done.size = 2
            stream.addfile(done, io.BytesIO(b"1\n"))
    return buffer.getvalue()


@contextlib.contextmanager
def private_folder() -> Iterator[Path]:
    folder = Path(tempfile.mkdtemp(prefix="datalab-secrets-"))
    folder.chmod(0o700)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def volume_exists(context: Context) -> bool:
    return run(["docker", "volume", "inspect", context.secrets_volume]).returncode == 0


def secrets_complete(context: Context) -> bool:
    """True when a previous installation finished writing the secrets volume, False when there
    is no volume. Anything else, an incomplete volume or a check that could not run, stops the
    installation: secrets are never deleted or replaced by the tool."""
    if not volume_exists(context):
        return False
    found = run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "test",
            "-v",
            f"{context.secrets_volume}:/run/secrets/datalab:ro",
            "datalab/api:dev",
            "-f",
            f"/run/secrets/datalab/{INSTALLED_MARKER}",
        ]
    )
    if found.returncode == 0:
        return True
    if found.returncode == 1:
        raise OperatorError(
            f"the secrets volume {context.secrets_volume} is incomplete (an earlier install was "
            "interrupted). If no installation uses it, remove it with "
            f"`docker volume rm {context.secrets_volume}` and run install again"
        )
    raise OperatorError(
        f"cannot read the secrets volume {context.secrets_volume}; nothing was changed"
    )


LAUNCHER_PRESENT: Final = (
    "cd /run/secrets/datalab && test -f launcher/tls/cert.pem && test -f launcher/tls/callers.pem"
    " && test -f launcher/tls/probe/cert.pem && test -f api/launcher-client/cert.pem"
)


def ensure_launcher_secrets(context: Context) -> bool:
    """Issue the launcher's certificates to an installation made before the launcher, from the
    installation's authority kept in its volume; nothing existing is replaced. True if issued."""
    volume = f"{context.secrets_volume}:/run/secrets/datalab"
    shell = ["docker", "run", "--rm", "--network", "none", "--read-only"]
    if (
        run(
            [
                *shell,
                "--entrypoint",
                "sh",
                "-v",
                volume + ":ro",
                "datalab/api:dev",
                "-c",
                LAUNCHER_PRESENT,
            ]
        ).returncode
        == 0
    ):
        return False
    with private_folder() as folder:
        kept = checked(
            [
                *shell,
                "--entrypoint",
                "tar",
                "-v",
                volume + ":ro",
                "datalab/api:dev",
                "-c",
                "-C",
                "/run/secrets/datalab",
                "authority",
            ]
        )
        with tarfile.open(fileobj=io.BytesIO(kept)) as stream:
            stream.extractall(folder, filter="data")
        keep = folder / "authority"
        issued = folder / "issued"
        issued.mkdir()
        launcher_secrets(issued, keep, keep / "ca.pem", keep / "ca.key")
        # The new authority of the launcher's callers is kept with the others.
        (issued / "authority").mkdir()
        for name in ("launcher-callers.pem", "launcher-callers.key"):
            shutil.copy(keep / name, issued / "authority" / name)
        checked(
            [
                *shell,
                "-i",
                "--entrypoint",
                "tar",
                "-v",
                volume,
                "datalab/api:dev",
                "-x",
                "-C",
                "/run/secrets/datalab",
            ],
            stdin=archive(issued, marker=False),
        )
    return True


def store_secrets(
    context: Context,
    values: dict[str, str],
    certificate_files: tuple[Path, Path] | None,
    acme_root: Path | None = None,
    smtp_password: str | None = None,
) -> str | None:
    """Generate the secrets into the secrets volume, unless an installation already did; return
    the setup code of a new installation."""
    if secrets_complete(context):
        print("Secrets: kept from the existing installation.")
        if ensure_launcher_secrets(context):
            print("Secrets: the launcher's certificates were issued (an upgrade).")
        return None
    checked(
        [
            "docker",
            "volume",
            "create",
            "--label",
            f"com.docker.compose.project={context.project}",
            "--label",
            "com.docker.compose.volume=secrets",
            context.secrets_volume,
        ]
    )
    with private_folder() as folder:
        code = generate(
            folder,
            values["DL_HOSTNAME"],
            values.get("DL_TLS_MODE", "self-signed"),
            certificate_files,
            acme_root,
            smtp_password,
        )
        root = (folder / "authority.pem").read_bytes()
        # The volume takes the ownership of the image's folder, the DataLab user's.
        checked(
            [
                "docker",
                "run",
                "--rm",
                "-i",
                "--network",
                "none",
                "--read-only",
                "--entrypoint",
                "tar",
                "-v",
                f"{context.secrets_volume}:/run/secrets/datalab",
                "datalab/api:dev",
                "-x",
                "-C",
                "/run/secrets/datalab",
            ],
            stdin=archive(folder),
        )
    authority_copy = context.env_file.parent / "datalab-authority.pem"
    authority_copy.write_bytes(root)
    print(
        f"Secrets: generated. The installation's authority, to distribute to clients in "
        f"self-signed mode: {authority_copy}"
    )
    return code


# --- Prerequisites -----------------------------------------------------------------------


def version(text: str) -> tuple[int, ...]:
    found = re.search(r"(\d+)\.(\d+)", text)
    return (int(found.group(1)), int(found.group(2))) if found else (0, 0)


def prerequisites() -> list[str]:
    """Problems that prevent an installation (an empty list when there is none)."""
    problems = []
    if shutil.which("docker") is None:
        return ["Docker Engine is not installed"]
    engine = run(["docker", "version", "--format", "{{.Server.Version}}"])
    if engine.returncode != 0:
        problems.append("the Docker daemon cannot be reached (is this user in the docker group?)")
    elif version(engine.stdout.decode()) < MINIMUM_ENGINE:
        problems.append("Docker Engine 26 or later is required")
    compose = run(["docker", "compose", "version", "--short"])
    if compose.returncode != 0 or version(compose.stdout.decode()) < MINIMUM_COMPOSE:
        problems.append("the Docker Compose plugin 2.27 or later is required")
    if shutil.which("openssl") is None:
        problems.append("the openssl command is required")
    return problems


def sandbox_runtime() -> bool:
    result = run(["docker", "info", "--format", "{{json .Runtimes}}"])
    return result.returncode == 0 and "runsc" in result.stdout.decode()


# --- Commands ----------------------------------------------------------------------------


def wait_until_healthy(context: Context, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while True:
        states = service_states(context)
        failed = [
            name
            for name in ONE_SHOT
            if states.get(name, ("", ""))[0] == "exited" and states[name][1] != "0"
        ]
        if failed:
            raise OperatorError(f"{', '.join(failed)} failed; see `datalab logs {failed[0]}`")
        expected = context.long_running()
        healthy = all(states.get(name, ("", ""))[1] == "healthy" for name in expected)
        if healthy:
            return
        if time.monotonic() > deadline:
            waiting = [name for name in expected if states.get(name, ("", ""))[1] != "healthy"]
            raise OperatorError(f"not healthy after {timeout:.0f} s: {', '.join(waiting)}")
        time.sleep(2)


REALM_CHECK: Final = (
    "import httpx, ssl, sys\n"
    "trust = ssl.create_default_context(cafile='/run/secrets/datalab/tls/ca.pem')\n"
    "answer = httpx.get('https://keycloak:8443/auth/realms/datalab/.well-known/openid-configuration',"
    " verify=trust, timeout=10)\n"
    "sys.exit(0 if answer.status_code == 200 else 1)\n"
)


def wait_for_realm(context: Context, timeout: float) -> None:
    """The identity server reports healthy before its first start has imported the realm: wait
    until the realm answers, from the API's container, as the API will reach it."""
    deadline = time.monotonic() + timeout
    command = context.compose("exec", "-T", "api", "python", "-c", REALM_CHECK)
    while run(command, context=context).returncode != 0:
        if time.monotonic() > deadline:
            raise OperatorError(
                f"the identity server's realm does not answer after {timeout:.0f} s"
            )
        time.sleep(2)


def service_states(context: Context) -> dict[str, tuple[str, str]]:
    """Each service's state and health (or exit code for a service that ended)."""
    output = checked(context.compose("ps", "--all", "--format", "json"), context=context)
    states = {}
    for line in output.decode().splitlines():
        if line.strip():
            entry = json.loads(line)
            detail = entry.get("Health") or str(entry.get("ExitCode", ""))
            states[entry["Service"]] = (entry.get("State", ""), detail)
    return states


def install(arguments: argparse.Namespace, context: Context) -> int:
    problems = prerequisites()
    if problems:
        raise OperatorError("cannot install: " + "; ".join(problems))
    if not sandbox_runtime():
        print(
            "Warning: the gVisor runtime (runsc) is not installed. It is required from the "
            "sandbox work package on; see https://gvisor.dev/docs/user_guide/install/"
        )
    if not context.env_file.exists():
        hostname = arguments.hostname or input("Public host name of this server: ").strip()
        write_env(context.env_file, hostname, arguments.tls_mode, arguments.acme_ca)
        print(f"Configuration: written to {context.env_file}")
    else:
        print(f"Configuration: kept {context.env_file}")
    values = read_env(context.env_file)
    report_ranges(values)
    check_configuration(values)
    provided = None
    if values.get("DL_TLS_MODE") == "provided" and not secrets_complete(context):
        if not (arguments.certificate and arguments.key):
            raise OperatorError("--certificate and --key are required with --tls-mode provided")
        provided = (Path(arguments.certificate), Path(arguments.key))
        check_provided(*provided, values["DL_HOSTNAME"])
    if not bundled_identity(values):
        check_issuer(values)
    acme_root = Path(arguments.acme_root) if arguments.acme_root else None
    if acme_root is not None and not acme_root.is_file():
        raise OperatorError(f"{acme_root} does not exist")
    print("Images: building (the first time takes a few minutes)…")
    checked(context.compose("build", "--quiet"), context=context)
    record_images(context)
    smtp_password = None
    if arguments.smtp_password_file:
        smtp_password = Path(arguments.smtp_password_file).read_text(encoding="utf-8").strip()
    code = store_secrets(context, values, provided, acme_root, smtp_password)
    # Printed now, before anything can fail: a later run keeps the secrets and cannot show it.
    print_setup_code(code, values)
    print("Services: starting…")
    checked(context.compose("up", "--detach", "--remove-orphans"), context=context)
    wait_until_healthy(context, arguments.timeout)
    if bundled_identity(values):
        wait_for_realm(context, arguments.timeout)
    print(f"DataLab is running: https://{values['DL_HOSTNAME']}/")
    return 0


def print_setup_code(code: str | None, values: dict[str, str]) -> None:
    """Printed once, by the install that generated it: only its digest is kept
    (authentication.md, "First administrator")."""
    if code is not None and bundled_identity(values):
        print(
            f"First administrator: once DataLab is running, open https://{values['DL_HOSTNAME']}/"
            f" and enter the setup code {code}"
        )
        print("It works once, within 24 hours. Keep it until then: it is not shown again.")


def report_ranges(values: dict[str, str]) -> bool:
    """Print the allowed client ranges; warn about public ones. True when there is a warning."""
    listed = ranges(values)
    public, invalid = public_ranges(listed)
    print(f"Allowed client ranges: {' '.join(listed)}")
    for item in invalid:
        print(f"Error: {item} is not an address range")
    if public:
        print(
            f"Warning: these allowed ranges include public addresses: {' '.join(public)}. "
            "DataLab is meant for an internal network (NFR-SEC-036)."
        )
    return bool(public or invalid)


def audit_command(context: Context, action: str) -> tuple[int, str]:
    """Run an audit command in the API image; its exit code and the last line it printed."""
    result = run(
        context.compose(
            "run", "--rm", "--no-deps", "-T", "api", "python", "-m", "datalab_api.audit", action
        ),
        context=context,
    )
    output = (result.stdout or b"").decode().strip().splitlines()
    return result.returncode, output[-1] if output else f"Audit log: the {action} could not run"


def doctor(arguments: argparse.Namespace, context: Context) -> int:
    if not context.env_file.exists():
        raise OperatorError(f"no configuration at {context.env_file}; run `datalab install` first")
    values = read_env(context.env_file)
    problems = prerequisites()
    for problem in problems:
        print(f"Error: {problem}")
    print(f"TLS mode: {values.get('DL_TLS_MODE', 'self-signed')}")
    print(f"Host name: {values.get('DL_HOSTNAME', '(not set)')}")
    warned = report_ranges(values)
    if not problems and not sandbox_runtime():
        print("Warning: the gVisor runtime (runsc) is not installed")
    audit_broken = False
    if arguments.re_anchor:
        # After an investigation: records audit.reanchored and re-anchors at the last entry.
        print(audit_command(context, "reanchor")[1])
    if arguments.verify_audit:
        # Recomputes the chain, checks the checkpoints, and records audit.verified.
        code, line = audit_command(context, "verify")
        print(line)
        audit_broken = code != 0
    return 1 if problems or warned or audit_broken else 0


def status(arguments: argparse.Namespace, context: Context) -> int:
    states = service_states(context)
    for name in (*context.long_running(), *ONE_SHOT):
        state, detail = states.get(name, ("absent", ""))
        print(f"{name:10} {state:10} {detail}")
    healthy = all(states.get(name, ("", ""))[1] == "healthy" for name in context.long_running())
    return 0 if healthy else 1


# --- Key rotation ------------------------------------------------------------------------

MASTER_FOLDER: Final = "/run/secrets/datalab/api/keys/master"
ROTATION_STATE: Final = f"{MASTER_FOLDER}/rotation"
ROTATION_STEPS: Final = ("planned", "key-written", "switched", "rewrapped")
KEY_ID = re.compile(r"[0-9a-f]{32}")


def in_volume(context: Context, script: str, stdin: bytes | None = None) -> bytes:
    """Run a fixed shell script in a container holding the secrets volume, as the DataLab user."""
    return checked(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--read-only",
            "--entrypoint",
            "sh",
            "-v",
            f"{context.secrets_volume}:/run/secrets/datalab",
            "datalab/api:dev",
            "-c",
            script,
        ],
        stdin=stdin,
    )


def write_in_volume(context: Context, folder: str, name: str, content: bytes) -> None:
    """Replace `folder/name` with `content`, readable only by its owner. The content goes to a
    hidden temporary name first and is renamed into place, so an interrupted write never leaves
    a partial file under the real name."""
    temporary = f"{folder}/.{name}.tmp"
    in_volume(
        context,
        f'rm -f "{temporary}" && umask 0377 && cat > "{temporary}" '
        f'&& mv -f "{temporary}" "{folder}/{name}"',
        stdin=content,
    )


def rotation_state(context: Context) -> dict[str, str] | None:
    text = in_volume(context, f'cat "{ROTATION_STATE}" 2>/dev/null || true').decode()
    if not text.strip():
        return None
    try:
        state = json.loads(text)
    except json.JSONDecodeError:
        raise OperatorError(f"the rotation state in {ROTATION_STATE} cannot be read") from None
    if not (
        isinstance(state, dict)
        and KEY_ID.fullmatch(str(state.get("from", "")))
        and KEY_ID.fullmatch(str(state.get("to", "")))
        and state["from"] != state["to"]
        and state.get("step") in ROTATION_STEPS
    ):
        raise OperatorError(f"the rotation state in {ROTATION_STATE} is not valid")
    return {"from": state["from"], "to": state["to"], "step": state["step"]}


def save_state(context: Context, state: dict[str, str]) -> None:
    write_in_volume(context, MASTER_FOLDER, "rotation", json.dumps(state).encode())


def current_master(context: Context) -> str:
    current = in_volume(context, f'cat "{MASTER_FOLDER}/current"').decode().strip()
    if not KEY_ID.fullmatch(current):
        raise OperatorError("the current master key cannot be identified")
    return current


def run_in_api(context: Context, *command: str) -> None:
    checked(context.compose("run", "--rm", "--no-deps", "-T", "api", *command), context=context)


def _write_key(context: Context, state: dict[str, str]) -> str:
    # Written again if an earlier run was interrupted before recording it: it is not used yet.
    write_in_volume(context, MASTER_FOLDER, f"{state['to']}.key", secrets.token_bytes(32))
    return f"new key {state['to']} written."


def _switch(context: Context, state: dict[str, str]) -> str:
    # Services read the master keys each time they use them: from here on, new data keys are
    # wrapped by the new key, with no restart.
    write_in_volume(context, MASTER_FOLDER, "current", (state["to"] + "\n").encode())
    return "the new key is now the current one."


def _rewrap(context: Context, state: dict[str, str]) -> str:
    rewrap_under(context, state["to"])
    record_rotation(context, state["to"], "rewrapped")
    return f"every data key is wrapped by {state['to']}."


def record_rotation(context: Context, key_id: str, step: str) -> None:
    """Every rotation is audited, with a checkpoint (secrets-and-crypto.md, "Rotation")."""
    run_in_api(context, "python", "-m", "datalab_api.audit", "rotated", "master", key_id, step)


def rewrap_under(context: Context, expected: str) -> None:
    """Re-wrap every data key under `expected`, which must be the current key; the command fails
    if `current` names another key or if any data key remains under another master key."""
    if current_master(context) != expected:
        raise OperatorError(
            f"the current master key is not {expected}: the rotation cannot continue safely. "
            f"Set keys/master/current back to {expected}, or ask for help before going on"
        )
    run_in_api(context, "python", "-m", "datalab_api.db", "rewrap", "--expect", expected)


# Each step, after the one recorded: what it does, and the step it records when done.
NEXT_STEPS: Final = {
    "planned": (_write_key, "key-written"),
    "key-written": (_switch, "switched"),
    "switched": (_rewrap, "rewrapped"),
}


def rotate_master(arguments: argparse.Namespace, context: Context) -> int:
    """`datalab rotate-key master` (secrets-and-crypto.md, "Rotation"). The plan is recorded on
    the secrets volume before anything changes, then each step after it is done; repeating a
    step changes nothing, so running the command again after an interruption resumes it. The
    earlier key is kept until `--confirm`, to be run after a backup."""
    if not secrets_complete(context):
        raise OperatorError("no installation to rotate the key of; run `datalab install`")
    state = rotation_state(context)
    if arguments.confirm:
        return confirm_master(context, state)
    if state is None:
        state = {"from": current_master(context), "to": secrets.token_hex(16), "step": "planned"}
        save_state(context, state)
        if arguments.stop_after == "planned":
            return 0
    while state["step"] in NEXT_STEPS:
        action, done = NEXT_STEPS[state["step"]]
        print(f"Master key: {action(context, state)}")
        state = {**state, "step": done}
        save_state(context, state)
        if arguments.stop_after == done:
            return 0
    print(
        f"Master key: rotated to {state['to']}. The earlier key {state['from']} is kept: after "
        "a backup, run `datalab rotate-key master --confirm` to remove it."
    )
    return 0


def confirm_master(context: Context, state: dict[str, str] | None) -> int:
    if state is None or state["step"] != "rewrapped":
        raise OperatorError("no finished rotation to confirm; run `datalab rotate-key master`")
    # Once more, and checked: the earlier key is deleted only when it wraps nothing.
    rewrap_under(context, state["to"])
    in_volume(context, f'rm -f "{MASTER_FOLDER}/{state["from"]}.key" "{ROTATION_STATE}"')
    record_rotation(context, state["to"], "confirmed")
    print(f"Master key: the earlier key {state['from']} is removed.")
    return 0


def rotate_key(arguments: argparse.Namespace, context: Context) -> int:
    return rotate_master(arguments, context)


def logs(arguments: argparse.Namespace, context: Context) -> int:
    command = context.compose(
        "logs", "--no-color", "--tail", str(arguments.tail), *arguments.services
    )
    return run(command, context=context, capture=False).returncode


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="datalab", description="Operate a DataLab installation.")
    main.add_argument(
        "--env-file",
        default=str(COMPOSE_DIR / "datalab.env"),
        help="the configuration file (default: datalab.env beside compose.yaml)",
    )
    main.add_argument("--project", default=DEFAULT_PROJECT, help=argparse.SUPPRESS)
    commands = main.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("install", help="install, or bring the installation up to date")
    setup.add_argument("--hostname", help="public host name (asked when not given)")
    setup.add_argument("--tls-mode", choices=TLS_MODES, default="self-signed")
    setup.add_argument("--acme-ca", help="ACME directory address, for --tls-mode auto")
    setup.add_argument("--acme-root", help="the ACME server's authority, for --tls-mode auto")
    setup.add_argument("--certificate", help="certificate file, for --tls-mode provided")
    setup.add_argument("--key", help="private key file, for --tls-mode provided")
    setup.add_argument(
        "--smtp-password-file", help="file holding the password of DL_SMTP_URL's mail account"
    )
    setup.add_argument("--timeout", type=float, default=600.0, help=argparse.SUPPRESS)
    setup.set_defaults(handler=install)
    commands.add_parser("status", help="state and health of each service").set_defaults(
        handler=status
    )
    reading = commands.add_parser("logs", help="logs of the services")
    reading.add_argument("services", nargs="*")
    reading.add_argument("--tail", type=int, default=200)
    reading.set_defaults(handler=logs)
    rotation = commands.add_parser("rotate-key", help="rotate a key of the installation")
    rotation.add_argument("key", choices=["master"])
    rotation.add_argument(
        "--confirm", action="store_true", help="remove the earlier key, after a backup"
    )
    rotation.add_argument("--stop-after", choices=ROTATION_STEPS, help=argparse.SUPPRESS)
    rotation.set_defaults(handler=rotate_key)
    checking = commands.add_parser("doctor", help="check the configuration and the host")
    checking.add_argument(
        "--verify-audit",
        action="store_true",
        help="also verify the audit log's chain and checkpoints",
    )
    checking.add_argument(
        "--re-anchor",
        action="store_true",
        help="after investigating a refused audit checkpoint: record it and re-anchor the log",
    )
    checking.set_defaults(handler=doctor)
    return main


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    context = Context(env_file=Path(arguments.env_file).resolve(), project=arguments.project)
    try:
        code: int = arguments.handler(arguments, context)
    except OperatorError as failure:
        print(f"datalab: {failure}", file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
