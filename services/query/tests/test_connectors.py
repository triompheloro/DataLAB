# SPDX-License-Identifier: AGPL-3.0-or-later
"""The connector interface, its registry and what the connectors share (WP-M2-04; FR-PREP-008,
-011; NFR-MNT-007, NFR-SEC-008). The drivers' behaviour against real databases is tested in
tests/integration/test_connection_databases.py."""

import decimal
import ipaddress
import ssl
import sys
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pg8000.dbapi  # type: ignore[import-untyped]  # the driver ships no types
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from datalab_common.config import SecretValue
from datalab_common.egress import Checked
from datalab_query.connectors import (
    Capabilities,
    ConnectorError,
    Credentials,
    Settings,
    Target,
    Tls,
    discover,
    mysql,
    postgres,
    sqlserver,
    tls,
)
from datalab_query.connectors.protocol import TableRef, scrub
from datalab_query.connectors.registry import DuplicateConnectorError, Registry
from datalab_query.connectors.sqlbase import to_arrow

FAKE = """# SPDX-License-Identifier: AGPL-3.0-or-later
from datalab_query.connectors import Capabilities, Description, TestResult


class Fake:
    type_id = "fake_{name}"
    display_name = "Fake {name}"

    def config_schema(self):
        return {{"type": "object"}}

    def capabilities(self):
        return Capabilities("duckdb", frozenset())

    def test(self, target):
        return TestResult(1, 0)

    def describe(self, target, *, schema=None, table=None):
        return Description(schemas=())

    def read(self, target, table, columns, limit):
        return iter(())


CONNECTOR = Fake()
"""


def make_package(root: Path, *names: str, bare: tuple[str, ...] = ()) -> str:
    """A package `fakeconnectors` with one directory per connector name, and `bare` directories
    that define no `CONNECTOR`."""
    package = root / "fakeconnectors"
    package.mkdir()
    (package / "__init__.py").write_text("")
    for name in names:
        (package / name).mkdir()
        (package / name / "__init__.py").write_text(FAKE.format(name=name))
    for name in bare:
        (package / name).mkdir()
        (package / name / "__init__.py").write_text("")
    return "fakeconnectors"


@pytest.fixture
def importable(tmp_path: Path) -> Iterator[Path]:
    sys.path.insert(0, str(tmp_path))
    try:
        yield tmp_path
    finally:
        sys.path.remove(str(tmp_path))
        for name in [n for n in sys.modules if n.split(".")[0] == "fakeconnectors"]:
            del sys.modules[name]


@pytest.mark.req("NFR-MNT-007")
@pytest.mark.req("FR-PREP-011")
def test_a_connector_in_its_directory_is_discovered_without_changing_the_core(
    importable: Path,
) -> None:
    package = make_package(importable, "alpha", "beta")
    found = discover(package)
    assert [c.type_id for c in found.listed()] == ["fake_alpha", "fake_beta"]
    assert found.get("fake_alpha") is not None
    assert found.get("fake_gamma") is None


@pytest.mark.req("FR-PREP-011")
def test_a_directory_without_a_connector_is_passed_over(importable: Path) -> None:
    package = make_package(importable, "alpha", bare=("files",))
    assert [c.type_id for c in discover(package).listed()] == ["fake_alpha"]


@pytest.mark.req("FR-PREP-011")
def test_two_connectors_with_one_identifier_are_refused(importable: Path) -> None:
    package = make_package(importable, "alpha")
    first = discover(package).get("fake_alpha")
    assert first is not None
    registry = Registry()
    registry.add(first)
    with pytest.raises(DuplicateConnectorError):
        registry.add(first)


@pytest.mark.req("FR-PREP-004")
@pytest.mark.req("FR-PREP-011")
def test_the_three_databases_are_connectors_found_in_their_directories() -> None:
    found = discover()
    assert [c.type_id for c in found.listed()] == ["mysql", "postgres", "sqlserver"]
    for connector in found.listed():
        assert connector.config_schema()["required"] == ["host", "port", "database"]
        capabilities = connector.capabilities()
        assert isinstance(capabilities, Capabilities)
        assert capabilities.dialect in {"mysql", "postgres", "tsql"}
    # The file connectors read Parquet, not a source: not a connector of this registry.
    assert found.get("files") is None


def target(user: str = "reader", phrase: str = "placeholder-pw") -> Target:
    return Target(
        Settings("db.example", 5432, "crm"),
        Credentials(SecretValue(user), SecretValue(phrase)),
        Checked("db.example", ipaddress.ip_address("192.0.2.9"), 5432),
    )


@pytest.mark.req("FR-PREP-006")
def test_credentials_print_as_a_marker() -> None:
    shown = repr(target()) + str(target()) + repr(target().credentials)
    assert "placeholder-pw" not in shown
    assert "reader" not in shown


@pytest.mark.req("FR-PREP-006")
def test_a_driver_message_loses_the_user_and_the_password_it_repeats() -> None:
    credentials = target(user="svc_reader", phrase="placeholder-pw").credentials
    message = scrub('login failed for "svc_reader" with placeholder-pw', credentials)
    assert "svc_reader" not in message
    assert "placeholder-pw" not in message
    assert "login failed" in message
    assert len(scrub("x" * 5000, credentials)) <= 500


