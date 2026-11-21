# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guard of every server-side connection to a user-supplied destination (NFR-SEC-022, T-SRC-02;
application-security.md, "Outgoing connections"; #70, decision 10).

A destination is allowed when it is on the allow-list for the connection's purpose and port, by
name or by address range, and none of its addresses is blocked: loopback, link-local (cloud
metadata included), unspecified, multicast, broadcast, the IPv6 metadata address, the IPv4-mapped
forms of these, and the networks the container is attached to. The name is resolved once and the
connection is made to the address checked, never to a second resolution. HTTP goes through
`Guard.http_client`, which keeps the name for `Host` and TLS, follows no redirect for webhooks and
checks every hop for other purposes.

This is the only module of the services that opens connections to such destinations; the lint
`tools/lint/network_clients.py` refuses network clients elsewhere.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal, get_args

import httpx

Purpose = Literal["data_source", "webhook", "mail", "package_index", "single_sign_on"]
PURPOSES: Final = frozenset(get_args(Purpose))
Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Network = ipaddress.IPv4Network | ipaddress.IPv6Network
Resolver = Callable[[str, int], Awaitable[list[Address]]]

BLOCKED: Final[tuple[Network, ...]] = tuple(
    ipaddress.ip_network(network)
    for network in (
        "0.0.0.0/8",  # unspecified, "this network"
        "127.0.0.0/8",  # loopback
        "169.254.0.0/16",  # link-local, with the metadata address 169.254.169.254
        "224.0.0.0/4",  # multicast
        "255.255.255.255/32",  # broadcast
        "100.100.100.200/32",  # a cloud metadata address outside link-local
        "::/128",
        "::1/128",
        "fe80::/10",
        "ff00::/8",
        "fd00:ec2::254/128",  # the IPv6 metadata address
        # IPv6 forms that carry an IPv4 address, internal ones included: refused whole.
        "::/96",  # IPv4-compatible
        "::ffff:0:0:0/96",  # IPv4-translated
        "64:ff9b::/96",  # NAT64
        "64:ff9b:1::/48",  # local NAT64
        "2002::/16",  # 6to4
        "2001::/32",  # Teredo
    )
)
MAX_REDIRECTS: Final = 5
LABEL: Final = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


class RefusedError(Exception):
    """A destination the guard refuses; the message says why, and names no address."""


@dataclass(frozen=True)
class Destination:
    """One entry of the allow-list: a host name or an address range, with its ports."""

    purpose: Purpose
    host: str
    ports: frozenset[int]

    def __post_init__(self) -> None:
        if self.purpose not in PURPOSES:
            raise ValueError("unknown purpose")
        if not self.ports or not all(1 <= port <= 65535 for port in self.ports):
            raise ValueError("ports must be from 1 to 65535")
        if network_of(self.host) is None and not is_host_name(self.host):
            raise ValueError("a destination is a host name or an address range")

    @property
    def network(self) -> Network | None:
        return network_of(self.host)


@dataclass(frozen=True)
class AllowList:
    entries: tuple[Destination, ...] = ()

    @classmethod
    def of(cls, *entries: Destination) -> AllowList:
        return cls(tuple(entries))

    def names(self, purpose: Purpose, port: int) -> frozenset[str]:
        return frozenset(
            normal(entry.host)
            for entry in self.entries
            if entry.purpose == purpose and port in entry.ports and entry.network is None
        )

    def ranges(self, purpose: Purpose, port: int) -> tuple[Network, ...]:
        return tuple(
            entry.network
            for entry in self.entries
            if entry.purpose == purpose and port in entry.ports and entry.network is not None
        )


@dataclass(frozen=True)
class Checked:
    """A destination the guard allowed: connect to `address`, and name `host` to the server."""

    host: str
    address: Address
    port: int


def normal(host: str) -> str:
    return host.strip().lower().removesuffix(".").removeprefix("[").removesuffix("]")


def network_of(host: str) -> Network | None:
    try:
        return ipaddress.ip_network(normal(host))
    except ValueError:
        return None


def is_host_name(host: str) -> bool:
    name = normal(host)
    return 0 < len(name) <= 253 and all(LABEL.match(label) for label in name.split("."))


def _unmapped(address: Address) -> Address:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


async def system_resolver(name: str, port: int) -> list[Address]:
    """The addresses of `name`, from the system's resolver."""
    found = await asyncio.get_running_loop().getaddrinfo(name, port, type=socket.SOCK_STREAM)
    return [ipaddress.ip_address(entry[4][0]) for entry in found]


