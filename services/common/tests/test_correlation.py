# SPDX-License-Identifier: AGPL-3.0-or-later
import httpx
import pytest
from datalab_common import calls, correlation
from datalab_common.testing import capture_logs

pytestmark = pytest.mark.req("NFR-OPS-005")

GATEWAY = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACE = "0af7651916cd43dd8448eb211c80319c"


def test_the_gateway_identifier_is_kept() -> None:
    assert correlation.from_headers({"x-dl-request-id": GATEWAY.upper()}) == GATEWAY


def test_a_client_trace_id_is_never_the_correlation_identifier() -> None:
    # A trace id is shared by many requests; the identifier names one request.
    headers = {"traceparent": f"00-{TRACE}-b7ad6b7169203331-01"}
    assert correlation.from_headers(headers) != TRACE


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"x-dl-request-id": "not-an-id"},
        {"x-dl-request-id": "0" * 32},
        {"x-dl-request-id": GATEWAY + "\nInjected: yes"},
        {"x-dl-request-id": GATEWAY[:31]},
    ],
)
def test_a_missing_or_malformed_identifier_is_replaced_by_a_new_one(
    headers: dict[str, str],
) -> None:
    created = correlation.from_headers(headers)
    assert correlation.valid(created)
    assert created not in {GATEWAY, TRACE}


def test_the_identifier_is_bound_only_inside_the_block() -> None:
    assert correlation.current() is None
    with correlation.bound(GATEWAY):
        assert correlation.current() == GATEWAY
        assert correlation.outgoing_headers() == {"X-DL-Request-Id": GATEWAY}
    assert correlation.current() is None
    assert correlation.outgoing_headers() == {}


@pytest.mark.parametrize("identifier", ["abc", GATEWAY + "\n", GATEWAY.upper()])
def test_binding_a_malformed_identifier_is_refused(identifier: str) -> None:
    with pytest.raises(ValueError, match="32 lower-case"), correlation.bound(identifier):
        pass


@pytest.mark.anyio
async def test_calls_to_other_services_carry_the_identifier() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    async with calls.service_client(
        "http://query:8000", transport=httpx.MockTransport(answer)
    ) as client:
        with correlation.bound(GATEWAY):
            await client.get("/healthz")
    assert seen[0].headers["X-DL-Request-Id"] == GATEWAY
    assert str(seen[0].url) == "http://query:8000/healthz"


@pytest.mark.anyio
@pytest.mark.req("NFR-OPS-004")
async def test_addresses_of_calls_are_not_written_to_the_logs() -> None:
    planted = "Planted-Query-4410"
    transport = httpx.MockTransport(lambda request: httpx.Response(204))
    with capture_logs("test", "debug") as captured:
        async with calls.service_client("http://query:8000", transport=transport) as client:
            await client.get("/rows", params={"filter": planted})
    assert planted not in "\n".join(captured.raw())


def test_the_gateway_uuid_form_is_kept_without_its_dashes() -> None:
    received = "4bf92f35-77b3-4da6-a3ce-929d0e0e4736"
    assert correlation.from_headers({"x-dl-request-id": received}) == GATEWAY
