# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client for calls from one DataLab service to another, inside the deployment's network.

It carries the correlation identifier of the current request (NFR-OPS-005). It is not for
user-supplied destinations: those go through the outgoing guard.
"""

# datalab: internal-network — calls between DataLab services
import httpx

from datalab_common import correlation


async def _add_correlation(request: httpx.Request) -> None:
    request.headers.update(correlation.outgoing_headers())


def service_client(
    base_url: str, *, timeout: float = 10.0, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url,
        timeout=timeout,
        transport=transport,
        event_hooks={"request": [_add_correlation]},
        # Proxy variables of the environment are not followed, nor are redirects: the
        # destination is always the named service.
        trust_env=False,
        follow_redirects=False,
    )
