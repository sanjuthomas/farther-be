from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


ASSET_CLASSES = ("US_EQUITY", "FIXED_INCOME", "INTL_EQUITY")
HOLDING_TEMPLATES = (
    ("VTI", "922908769", "Vanguard Total Stock Market ETF", 255.00, "US_EQUITY"),
    ("BND", "921937835", "Vanguard Total Bond Market ETF", 74.00, "FIXED_INCOME"),
    ("VXUS", "922042775", "Vanguard Total International Stock ETF", 56.00, "INTL_EQUITY"),
    ("VOO", "922908363", "Vanguard S&P 500 ETF", 495.00, "US_EQUITY"),
)


@dataclass(frozen=True)
class GeneratedFeed:
    zip_path: Path
    client_count: int
    payloads: tuple[dict[str, Any], ...]
    run_id: str | None = None


def utc_timestamp(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y%m%dT%H%M%SZ")


def new_run_id() -> str:
    """Short unique token for one-off feed identities (e2e)."""
    return uuid4().hex[:10]


def _unique_cusip(run_id: str, index: int, holding_offset: int) -> str:
    digest = hashlib.sha256(f"{run_id}:{index}:{holding_offset}".encode()).hexdigest()
    return digest[:9].upper()


def build_client_payload(
    index: int,
    now: datetime | None = None,
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)

    if run_id:
        client_id = f"CLT-{run_id}-{index}"
        advisor_id = f"ADV-{run_id}-{index}"
    else:
        client_id = f"CLT-{10000 + index}"
        advisor_id = f"ADV-{(index % 50) + 1:04d}"

    account_count = 1 + (index % 2)
    accounts = []
    for account_offset in range(account_count):
        if run_id:
            account_id = f"ACC-{run_id}-{index}-{account_offset}"
        else:
            account_id = f"ACC-{10000 + index * 10 + account_offset}"
        holding_count = 1 + ((index + account_offset) % 3)
        holdings = []
        total_holdings_value = 0.0
        for holding_offset in range(holding_count):
            ticker, cusip, description, price, asset_class = HOLDING_TEMPLATES[
                (index + holding_offset) % len(HOLDING_TEMPLATES)
            ]
            if run_id:
                cusip = _unique_cusip(run_id, index, holding_offset)
                ticker = f"{ticker[:3]}{run_id[:3].upper()}{holding_offset}"
                description = f"{description} ({run_id})"
            quantity = float(10 + index + holding_offset * 5)
            market_value = round(quantity * price, 2)
            cost_basis = round(market_value * 0.9, 2)
            total_holdings_value += market_value
            holdings.append(
                {
                    "ticker": ticker,
                    "cusip": cusip,
                    "description": description,
                    "quantity": quantity,
                    "market_value": market_value,
                    "cost_basis": cost_basis,
                    "price": price,
                    "asset_class": asset_class,
                }
            )
        cash_balance = round(1000.0 + index * 10.5 + account_offset * 25, 2)
        accounts.append(
            {
                "account_id": account_id,
                "account_type": "INDIVIDUAL" if account_offset == 0 else "ROTH_IRA",
                "custodian": "Apex Clearing",
                "opened_date": "2023-03-15",
                "status": "ACTIVE",
                "holdings": holdings,
                "cash_balance": cash_balance,
                "total_value": round(total_holdings_value + cash_balance, 2),
            }
        )

    return {
        "client_id": client_id,
        "first_name": f"Client{index}",
        "last_name": "Example",
        "email": f"client{index}@example.com",
        "accounts": accounts,
        "advisor_id": advisor_id,
        "last_updated": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def generate_zip(
    client_count: int,
    output_dir: Path,
    now: datetime | None = None,
    *,
    run_id: str | None = None,
) -> GeneratedFeed:
    if client_count < 1:
        raise ValueError("client_count must be >= 1")

    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_timestamp(now)
    # Include run_id so burst/stress zips in the same UTC second do not collide.
    # Stager extracts to staging/{zipFileName}/ — identical names overwrite each other.
    if run_id:
        zip_path = output_dir / f"client-portfolio-{stamp}-{run_id}.zip"
    else:
        zip_path = output_dir / f"client-portfolio-{stamp}.zip"

    payloads: list[dict[str, Any]] = []
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index in range(1, client_count + 1):
            payload = build_client_payload(index, now=now, run_id=run_id)
            payloads.append(payload)
            client_id = payload["client_id"]
            archive.writestr(f"{client_id}.json", json.dumps(payload, indent=2))

    return GeneratedFeed(
        zip_path=zip_path,
        client_count=client_count,
        payloads=tuple(payloads),
        run_id=run_id,
    )
