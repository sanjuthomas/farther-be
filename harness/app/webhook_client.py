from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx

from app.checksum import CHECKSUM_ALGORITHM


def build_webhook_payload(
    absolute_path: str,
    checksum: str,
    checksum_algorithm: str = CHECKSUM_ALGORITHM,
    *,
    event_id: str | None = None,
) -> dict[str, Any]:
    return {
        "event_id": str(uuid4()) if event_id is None else event_id,
        "event_type": "feed.arrived",
        "occurred_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "harness",
        "feed": {
            "absolute_path": absolute_path,
            "checksum": checksum,
            "checksum_algorithm": checksum_algorithm,
        },
    }


async def post_feed_arrived(
    ingest_api_base_url: str,
    access_token: str,
    absolute_path: str,
    checksum: str,
    client: httpx.AsyncClient | None = None,
    checksum_algorithm: str = CHECKSUM_ALGORITHM,
    *,
    event_id: str | None = None,
) -> httpx.Response:
    payload = build_webhook_payload(
        absolute_path,
        checksum,
        checksum_algorithm=checksum_algorithm,
        event_id=event_id,
    )
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    url = f"{ingest_api_base_url.rstrip('/')}/webhooks/v1/feeds/client-portfolio"

    if client is None:
        async with httpx.AsyncClient(timeout=30.0) as owned_client:
            return await owned_client.post(url, json=payload, headers=headers)
    return await client.post(url, json=payload, headers=headers)
