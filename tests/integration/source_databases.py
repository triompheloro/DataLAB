# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real source databases in containers, with TLS from a private authority (WP-M2-04).

PostgreSQL, MariaDB (the open-source MySQL family) and SQL Server each start in a container of the
local Docker engine, reachable on the bridge network by the container's address, with a server
certificate for the name `SERVER_NAME` signed by an authority made for the run. The same two tables
are seeded in each. A container is removed at the end of the session. Without Docker, or when an
image cannot be pulled, the tests that ask for a database fail: they are not skipped.
"""

import datetime
import ipaddress
import json
import secrets
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

SERVER_NAME: Final = "db.source.test"
# The user and the password of every container; the password is made for the run, in no file.
USER: Final = "datalab_reader"
DATABASE: Final = "crm"
IMAGES: Final = {
    "postgres": "postgres:17-alpine",
    "mysql": "mariadb:11",
    "sqlserver": "mcr.microsoft.com/mssql/server:2022-latest",
}
PORTS: Final = {"postgres": 5432, "mysql": 3306, "sqlserver": 1433}
READY_SECONDS: Final = 180
MSSQL_CONF: Final = (
    "[network]\ntlscert = /certs/server.crt\ntlskey = /certs/server.key\n"
    "tlsprotocols = 1.2\nforceencryption = 1\n"
)


@dataclass(frozen=True)
class Authority:
    ca_pem: str
    folder: Path


@dataclass(frozen=True)
class Source:
    kind: str
    address: str
    port: int
    database: str
    user: str
    password: str
    server_name: str
    ca_pem: str
    container: str


def _write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.write_bytes(data)
    path.chmod(mode)


def make_authority(folder: Path) -> Authority:
    """A private authority and a server certificate for SERVER_NAME, in `folder`."""
    # The servers run as their own users and read the mounted folder.
    folder.chmod(0o755)
    now = datetime.datetime.now(datetime.UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DataLab test authority")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SERVER_NAME)]))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(SERVER_NAME)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    _write(folder / "ca.pem", ca.public_bytes(pem))
    _write(folder / "server.crt", server.public_bytes(pem))
    _write(
        folder / "server.key",
        key.private_bytes(
            pem, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
        ),
    )
    return Authority((folder / "ca.pem").read_text(encoding="ascii"), folder)


def other_authority_pem(folder: Path) -> str:
    """The certificate of an authority that signed nothing here: what a wrong choice looks like."""
    return make_authority(folder).ca_pem


def docker(
    *arguments: str, check: bool = True, timeout: int = 600, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - docker with fixed arguments
        ["docker", *arguments],  # noqa: S607 - the docker command found on PATH
        capture_output=True,
        text=True,
        check=check,
        timeout=timeout,
        input=stdin,
    )


def _address(container: str) -> str:
    found = docker(
        "inspect", "--format", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", container
    ).stdout.strip()
    ipaddress.ip_address(found)
    return found


def _wait(container: str, probe: list[str]) -> None:
    deadline = time.monotonic() + READY_SECONDS
    while time.monotonic() < deadline:
        if docker("exec", container, *probe, check=False).returncode == 0:
            return
        time.sleep(2)
    logs = docker("logs", "--tail", "30", container, check=False)
    pytest.fail(f"{container} did not become ready:\n{logs.stdout}\n{logs.stderr}")


SEED: Final = {
    "postgres": (
        "CREATE ROLE {user} LOGIN PASSWORD '{password}';"
        "CREATE SCHEMA sales;"
        "CREATE TABLE sales.orders (id integer PRIMARY KEY, customer text NOT NULL, "
        "amount numeric(12,2) NOT NULL, placed date, note text);"
        "INSERT INTO sales.orders VALUES (1, 'Acme', 1250.10, '2024-01-03', NULL),"
        "(2, 'Globex', 310.50, '2024-01-04', 'rush'),(3, 'Initech', 0.07, '2024-02-01', NULL);"
        "CREATE VIEW sales.large_orders AS SELECT id, amount FROM sales.orders WHERE amount > 1000;"
        "GRANT USAGE ON SCHEMA sales TO {user};"
        "GRANT SELECT ON ALL TABLES IN SCHEMA sales TO {user};"
    ),
    "mysql": (
        "CREATE USER '{user}'@'%' IDENTIFIED BY '{password}';"
        "CREATE TABLE crm.orders (id integer PRIMARY KEY, customer varchar(100) NOT NULL, "
        "amount decimal(12,2) NOT NULL, placed date, note varchar(100));"
        "INSERT INTO crm.orders VALUES (1, 'Acme', 1250.10, '2024-01-03', NULL),"
        "(2, 'Globex', 310.50, '2024-01-04', 'rush'),(3, 'Initech', 0.07, '2024-02-01', NULL);"
        "CREATE VIEW crm.large_orders AS SELECT id, amount FROM crm.orders WHERE amount > 1000;"
        "GRANT SELECT ON crm.* TO '{user}'@'%';"
    ),
    "sqlserver": (
        "CREATE DATABASE crm;\nGO\nUSE crm;\nGO\n"
        "CREATE SCHEMA sales;\nGO\n"
        "CREATE TABLE sales.orders (id int PRIMARY KEY, customer nvarchar(100) NOT NULL, "
        "amount decimal(12,2) NOT NULL, placed date, note nvarchar(100));\nGO\n"
        "INSERT INTO sales.orders VALUES (1, N'Acme', 1250.10, '2024-01-03', NULL),"
        "(2, N'Globex', 310.50, '2024-01-04', N'rush'),"
        "(3, N'Initech', 0.07, '2024-02-01', NULL);\nGO\n"
        "CREATE VIEW sales.large_orders AS SELECT id, amount FROM sales.orders "
        "WHERE amount > 1000;\nGO\n"
        "CREATE LOGIN {user} WITH PASSWORD = '{password}', CHECK_POLICY = OFF;\nGO\n"
        "USE crm;\nGO\nCREATE USER {user} FOR LOGIN {user};\nGO\n"
        "ALTER ROLE db_datareader ADD MEMBER {user};\nGO\n"
    ),
}


def start(kind: str, authority: Authority) -> Iterator[Source]:
    """Start the container of `kind` and yield its Source; remove it afterwards."""
    password = secrets.token_urlsafe(18)
    name = f"datalab-source-{kind}-{secrets.token_hex(3)}"
    certs = f"{authority.folder}:/certs:ro"
    (authority.folder / "mssql.conf").write_text(MSSQL_CONF, encoding="ascii")
    (authority.folder / "mssql.conf").chmod(0o666)
    base = ["run", "--detach", "--name", name, "--volume", certs]
    if kind == "postgres":
        command = [
            *base,
            "--env", f"POSTGRES_PASSWORD={password}",
            "--env", f"POSTGRES_DB={DATABASE}",
            IMAGES[kind],
            "sh", "-c",
            "cp /certs/server.crt /certs/server.key /var/lib/postgresql/ && "
            "chown postgres /var/lib/postgresql/server.* && "
            "chmod 600 /var/lib/postgresql/server.key && "
            "exec docker-entrypoint.sh postgres -c ssl=on "
            "-c ssl_cert_file=/var/lib/postgresql/server.crt "
            "-c ssl_key_file=/var/lib/postgresql/server.key",
        ]  # fmt: skip
    elif kind == "mysql":
        command = [
            *base,
            "--env", f"MARIADB_ROOT_PASSWORD={password}",
            "--env", f"MARIADB_DATABASE={DATABASE}",
            IMAGES[kind],
            "--ssl-ca=/certs/ca.pem", "--ssl-cert=/certs/server.crt", "--ssl-key=/certs/server.key",
        ]  # fmt: skip
    else:
        command = [
            *base,
            "--env", "ACCEPT_EULA=Y",
            "--env", f"MSSQL_SA_PASSWORD={password}A1!",
            "--env", "MSSQL_MEMORY_LIMIT_MB=1500",
            "--volume", f"{authority.folder / 'mssql.conf'}:/var/opt/mssql/mssql.conf",
            IMAGES[kind],
        ]  # fmt: skip
    docker(*command)
    try:
        yield _ready(kind, name, password, authority)
    finally:
        docker("rm", "--force", "--volumes", name, check=False)


def _ready(kind: str, name: str, password: str, authority: Authority) -> Source:
    if kind == "postgres":
        _wait(name, ["pg_isready", "-h", "127.0.0.1", "-U", "postgres"])
        sql = SEED[kind].replace("{user}", USER).replace("{password}", password)
        docker("exec", name, "psql", "-U", "postgres", "-d", DATABASE,
               "-v", "ON_ERROR_STOP=1", "-c", sql)  # fmt: skip
    elif kind == "mysql":
        root = ["mariadb", "-h127.0.0.1", "-uroot", f"-p{password}"]
        _wait(name, [*root, "-e", "SELECT 1"])
        sql = SEED[kind].replace("{user}", USER).replace("{password}", password)
        docker("exec", name, *root, "-e", sql)
    else:
        sqlcmd = [
            "/opt/mssql-tools18/bin/sqlcmd",
            "-C",
            "-S",
            "127.0.0.1",
            "-U",
            "sa",
            "-P",
            f"{password}A1!",
        ]
        _wait(name, [*sqlcmd, "-Q", "SELECT 1"])
        # `GO` is the tool's batch separator: the script goes through its standard input.
        script = SEED[kind].replace("{password}", password).replace("{user}", USER)
        docker("exec", "--interactive", name, *sqlcmd, "-b", stdin=script)
    return Source(
        kind=kind,
        address=_address(name),
        port=PORTS[kind],
        database=DATABASE,
        user=USER,
        password=password,
        server_name=SERVER_NAME,
        ca_pem=authority.ca_pem,
        container=name,
    )


def log_of(container: str) -> str:
    done = docker("logs", container, check=False)
    return done.stdout + done.stderr


def describe(source: Source) -> str:
    return json.dumps({"kind": source.kind, "port": source.port})


Factory = Callable[[str], Source]
