from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import psycopg

from app.config import Settings


@dataclass(frozen=True)
class ServiceHealth:
    name: str
    status: str
    detail: str
    checked_at: str
    url: str
    healthy: int | None = None
    replicas: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def actuator_health_urls(csv_or_base: str, *, fallback_base: str) -> list[str]:
    """Build /actuator/health URLs from a comma-separated base list (or one fallback)."""
    raw = (csv_or_base or fallback_base).strip()
    urls: list[str] = []
    for part in raw.split(","):
        base = part.strip().rstrip("/")
        if not base:
            continue
        if base.endswith("/actuator/health"):
            urls.append(base)
        else:
            urls.append(f"{base}/actuator/health")
    return urls


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


async def check_keycloak(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    url = (
        f"{settings.keycloak_internal_base_url.rstrip('/')}"
        f"/realms/{settings.keycloak_realm}/.well-known/openid-configuration"
    )
    return await _probe(
        name="keycloak",
        url=url,
        client=client,
        ok_when=lambda response: response.status_code == 200 and "issuer" in _safe_json(response),
    )


async def check_ingest_api(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    url = f"{settings.ingest_api_base_url.rstrip('/')}/actuator/health"
    return await _probe(
        name="ingest-api",
        url=url,
        client=client,
        ok_when=lambda response: (
            response.status_code == 200
            and str(_safe_json(response).get("status", "")).upper() == "UP"
        ),
    )


async def check_stager(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    urls = actuator_health_urls(settings.stager_health_urls, fallback_base=settings.stager_base_url)
    return await _probe_replicas(
        name="stager",
        urls=urls,
        client=client,
        ok_when=lambda response: (
            response.status_code == 200
            and str(_safe_json(response).get("status", "")).upper() == "UP"
        ),
    )


async def check_etl(settings: Settings, client: httpx.AsyncClient | None = None) -> ServiceHealth:
    urls = actuator_health_urls(settings.etl_health_urls, fallback_base=settings.etl_base_url)
    return await _probe_replicas(
        name="etl",
        urls=urls,
        client=client,
        ok_when=lambda response: (
            response.status_code == 200
            and str(_safe_json(response).get("status", "")).upper() == "UP"
        ),
    )


async def check_ops_console(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    url = f"{settings.ops_console_base_url.rstrip('/')}/health"
    return await _probe(
        name="ops-console",
        url=url,
        client=client,
        ok_when=lambda response: (
            response.status_code == 200
            and str(_safe_json(response).get("status", "")).lower() == "ok"
        ),
    )


async def check_portfolio_ui(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    url = f"{settings.portfolio_ui_base_url.rstrip('/')}/health"
    return await _probe(
        name="portfolio-ui",
        url=url,
        client=client,
        ok_when=lambda response: (
            response.status_code == 200
            and str(_safe_json(response).get("status", "")).lower() == "ok"
        ),
    )


async def check_slo_dashboard(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    """Grafana hosts the Farther pipeline SLO dashboard."""
    url = f"{settings.slo_dashboard_base_url.rstrip('/')}/api/health"
    return await _probe(
        name="slo-dashboard",
        url=url,
        client=client,
        ok_when=lambda response: (
            response.status_code == 200
            and str(_safe_json(response).get("database", "")).lower() == "ok"
        ),
    )


def redact_database_url(database_url: str) -> str:
    """Hide password in a Postgres DSN for health UI / logs."""
    parsed = urlparse(database_url)
    if not parsed.password:
        return database_url
    user = parsed.username or ""
    host = parsed.hostname or ""
    netloc = f"{user}:***@{host}"
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    return urlunparse(parsed._replace(netloc=netloc))


def ping_postgres(database_url: str) -> None:
    with psycopg.connect(database_url, connect_timeout=3) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()


async def check_postgres(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ServiceHealth:
    """SELECT 1 against configured Postgres URL(s). Ops and portfolio share one database."""
    del client  # unused; signature matches other checkers
    checked_at = _utc_now()
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    if settings.portfolio_database_url:
        targets.append(("farther", settings.portfolio_database_url))
        seen.add(settings.portfolio_database_url)
    if settings.ops_database_url and settings.ops_database_url not in seen:
        targets.append(("farther", settings.ops_database_url))

    display_url = (
        redact_database_url(settings.portfolio_database_url)
        if settings.portfolio_database_url
        else redact_database_url(settings.ops_database_url)
        if settings.ops_database_url
        else "postgresql://"
    )

    if not targets:
        return ServiceHealth(
            name="postgres",
            status="down",
            detail="no database URL configured",
            checked_at=checked_at,
            url=display_url,
        )

    ok_labels: list[str] = []
    for label, dsn in targets:
        try:
            await asyncio.to_thread(ping_postgres, dsn)
        except Exception as exc:
            return ServiceHealth(
                name="postgres",
                status="down",
                detail=f"{label}: {exc}",
                checked_at=checked_at,
                url=display_url,
            )
        ok_labels.append(label)

    return ServiceHealth(
        name="postgres",
        status="up",
        detail=" · ".join(f"{label} ok" for label in ok_labels),
        checked_at=checked_at,
        url=display_url,
    )


async def check_dependencies(settings: Settings) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=3.0) as client:
        services = list(
            await asyncio.gather(
                check_keycloak(settings, client),
                check_ingest_api(settings, client),
                check_stager(settings, client),
                check_etl(settings, client),
                check_ops_console(settings, client),
                check_portfolio_ui(settings, client),
                check_slo_dashboard(settings, client),
                check_postgres(settings, client),
            )
        )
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


async def _probe_one(url: str, client: httpx.AsyncClient | None, ok_when) -> bool:
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=3.0) as owned:
                response = await owned.get(url)
        else:
            response = await client.get(url)
        return bool(ok_when(response))
    except httpx.HTTPError:
        return False


async def _probe_replicas(
    *,
    name: str,
    urls: list[str],
    client: httpx.AsyncClient | None,
    ok_when,
) -> ServiceHealth:
    checked_at = _utc_now()
    if not urls:
        return ServiceHealth(
            name=name,
            status="down",
            detail="0/0 up · no health URLs configured",
            checked_at=checked_at,
            url="",
            healthy=0,
            replicas=0,
        )
    if len(urls) == 1:
        single = await _probe(name=name, url=urls[0], client=client, ok_when=ok_when)
        healthy = 1 if single.status == "up" else 0
        return ServiceHealth(
            name=name,
            status=single.status,
            detail=f"{healthy}/1 up",
            checked_at=checked_at,
            url=urls[0],
            healthy=healthy,
            replicas=1,
        )

    flags = await asyncio.gather(*[_probe_one(url, client, ok_when) for url in urls])
    healthy = sum(1 for ok in flags if ok)
    replicas = len(urls)
    status = "up" if healthy == replicas else "down"
    return ServiceHealth(
        name=name,
        status=status,
        detail=f"{healthy}/{replicas} up",
        checked_at=checked_at,
        url=",".join(urls),
        healthy=healthy,
        replicas=replicas,
    )


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
        return payload if isinstance(payload, dict) else {}
    except ValueError:
        return {}
