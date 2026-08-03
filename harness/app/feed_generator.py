from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

ASSET_CLASSES = ("US_EQUITY", "FIXED_INCOME", "INTL_EQUITY", "CASH")
CASH_TICKER = "CASH"
CASH_CUSIP = "CASHUSD001"
CASH_DESCRIPTION = "Cash or Cash Equivalent"
CASH_ASSET_CLASS = "CASH"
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
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    else:
        moment = moment.astimezone(UTC)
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
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    else:
        moment = moment.astimezone(UTC)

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
        holdings, total_value = _with_cash_and_total(holdings, cash_balance)
        accounts.append(
            {
                "account_id": account_id,
                "account_type": "INDIVIDUAL" if account_offset == 0 else "ROTH_IRA",
                "custodian": "Apex Clearing",
                "opened_date": "2023-03-15",
                "status": "ACTIVE",
                "holdings": holdings,
                "total_value": total_value,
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


# Canonical portfolio.account_status values (plus ETL aliases for soft holds / closed).
ACCOUNT_STATUSES = (
    "ACTIVE",
    "PENDING",
    "UPDATING",
    "INACTIVE",
    "SUSPENDED",
    "CLOSED",
)


def build_cash_holding(amount: float) -> dict[str, Any]:
    """Cash / cash-equivalent position (price=1, qty=market_value=amount)."""
    cash = round(float(amount), 2)
    return {
        "ticker": CASH_TICKER,
        "cusip": CASH_CUSIP,
        "description": CASH_DESCRIPTION,
        "quantity": cash,
        "market_value": cash,
        "cost_basis": cash,
        "price": 1.0,
        "asset_class": CASH_ASSET_CLASS,
    }


def _with_cash_and_total(
    holdings: list[dict[str, Any]],
    cash_balance: float,
) -> tuple[list[dict[str, Any]], float]:
    """Append cash holding when amount > 0; return holdings + total_value."""
    out = list(holdings)
    cash = round(float(cash_balance), 2)
    if cash > 0:
        out.append(build_cash_holding(cash))
    total = round(sum(float(h["market_value"]) for h in out), 2)
    return out, total


def build_holding(
    *,
    run_id: str,
    holding_offset: int,
    quantity: float | None = None,
    unique_cusip: bool = True,
) -> dict[str, Any]:
    """One holding; unique_cusip=False reuses HOLDING_TEMPLATES CUSIPs (shared-security tests)."""
    ticker, base_cusip, description, price, asset_class = HOLDING_TEMPLATES[
        holding_offset % len(HOLDING_TEMPLATES)
    ]
    if unique_cusip:
        cusip = _unique_cusip(run_id, 1, holding_offset)
        ticker = f"{ticker[:3]}{run_id[:3].upper()}{holding_offset}"
        description = f"{description} ({run_id})"
    else:
        cusip = base_cusip
    qty = float(10 + holding_offset * 5) if quantity is None else float(quantity)
    market_value = round(qty * price, 2)
    return {
        "ticker": ticker,
        "cusip": cusip,
        "description": description,
        "quantity": qty,
        "market_value": market_value,
        "cost_basis": round(market_value * 0.9, 2),
        "price": price,
        "asset_class": asset_class,
    }


def build_holding_snapshot_payload(
    *,
    run_id: str,
    holding_offsets: list[int] | None = None,
    now: datetime | None = None,
    quantity_by_offset: dict[int, float] | None = None,
    first_name: str = "Snapshot",
    last_name: str = "Client",
    email: str | None = None,
    unique_cusip: bool = True,
    account_holding_offsets: list[list[int]] | None = None,
    client_index: int = 1,
    status: str = "ACTIVE",
    cash_balance: float | None = None,
) -> dict[str, Any]:
    """Client feed with explicit holding sets (full snapshot semantics).

    Pass ``holding_offsets`` for one account, or ``account_holding_offsets`` for
    multiple accounts (e.g. ``[[0, 1], [2]]`` → ACC-…-0 with A,B and ACC-…-1 with C).
    ``status`` is written on every account (canonical portfolio.account_status).
    Cash is emitted as a holding (CUSIP CASHUSD001) when cash_balance > 0.
    Default cash is 1000 + 25*account_offset; pass 0 for a cash-free book.
    """
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    else:
        moment = moment.astimezone(UTC)

    if account_holding_offsets is not None:
        per_account = account_holding_offsets
    elif holding_offsets is not None:
        per_account = [holding_offsets]
    else:
        raise ValueError("holding_offsets or account_holding_offsets is required")

    accounts: list[dict[str, Any]] = []
    for account_offset, offsets in enumerate(per_account):
        holdings: list[dict[str, Any]] = []
        for offset in offsets:
            qty = None if quantity_by_offset is None else quantity_by_offset.get(offset)
            holding = build_holding(
                run_id=run_id,
                holding_offset=offset,
                quantity=qty,
                unique_cusip=unique_cusip,
            )
            holdings.append(holding)
        if cash_balance is None:
            cash = 1000.0 + account_offset * 25.0
        else:
            cash = float(cash_balance)
        # CLOSED accounts must be an empty book (no cash holding).
        if status.upper() == "CLOSED":
            cash = 0.0
        holdings, total_value = _with_cash_and_total(holdings, cash)
        accounts.append(
            {
                "account_id": f"ACC-{run_id}-{client_index}-{account_offset}",
                "account_type": "INDIVIDUAL" if account_offset == 0 else "ROTH_IRA",
                "custodian": "Apex Clearing",
                "opened_date": "2023-03-15",
                "status": status,
                "holdings": holdings,
                "total_value": total_value,
            }
        )

    return {
        "client_id": f"CLT-{run_id}-{client_index}",
        "first_name": first_name,
        "last_name": last_name,
        "email": email if email is not None else f"snapshot-{run_id}@example.com",
        "accounts": accounts,
        "advisor_id": f"ADV-{run_id}-{client_index}",
        "last_updated": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def write_payload_zip(
    payloads: list[dict[str, Any]],
    output_dir: Path,
    now: datetime | None = None,
    *,
    run_id: str | None = None,
    label: str | None = None,
) -> GeneratedFeed:
    """Write an explicit list of client payloads into a landing zip."""
    if not payloads:
        raise ValueError("payloads must be non-empty")

    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_timestamp(now)
    parts = ["client-portfolio", stamp]
    if run_id:
        parts.append(run_id)
    if label:
        parts.append(label)
    zip_path = output_dir / f"{'-'.join(parts)}.zip"

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for payload in payloads:
            client_id = payload["client_id"]
            archive.writestr(f"{client_id}.json", json.dumps(payload, indent=2))

    return GeneratedFeed(
        zip_path=zip_path,
        client_count=len(payloads),
        payloads=tuple(payloads),
        run_id=run_id,
    )


def write_raw_client_zip(
    *,
    client_id: str,
    body: str,
    output_dir: Path,
    now: datetime | None = None,
    run_id: str | None = None,
    label: str | None = None,
) -> GeneratedFeed:
    """Write a zip with one client JSON entry using raw body bytes (may be invalid JSON)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_timestamp(now)
    parts = ["client-portfolio", stamp]
    if run_id:
        parts.append(run_id)
    if label:
        parts.append(label)
    zip_path = output_dir / f"{'-'.join(parts)}.zip"

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{client_id}.json", body)

    return GeneratedFeed(
        zip_path=zip_path,
        client_count=1,
        payloads=({"client_id": client_id},),
        run_id=run_id,
    )


def generate_zip(
    client_count: int,
    output_dir: Path,
    now: datetime | None = None,
    *,
    run_id: str | None = None,
) -> GeneratedFeed:
    if client_count < 1:
        raise ValueError("client_count must be >= 1")

    payloads = [
        build_client_payload(index, now=now, run_id=run_id) for index in range(1, client_count + 1)
    ]
    return write_payload_zip(payloads, output_dir, now=now, run_id=run_id)
