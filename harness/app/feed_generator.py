from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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


def utc_timestamp(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y%m%dT%H%M%SZ")


def build_client_payload(index: int, now: datetime | None = None) -> dict[str, Any]:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)

    client_id = f"CLT-{10000 + index}"
    account_count = 1 + (index % 2)
    accounts = []
    for account_offset in range(account_count):
        account_id = f"ACC-{10000 + index * 10 + account_offset}"
        holding_count = 1 + ((index + account_offset) % 3)
        holdings = []
        total_holdings_value = 0.0
        for holding_offset in range(holding_count):
            ticker, cusip, description, price, asset_class = HOLDING_TEMPLATES[
                (index + holding_offset) % len(HOLDING_TEMPLATES)
            ]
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
        "advisor_id": f"ADV-{(index % 50) + 1:04d}",
        "last_updated": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def generate_zip(client_count: int, output_dir: Path, now: datetime | None = None) -> GeneratedFeed:
    if client_count < 1:
        raise ValueError("client_count must be >= 1")

    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_timestamp(now)
    zip_path = output_dir / f"client-portfolio-{stamp}.zip"

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index in range(1, client_count + 1):
            payload = build_client_payload(index, now=now)
            client_id = payload["client_id"]
            archive.writestr(f"{client_id}.json", json.dumps(payload, indent=2))

    return GeneratedFeed(zip_path=zip_path, client_count=client_count)
