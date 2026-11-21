# SPDX-License-Identifier: AGPL-3.0-or-later
"""The outgoing-connection guard (WP-M1-14 part d, acceptance criterion 5; NFR-SEC-022, T-SRC-02;
application-security.md, "Outgoing connections"; #70, decision 10).

Every case is checked against its control: the same call to an allowed destination goes through,
so a refusal is for the reason under test.
"""

import ipaddress
from collections.abc import Sequence
from pathlib import Path

import httpx
import pytest
from datalab_common import egress

pytestmark = pytest.mark.anyio

ALLOWED = egress.AllowList.of(
    egress.Destination("webhook", "hooks.example.org", frozenset({443})),
    egress.Destination("data_source", "10.20.0.0/16", frozenset({5432})),
    egress.Destination("data_source", "db.example.org", frozenset({5432})),
)
CONTAINER = ipaddress.ip_network("172.18.0.0/16")


class Resolver:
    """A name service whose answers the test sets, counting the questions."""

    def __init__(self, *answers: Sequence[str]) -> None:
        self.answers = [list(answer) for answer in answers]
        self.asked: list[str] = []

    async def __call__(self, name: str, port: int) -> list[egress.Address]:
        self.asked.append(name)
        answer = self.answers[min(len(self.asked), len(self.answers)) - 1]
        return [ipaddress.ip_address(address) for address in answer]


def guard(resolver: Resolver) -> egress.Guard:
    return egress.Guard(ALLOWED, resolver=resolver, container_networks=(CONTAINER,))


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
async def test_an_allowed_destination_is_reached_at_the_address_checked() -> None:
    resolver = Resolver(["10.20.1.5"])
    checked = await guard(resolver).check("data_source", "db.example.org", 5432)
    assert checked == egress.Checked("db.example.org", ipaddress.ip_address("10.20.1.5"), 5432)
    by_range = await guard(Resolver()).check("data_source", "10.20.3.4", 5432)
    assert str(by_range.address) == "10.20.3.4"


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "169.254.169.254",
        "fe80::1",
        "fd00:ec2::254",
        str(ipaddress.IPv4Address(0)),  # unspecified
        "224.0.0.1",
        "255.255.255.255",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "::7f00:1",
        "::ffff:0:7f00:1",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b:1::7f00:1",
        "2002:7f00:1::",
        "2001:0:4136:e378:8000:63bf:3fff:fdd2",
        "172.18.0.4",
    ],
)
async def test_an_internal_address_is_refused_even_when_allowed(address: str) -> None:
    wide = egress.AllowList.of(
        egress.Destination("data_source", "0.0.0.0/0", frozenset({5432})),
        egress.Destination("data_source", "::/0", frozenset({5432})),
    )
    checker = egress.Guard(wide, resolver=Resolver(), container_networks=(CONTAINER,))
    with pytest.raises(egress.RefusedError, match="blocked"):
        await checker.check("data_source", address, 5432)
    # The control: an ordinary address of the same allow-list goes through.
    assert (await checker.check("data_source", "10.1.2.3", 5432)).port == 5432


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
async def test_a_name_resolving_to_an_internal_address_is_refused() -> None:
    with pytest.raises(egress.RefusedError, match="blocked"):
        await guard(Resolver(["169.254.169.254"])).check("data_source", "db.example.org", 5432)
    # One bad address among several is enough.
    with pytest.raises(egress.RefusedError, match="blocked"):
        await guard(Resolver(["10.20.1.5", "127.0.0.1"])).check(
            "data_source", "db.example.org", 5432
        )
    with pytest.raises(egress.RefusedError, match="no address"):
        await guard(Resolver([])).check("data_source", "db.example.org", 5432)


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
@pytest.mark.parametrize(
    ("purpose", "host", "port"),
    [
        ("data_source", "other.example.org", 5432),  # another name
        ("data_source", "db.example.org", 5433),  # another port
        ("webhook", "db.example.org", 5432),  # another purpose
        ("data_source", "10.21.0.1", 5432),  # outside the range
        ("data_source", "DB.example.org.evil.test", 5432),  # a suffix is not the name
    ],
)
async def test_a_destination_not_on_the_allow_list_is_refused(
    purpose: egress.Purpose, host: str, port: int
) -> None:
    # The name answers an address outside every allowed range.
    with pytest.raises(egress.RefusedError, match="not allowed"):
        await guard(Resolver(["198.51.100.9"])).check(purpose, host, port)


