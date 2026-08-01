import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.feed_generator import build_client_payload, generate_zip, utc_timestamp


def test_utc_timestamp_format() -> None:
    stamp = utc_timestamp(datetime(2026, 8, 1, 17, 40, 0, tzinfo=timezone.utc))
    assert stamp == "20260801T174000Z"


def test_build_client_payload_shape() -> None:
    payload = build_client_payload(1, now=datetime(2026, 8, 1, tzinfo=timezone.utc))
    assert payload["client_id"] == "CLT-10001"
    assert payload["accounts"]
    assert payload["accounts"][0]["holdings"]
    assert payload["last_updated"].endswith("Z")


def test_generate_zip_writes_named_json_entries(tmp_path: Path) -> None:
    generated = generate_zip(
        2,
        tmp_path,
        now=datetime(2026, 8, 1, 17, 40, 0, tzinfo=timezone.utc),
    )
    assert generated.zip_path.name == "client-portfolio-20260801T174000Z.zip"
    with zipfile.ZipFile(generated.zip_path) as archive:
        names = sorted(archive.namelist())
        assert names == ["CLT-10001.json", "CLT-10002.json"]
        first = json.loads(archive.read("CLT-10001.json"))
        assert first["client_id"] == "CLT-10001"


def test_generate_zip_rejects_non_positive() -> None:
    with pytest.raises(ValueError):
        generate_zip(0, Path("/tmp"))
