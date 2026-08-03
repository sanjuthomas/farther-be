import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.feed_generator import (
    CASH_CUSIP,
    build_client_payload,
    build_holding_snapshot_payload,
    generate_zip,
    new_run_id,
    utc_timestamp,
    write_payload_zip,
)


def test_utc_timestamp_format() -> None:
    stamp = utc_timestamp(datetime(2026, 8, 1, 17, 40, 0, tzinfo=UTC))
    assert stamp == "20260801T174000Z"


def test_build_client_payload_shape() -> None:
    payload = build_client_payload(1, now=datetime(2026, 8, 1, tzinfo=UTC))
    assert payload["client_id"] == "CLT-10001"
    assert payload["accounts"]
    assert payload["accounts"][0]["holdings"]
    assert payload["last_updated"].endswith("Z")


def test_build_client_payload_unique_run_ids() -> None:
    run_id = "abc123def0"
    payload = build_client_payload(1, now=datetime(2026, 8, 1, tzinfo=UTC), run_id=run_id)
    assert payload["client_id"] == "CLT-abc123def0-1"
    assert payload["advisor_id"] == "ADV-abc123def0-1"
    assert payload["accounts"][0]["account_id"] == "ACC-abc123def0-1-0"
    cusips = {h["cusip"] for h in payload["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP}
    assert cusips
    assert "922908769" not in cusips
    other = build_client_payload(1, now=datetime(2026, 8, 1, tzinfo=UTC), run_id="zzz999zzz9")
    other_cusips = {
        h["cusip"] for h in other["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP
    }
    assert cusips.isdisjoint(other_cusips)


def test_generate_zip_writes_named_json_entries(tmp_path: Path) -> None:
    generated = generate_zip(
        2,
        tmp_path,
        now=datetime(2026, 8, 1, 17, 40, 0, tzinfo=UTC),
    )
    assert generated.zip_path.name == "client-portfolio-20260801T174000Z.zip"
    assert [p["client_id"] for p in generated.payloads] == ["CLT-10001", "CLT-10002"]
    with zipfile.ZipFile(generated.zip_path) as archive:
        names = sorted(archive.namelist())
        assert names == ["CLT-10001.json", "CLT-10002.json"]
        first = json.loads(archive.read("CLT-10001.json"))
        assert first["client_id"] == "CLT-10001"


def test_generate_zip_with_run_id(tmp_path: Path) -> None:
    run_id = new_run_id()
    generated = generate_zip(
        1,
        tmp_path,
        now=datetime(2026, 8, 1, 17, 40, 0, tzinfo=UTC),
        run_id=run_id,
    )
    assert generated.run_id == run_id
    assert generated.zip_path.name == f"client-portfolio-20260801T174000Z-{run_id}.zip"
    assert generated.payloads[0]["client_id"] == f"CLT-{run_id}-1"
    with zipfile.ZipFile(generated.zip_path) as archive:
        assert archive.namelist() == [f"CLT-{run_id}-1.json"]


def test_generate_zip_run_ids_do_not_collide_in_same_second(tmp_path: Path) -> None:
    now = datetime(2026, 8, 1, 17, 40, 0, tzinfo=UTC)
    first = generate_zip(1, tmp_path / "a", now=now, run_id="aaaaaaaaaa")
    second = generate_zip(1, tmp_path / "b", now=now, run_id="bbbbbbbbbb")
    assert first.zip_path.name != second.zip_path.name
    assert "aaaaaaaaaa" in first.zip_path.name
    assert "bbbbbbbbbb" in second.zip_path.name


def test_generate_zip_rejects_non_positive() -> None:
    with pytest.raises(ValueError):
        generate_zip(0, Path("/tmp"))


def test_build_holding_snapshot_payload_controls_holdings() -> None:
    run_id = "snap000001"
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0, 2],
        now=datetime(2026, 8, 2, tzinfo=UTC),
        quantity_by_offset={0: 42.0},
        first_name="Ada",
        last_name="King",
        email="ada.king@example.com",
    )
    holdings = payload["accounts"][0]["holdings"]
    assert payload["client_id"] == f"CLT-{run_id}-1"
    assert payload["first_name"] == "Ada"
    assert payload["last_name"] == "King"
    assert payload["email"] == "ada.king@example.com"
    assert len(holdings) == 3  # two securities + cash
    assert holdings[0]["quantity"] == 42.0
    empty = build_holding_snapshot_payload(run_id=run_id, holding_offsets=[])
    assert len(empty["accounts"][0]["holdings"]) == 1
    assert empty["accounts"][0]["holdings"][0]["cusip"] == "CASHUSD001"
    assert (
        empty["accounts"][0]["total_value"] == empty["accounts"][0]["holdings"][0]["market_value"]
    )


def test_build_holding_snapshot_payload_multi_account_and_shared_cusip() -> None:
    run_id = "multi00001"
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        account_holding_offsets=[[0, 1], [2]],
        now=datetime(2026, 8, 2, tzinfo=UTC),
    )
    assert len(payload["accounts"]) == 2
    assert payload["accounts"][0]["account_id"] == f"ACC-{run_id}-1-0"
    assert payload["accounts"][1]["account_id"] == f"ACC-{run_id}-1-1"
    assert len(payload["accounts"][0]["holdings"]) == 3  # 2 securities + cash
    assert len(payload["accounts"][1]["holdings"]) == 2  # 1 security + cash

    shared = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0, 1],
        unique_cusip=False,
    )
    assert shared["accounts"][0]["holdings"][0]["cusip"] == "922908769"
    assert shared["accounts"][0]["holdings"][1]["cusip"] == "921937835"


def test_write_payload_zip_uses_label(tmp_path: Path) -> None:
    payload = build_holding_snapshot_payload(run_id="lab0000001", holding_offsets=[0])
    generated = write_payload_zip(
        [payload],
        tmp_path,
        now=datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC),
        run_id="lab0000001",
        label="seed_ab",
    )
    assert "seed_ab" in generated.zip_path.name
    assert generated.payloads[0]["client_id"] == payload["client_id"]


def test_write_raw_client_zip_allows_invalid_json(tmp_path: Path) -> None:
    from app.feed_generator import write_raw_client_zip

    generated = write_raw_client_zip(
        client_id="CLT-bad-1",
        body='{"client_id":"CLT-bad-1","accounts":[',
        output_dir=tmp_path,
        now=datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC),
        run_id="bad0000001",
        label="malformed",
    )
    assert "malformed" in generated.zip_path.name
    with zipfile.ZipFile(generated.zip_path) as archive:
        assert archive.namelist() == ["CLT-bad-1.json"]
        assert archive.read("CLT-bad-1.json").decode("utf-8").endswith("[")