@pytest.mark.req("NFR-SEC-022")
async def test_names_are_compared_without_case_or_final_dot() -> None:
    checked = await guard(Resolver(["10.20.1.5"])).check("data_source", "DB.Example.org.", 5432)
    assert checked.host == "db.example.org"


def recording(*answers: httpx.Response) -> tuple[list[httpx.Request], httpx.MockTransport]:
    seen: list[httpx.Request] = []
    replies = list(answers)

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return replies.pop(0)

    return seen, httpx.MockTransport(handle)


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
async def test_an_http_request_goes_to_the_checked_address_with_its_name() -> None:
    seen, inner = recording(httpx.Response(204))
    allowed = egress.AllowList.of(
        egress.Destination("webhook", "hooks.example.org", frozenset({443}))
    )
    checker = egress.Guard(allowed, resolver=Resolver(["203.0.113.7"]), container_networks=())
    async with checker.http_client("webhook", inner=inner) as client:
        answer = await client.post("https://hooks.example.org/in", json={"id": "1"})
    assert answer.status_code == 204
    [sent] = seen
    assert sent.url.host == "203.0.113.7"
    assert sent.headers["host"] == "hooks.example.org"
    assert sent.extensions["sni_hostname"] == "hooks.example.org"


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
async def test_a_second_resolution_that_differs_is_never_made() -> None:
    """Rebinding: the name answers an allowed address first, then an internal one. The name is
    resolved once per connection and the connection goes to the first answer."""
    seen, inner = recording(httpx.Response(204))
    resolver = Resolver(["203.0.113.7"], ["127.0.0.1"])
    allowed = egress.AllowList.of(
        egress.Destination("webhook", "hooks.example.org", frozenset({443}))
    )
    checker = egress.Guard(allowed, resolver=resolver, container_networks=())
    async with checker.http_client("webhook", inner=inner) as client:
        await client.post("https://hooks.example.org/in")
    assert resolver.asked == ["hooks.example.org"]
    assert seen[0].url.host == "203.0.113.7"


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
async def test_a_redirect_to_a_refused_address_is_refused() -> None:
    seen, inner = recording(
        httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"}),
        httpx.Response(200),
    )
    allowed = egress.AllowList.of(
        egress.Destination("package_index", "pypi.example.org", frozenset({443})),
        egress.Destination("package_index", "0.0.0.0/0", frozenset({80})),
    )
    checker = egress.Guard(allowed, resolver=Resolver(["203.0.113.7"]), container_networks=())
    async with checker.http_client("package_index", inner=inner) as client:
        with pytest.raises(egress.RefusedError, match="blocked"):
            await client.get("https://pypi.example.org/simple/")
    assert len(seen) == 1