@pytest.mark.req("NFR-MNT-007")
def test_the_arrow_batch_keeps_each_value_exactly() -> None:
    batch = to_arrow(
        ["n", "price", "day", "note", "big"],
        [
            [1, decimal.Decimal("1250.10"), date(2024, 1, 3), None, 2**70],
            [2, decimal.Decimal("0.07"), date(2024, 2, 1), "x", 5],
        ],
    )
    rows = batch.to_pylist()
    # A decimal is its own text: the scale the source wrote is kept.
    assert batch.schema.field("price").type == pa.string()
    assert [r["price"] for r in rows] == ["1250.10", "0.07"]
    assert rows[0]["day"] == date(2024, 1, 3)
    # An integer past 64 bits is carried as the text it is, never rounded.
    assert [r["big"] for r in rows] == [str(2**70), "5"]
    assert rows[0]["note"] is None


@pytest.mark.req("NFR-MNT-007")
def test_no_row_gives_a_batch_with_the_columns() -> None:
    batch = to_arrow(["a", "b"], [])
    assert batch.num_rows == 0
    assert batch.schema.names == ["a", "b"]


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.parametrize(
    ("quote", "name", "quoted"),
    [
        (mysql.quote_identifier, "or`der", "`or``der`"),
        (sqlserver.quote_identifier, "or]der", "[or]]der]"),
    ],
)
def test_an_identifier_is_quoted_by_its_dialect(quote: Any, name: str, quoted: str) -> None:
    assert quote(name) == quoted
    for bad in ("", "a\nb", "a\x00b"):
        with pytest.raises(ValueError, match="identifier"):
            quote(bad)


class Recorder:
    """A cursor that records the statements it is given."""

    def __init__(self, rows: Sequence[Any] = ()) -> None:
        self.statements: list[tuple[str, tuple[Any, ...]]] = []
        self.rows = list(rows)

    def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> None:
        self.statements.append((sql, parameters))

    def fetchmany(self, size: int) -> list[Any]:
        return []


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.parametrize(
    ("connector", "table", "quoted"),
    [
        (postgres.CONNECTOR, 'ord"ers', '"sales"."ord""ers"'),
        (mysql.CONNECTOR, "ord`ers", "`sales`.`ord``ers`"),
        (sqlserver.CONNECTOR, "ord]ers", "[sales].[ord]]ers]"),
    ],
)
def test_a_read_binds_the_limit_and_quotes_the_only_identifiers(
    connector: Any, table: str, quoted: str
) -> None:
    cursor = Recorder()
    connector.rows(cursor, TableRef("sales", table), 25)
    sql, parameters = cursor.statements[0]
    assert quoted in sql
    assert parameters == (25,)
    assert "25" not in sql


@pytest.mark.req("NFR-SEC-008")
def test_names_from_the_caller_are_bound_in_the_catalogue_queries() -> None:
    for connector in (postgres.CONNECTOR, mysql.CONNECTOR, sqlserver.CONNECTOR):
        cursor = Recorder()
        hostile = "x'; DROP TABLE t; --"
        connector.tables(cursor, hostile)
        connector.columns(cursor, hostile, hostile)
        for sql, parameters in cursor.statements:
            assert "DROP" not in sql
            assert hostile in parameters


@pytest.mark.req("FR-PREP-008")
def test_tls_verifies_the_server_and_its_name_by_default() -> None:
    context = tls.context(Tls(), "db.example")
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


@pytest.mark.req("FR-PREP-008")
def test_turning_verification_off_is_an_explicit_choice() -> None:
    context = tls.context(Tls(verify=False), "db.example")
    assert context.verify_mode is ssl.CERT_NONE
    assert context.check_hostname is False


def authority_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test authority")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


@pytest.mark.req("FR-PREP-008")
def test_a_custom_authority_replaces_the_system_ones() -> None:
    pem = authority_pem()
    context = tls.context(Tls(ca_certificate=pem), "db.example")
    assert len(context.get_ca_certs()) == 1
    tls.check_certificate(pem)


@pytest.mark.req("FR-PREP-008")
@pytest.mark.parametrize("text", ["", "not a certificate", "-----BEGIN CERTIFICATE-----\nAAAA\n"])
def test_a_text_that_is_not_a_certificate_is_refused(text: str) -> None:
    with pytest.raises(tls.InvalidCertificateError):
        tls.check_certificate(text)
    with pytest.raises(tls.InvalidCertificateError):
        tls.check_certificate("-----BEGIN CERTIFICATE-----\n" + "A" * 70_000)


@pytest.mark.req("NFR-SEC-022")
def test_the_server_is_named_by_its_own_name_whatever_host_the_driver_gives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The driver is given the checked address; TLS must still send and check the server's name."""
    seen: dict[str, Any] = {}

    def wrap(self: ssl.SSLContext, sock: Any, *arguments: Any, **options: Any) -> str:
        seen.update(options)
        return "wrapped"

    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", wrap)
    context = tls.context(Tls(), "db.example")
    assert context.wrap_socket(object(), server_hostname="192.0.2.9") == "wrapped"
    assert seen["server_hostname"] == "db.example"


