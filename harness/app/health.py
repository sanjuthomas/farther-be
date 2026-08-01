from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import Settings


@dataclass(frozen=True)
class ServiceHealth:
    name: str
    status: str
    detail: str
    checked_at: str
    url: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def check_keycloak(settings: Settings, client: httpx.AsyncClient | None = None) -> ServiceHealth:
    url = (
        f"{settings.keycloak_internal_base_url.rstrip('/')}"
        f"/realms/{settings.keycloak_realm}/.well-known/openid-configuration"
    )
    return await _probe(
        name="keycloak",
        url=url,
        client=client,
        ok_when=lambda response: response.status_code == 200
        and "issuer" in _safe_json(response),
    )


async def check_ingest_api(settings: Settings, client: httpx.AsyncClient | None = None) -> ServiceHealth:
    url = f"{settings.ingest_api_base_url.rstrip('/')}/actuator/health"
    return await _probe(
        name="ingest-api",
        url=url,
        client=client,
        ok_when=lambda response: response.status_code == 200
        and str(_safe_json(response).get("status", "")).upper() == "UP",
    )


async def check_dependencies(settings: Settings) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=3.0) as client:
        keycloak = await check_keycloak(settings, client)
        ingest_api = await check_ingest_api(settings, client)
    services = [keycloak, ingest_api]
    overall = "up" if all(item.status == "up" for item in services) else "degraded"
    return {
        "status": overall,
        "checked_at": _utc_now(),
        "services": [item.to_dict() for item in services],
    }


async def _probe(
    *,
    name: str,
    url: str,
    client: httpx.AsyncClient | None,
    ok_when,
) -> ServiceHealth:
    checked_at = _utc_now()
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=3.0) as owned:
                response = await owned.get(url)
        else:
            response = await client.get(url)

        if ok_when(response):
            return ServiceHealth(
                name=name,
                status="up",
                detail=f"HTTP {response.status_code}",
                checked_at=checked_at,
                url=url,
            )
        return ServiceHealth(
            name=name,
            status="down",
            detail=f"HTTP {response.status_code}: {response.text[:160]}",
            checked_at=checked_at,
            url=url,
        )
    except httpx.HTTPError as exc:
        return ServiceHealth(
            name=name,
            status="down",
            detail=str(exc),
            checked_at=checked_at,
            url=url,
        )


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
        return payload if isinstance(payload, dict) else {}
    except ValueError:
        return {}