@pytest.mark.req("NFR-SEC-022")
async def test_a_webhook_never_follows_a_redirect_and_others_follow_checked_hops() -> None:
    hop = httpx.Response(302, headers={"location": "https://hooks.example.org/other"})
    seen, inner = recording(hop, httpx.Response(200))
    allowed = egress.AllowList.of(
        egress.Destination("webhook", "hooks.example.org", frozenset({443})),
        egress.Destination("package_index", "hooks.example.org", frozenset({443})),
    )
    checker = egress.Guard(allowed, resolver=Resolver(["203.0.113.7"]), container_networks=())
    async with checker.http_client("webhook", inner=inner) as client:
        assert (await client.post("https://hooks.example.org/in")).status_code == 302
    seen2, inner2 = recording(
        httpx.Response(302, headers={"location": "https://hooks.example.org/other"}),
        httpx.Response(200),
    )
    async with checker.http_client("package_index", inner=inner2) as client:
        assert (await client.get("https://hooks.example.org/in")).status_code == 200
    assert [request.url.path for request in seen2] == ["/in", "/other"]
    assert len(seen) == 1


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.parametrize(
    ("raw", "count"),
    [
        ("", 0),
        ("data_source=db.example.org:5432", 1),
        ("data_source=db.example.org:5432, mail=smtp.example.org:587", 2),
        ("data_source=10.0.0.0/8:5432,data_source=[fd00::/8]:5432", 2),
    ],
)
def test_the_operators_allow_list_is_read(raw: str, count: int) -> None:
    assert len(egress.parse_operator_list(raw)) == count


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.parametrize(
    "raw",
    [
        "db.example.org:5432",
        "printer=db:1",
        "data_source=db.example.org",
        "data_source=db:0",
        "data_source=db:70000",
        "data_source=bad host:1",
    ],
)
def test_a_malformed_operator_list_is_refused(raw: str) -> None:
    with pytest.raises(ValueError):
        egress.parse_operator_list(raw)


@pytest.mark.req("NFR-SEC-022")
def test_the_container_networks_are_read_from_the_routing_tables(tmp_path: Path) -> None:
    folder = tmp_path
    (folder / "route").write_text(
        "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
        "eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n",
        encoding="utf-8",
    )
    (folder / "ipv6_route").write_text(
        "fd000000000000000000000000000000 40 00000000000000000000000000000000 00 "
        "00000000000000000000000000000000 00000100 00000001 00000000 00000001 eth0\n"
        "00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
        "fd000000000000000000000000000001 00000400 00000001 00000000 00000003 eth0\n",
        encoding="utf-8",
    )
    found = egress.connected_networks(folder / "route", folder / "ipv6_route")
    assert found == (ipaddress.ip_network("172.18.0.0/16"), ipaddress.ip_network("fd00::/64"))
    assert egress.connected_networks(folder / "missing", folder / "missing6") == ()


@pytest.mark.req("NFR-SEC-022")
def test_no_connection_is_kept_for_another_name_at_the_same_address() -> None:
    checker = egress.Guard(ALLOWED, resolver=Resolver(), container_networks=())
    client = checker.http_client("webhook")
    transport = client._transport
    assert isinstance(transport, egress._GuardedTransport)
    pool = transport.inner._pool  # type: ignore[attr-defined]
    assert pool._max_keepalive_connections == 0


@pytest.mark.req("NFR-SEC-022")
async def test_a_bad_port_host_or_scheme_is_refused() -> None:
    checker = guard(Resolver(["10.20.1.5"]))
    with pytest.raises(egress.RefusedError, match="port"):
        await checker.check("data_source", "db.example.org", 0)
    with pytest.raises(egress.RefusedError, match="host name"):
        await checker.check("data_source", "db_example!.org", 5432)
    seen, inner = recording(httpx.Response(200))
    async with checker.http_client("data_source", inner=inner) as client:
        with pytest.raises(egress.RefusedError, match="http and https"):
            await client.get("ftp://db.example.org:5432/")
    assert seen == []


@pytest.mark.req("NFR-SEC-022")
def test_an_unknown_purpose_is_refused() -> None:
    with pytest.raises(ValueError, match="purpose"):
        egress.Destination("printer", "db.example.org", frozenset({1}))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="purpose"):
        egress._purpose("printer")
    merged = egress.merged([ALLOWED.entries[0]], [ALLOWED.entries[1]])
    assert merged.entries == ALLOWED.entries[:2]


@pytest.mark.req("NFR-SEC-022")
async def test_the_system_resolver_answers_addresses() -> None:
    found = await egress.system_resolver("localhost", 80)
    assert found and all(address.is_loopback for address in found)