def connected_networks(
    route: Path = Path("/proc/net/route"), route6: Path = Path("/proc/net/ipv6_route")
) -> tuple[Network, ...]:
    """The networks this container is attached to: the routes without a gateway (#70)."""
    found: list[Network] = []
    if route.is_file():
        for line in route.read_text(encoding="ascii").splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 8 and int(fields[2], 16) == 0 and fields[0] != "lo":
                address = ipaddress.IPv4Address(int.from_bytes(bytes.fromhex(fields[1]), "little"))
                mask = ipaddress.IPv4Address(int.from_bytes(bytes.fromhex(fields[7]), "little"))
                found.append(ipaddress.ip_network(f"{address}/{mask}", strict=False))
    if route6.is_file():
        for line in route6.read_text(encoding="ascii").splitlines():
            fields = line.split()
            if len(fields) >= 10 and int(fields[4], 16) == 0 and fields[9] != "lo":
                prefix = ipaddress.IPv6Address(int(fields[0], 16))
                found.append(ipaddress.ip_network(f"{prefix}/{int(fields[1], 16)}", strict=False))
    return tuple(dict.fromkeys(found))


@dataclass
class Guard:
    allowed: AllowList
    resolver: Resolver = system_resolver
    container_networks: tuple[Network, ...] = field(default_factory=connected_networks)

    def _blocked(self, address: Address) -> bool:
        return any(address in network for network in (*BLOCKED, *self.container_networks))

    async def check(self, purpose: Purpose, host: str, port: int) -> Checked:
        """The address to connect to, or RefusedError."""
        if not 1 <= port <= 65535:
            raise RefusedError("the port is not valid")
        name = normal(host)
        try:
            literal: Address | None = ipaddress.ip_address(name)
        except ValueError:
            literal = None
        if literal is None and not is_host_name(name):
            raise RefusedError("the host name is not valid")
        # Resolved once: the connection goes to these addresses, never to a second answer.
        addresses = [literal] if literal is not None else await self.resolver(name, port)
        if not addresses:
            raise RefusedError("the name has no address")
        checked = [_unmapped(address) for address in addresses]
        if any(self._blocked(address) for address in checked):
            raise RefusedError("the destination is a blocked address")
        by_name = literal is None and name in self.allowed.names(purpose, port)
        ranges = self.allowed.ranges(purpose, port)
        by_range = all(any(address in network for network in ranges) for address in checked)
        if not (by_name or by_range):
            raise RefusedError("the destination is not allowed for this purpose")
        return Checked(name, checked[0], port)

    def http_client(
        self,
        purpose: Purpose,
        *,
        inner: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> httpx.AsyncClient:
        """An HTTP client whose every request, redirects included, passes the guard. Proxy
        settings of the environment are ignored: they would take the connection elsewhere."""
        return httpx.AsyncClient(
            # No connection is kept: the pool is keyed on the address, and a connection whose
            # certificate was checked for one name must not serve another name at that address.
            transport=_GuardedTransport(
                self,
                purpose,
                inner or httpx.AsyncHTTPTransport(limits=httpx.Limits(max_keepalive_connections=0)),
            ),
            follow_redirects=purpose != "webhook",
            max_redirects=MAX_REDIRECTS,
            timeout=timeout,
            trust_env=False,
        )


class _GuardedTransport(httpx.AsyncBaseTransport):
    def __init__(self, guard: Guard, purpose: Purpose, inner: httpx.AsyncBaseTransport) -> None:
        self.guard = guard
        self.purpose: Purpose = purpose
        self.inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        port = url.port or (443 if url.scheme == "https" else 80)
        if url.scheme not in {"http", "https"}:
            raise RefusedError("only http and https are allowed")
        checked = await self.guard.check(self.purpose, url.host, port)
        # The checked address, with the name for the Host header and for TLS (SNI and checking
        # the certificate).
        sent = httpx.Request(
            request.method,
            url.copy_with(host=str(checked.address)),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": checked.host},
        )
        return await self.inner.handle_async_request(sent)

    async def aclose(self) -> None:
        await self.inner.aclose()


def parse_operator_list(raw: str) -> tuple[Destination, ...]:
    """`DL_EGRESS_ALLOW`: `purpose=host:port` entries separated by commas; an IPv6 address or
    range goes in brackets (`data_source=[fd00::/8]:5432`)."""
    ports: dict[tuple[Purpose, str], set[int]] = {}
    for item in (part.strip() for part in raw.split(",")):
        if not item:
            continue
        purpose, equals, rest = item.partition("=")
        host, colon, port = rest.rpartition(":")
        if not equals or not colon or purpose not in PURPOSES or not port.isdigit():
            raise ValueError("an entry is purpose=host:port")
        key = (_purpose(purpose), normal(host))
        ports.setdefault(key, set()).add(int(port))
    return tuple(
        Destination(purpose, host, frozenset(found)) for (purpose, host), found in ports.items()
    )


def _purpose(value: str) -> Purpose:
    for purpose in get_args(Purpose):
        if purpose == value:
            return purpose  # type: ignore[no-any-return]
    raise ValueError("unknown purpose")


def merged(*lists: Iterable[Destination]) -> AllowList:
    """One allow-list from several sources: the operator's and the administrators'."""
    return AllowList(tuple(entry for entries in lists for entry in entries))
