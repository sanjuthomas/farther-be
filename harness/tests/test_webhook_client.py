import respx
from httpx import Response

from app.webhook_client import build_webhook_payload, post_feed_arrived


def test_build_webhook_payload_contains_required_fields() -> None:
    payload = build_webhook_payload("/tmp/client-portfolio-20260801T174000Z.zip", "abc")
    assert payload["event_type"] == "feed.arrived"
    assert payload["source"] == "harness"
    assert payload["feed"]["absolute_path"].endswith(".zip")
    assert payload["feed"]["checksum"] == "abc"
    assert payload["feed"]["checksum_algorithm"] == "SHA-256"
    assert "event_id" in payload
    assert payload["occurred_at"].endswith("Z")


def test_build_webhook_payload_allows_custom_algorithm() -> None:
    payload = build_webhook_payload("/tmp/x.zip", "abc", checksum_algorithm="MD5")
    assert payload["feed"]["checksum_algorithm"] == "MD5"


def test_build_webhook_payload_allows_explicit_event_id() -> None:
    payload = build_webhook_payload("/tmp/x.zip", "abc", event_id="")
    assert payload["event_id"] == ""


@respx.mock
async def test_post_feed_arrived_sends_bearer_and_payload() -> None:
    route = respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=Response(202, json={"event_id": "evt", "status": "accepted"})
    )
    response = await post_feed_arrived(
        "http://ingest-api:8080",
        "token-123",
        "/tmp/client-portfolio-20260801T174000Z.zip",
        "deadbeef",
    )
    assert response.status_code == 202
    assert route.called
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer token-123"
    assert b"checksum_algorithm" in request.content