def leaf(common: str | None, dns: tuple[str, ...], addresses: tuple[str, ...] = ()) -> Any:
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common)] if common else [])
        )
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Issuer")]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
    )
    names: list[x509.GeneralName] = [x509.DNSName(name) for name in dns]
    names += [x509.IPAddress(ipaddress.ip_address(address)) for address in addresses]
    if names:
        builder = builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
    return builder.sign(key, hashes.SHA256())


@pytest.mark.req("FR-PREP-008")
@pytest.mark.parametrize(
    ("certificate", "name", "matches"),
    [
        (leaf(None, ("db.example",)), "db.example", True),
        (leaf(None, ("DB.Example",)), "db.example.", True),
        (leaf(None, ("db.example",)), "other.example", False),
        (leaf("db.example", ("other.example",)), "db.example", False),
        (leaf("db.example", ()), "db.example", True),
        (leaf("db.example", ()), "other.example", False),
        (leaf(None, ("*.example.org",)), "db.example.org", True),
        (leaf(None, ("*.example.org",)), "a.db.example.org", False),
        (leaf(None, ("*.example.org",)), "example.org", False),
        (leaf(None, ("*.example",)), "db.example", False),
        (leaf(None, ("*.com",)), "db.com", False),
        (leaf(None, ("*.",)), "db.", False),
        (leaf(None, ("*.example.org",)), "db.example.org", True),
        (leaf(None, ("db.example",), ("192.0.2.9",)), "192.0.2.9", True),
        (leaf(None, ("db.example",), ("192.0.2.9",)), "192.0.2.10", False),
        (leaf("192.0.2.9", ()), "192.0.2.9", False),
    ],
)
def test_a_certificate_is_valid_for_the_servers_name_by_its_alternative_names(
    certificate: Any, name: str, matches: bool
) -> None:
    from datalab_query.connectors.sqlserver import _tls

    assert _tls.names_match(certificate, name) is matches


@pytest.mark.req("FR-PREP-007")
def test_documents_lists_and_mixed_kinds_are_carried_as_text_never_guessed() -> None:
    batch = to_arrow(
        ["doc", "list", "mixed", "words", "scale", "flags"],
        [
            [
                {"b": [1, decimal.Decimal("2.50")], "a": None},
                [1, 2],
                1,
                "x",
                decimal.Decimal("1.0"),
                True,
            ],
            [None, (3,), 1.5, "y", decimal.Decimal("1.00"), False],
        ],
    )
    rows = batch.to_pylist()
    assert rows[0]["doc"] == '{"a": null, "b": [1, "2.50"]}'
    assert rows[1]["doc"] is None
    assert [r["list"] for r in rows] == ["[1, 2]", "[3]"]
    # 1 and 1.5 are not both turned into doubles.
    assert [r["mixed"] for r in rows] == ["1", "1.5"]
    assert [r["words"] for r in rows] == ["x", "y"]
    assert [r["scale"] for r in rows] == ["1.0", "1.00"]
    assert batch.schema.field("flags").type == pa.bool_()


@pytest.mark.req("NFR-SEC-022")
def test_a_server_that_routes_the_login_elsewhere_is_refused() -> None:
    from datalab_query.connectors.sqlserver import _tls

    class Session:
        def login(self) -> dict[str, object] | None:
            return {"server": "internal.example", "port": 1433}

    refusing = _tls.refusing_routes(Session.login)
    with pytest.raises(ConnectorError) as raised:
        refusing(Session())
    assert raised.value.code == "failed"
    assert "internal.example" not in raised.value.message
    assert _tls.refusing_routes(lambda self: None)(object()) is None


@pytest.mark.req("FR-PREP-006")
def test_a_classifier_that_fails_gives_a_generic_error_with_no_driver_text() -> None:
    class Broken(postgres.PostgresConnector):
        def open(self, target: Target) -> Any:
            raise RuntimeError("secret placeholder-pw")

        def classify(self, error: Exception, target: Target) -> ConnectorError:
            raise ValueError(str(error))

    with pytest.raises(ConnectorError) as raised:
        Broken().test(target())
    assert raised.value.code == "failed"
    assert "placeholder-pw" not in raised.value.message


@pytest.mark.req("FR-PREP-007")
def test_the_postgres_driver_keeps_json_as_the_servers_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapters: dict[int, Any] = {}

    class Connection:
        def register_in_adapter(self, oid: int, adapter: Any) -> None:
            adapters[oid] = adapter

    monkeypatch.setattr(pg8000.dbapi, "connect", lambda **_: Connection())
    postgres.CONNECTOR.open(target())
    assert sorted(adapters) == [114, 199, 3802, 3807]
    # What the server sends is what is kept: no float, no reordering, no integer rounding.
    text = '{"a": 12345678901234567.89, "n": 123456789012345678901234567890}'
    assert all(adapter(text) == text for adapter in adapters.values())
    batch = to_arrow(["j"], [[adapters[3802](text)]])
    assert batch.to_pylist() == [{"j": text}]
