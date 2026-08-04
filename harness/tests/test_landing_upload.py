from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from app.feed_generator import utc_timestamp
from app.landing_upload import DEFAULT_MAX_ZIP_BYTES, landing_zip_name, save_zip_to_landing


def test_landing_zip_name_is_unique_and_safe() -> None:
    now = datetime(2026, 8, 1, 17, 40, 0, tzinfo=UTC)
    name = landing_zip_name("../evil name!!.ZIP", now=now)
    assert name.startswith(f"client-portfolio-{utc_timestamp(now)}-upload-evil-name-")
    assert name.endswith(".zip")
    assert "/" not in name
    assert ".." not in name


def test_landing_zip_name_truncates_long_stem() -> None:
    long_name = ("a" * 80) + ".zip"
    name = landing_zip_name(long_name)
    # stamp + prefixes leave a bounded stem segment
    assert "-upload-" in name
    assert len(name) < 140
    assert name.endswith(".zip")


@pytest.mark.asyncio
async def test_save_zip_to_landing(tmp_path: Path) -> None:
    upload = UploadFile(
        filename="my-feed.zip",
        file=BytesIO(b"PK\x03\x04fake-zip"),
        headers=Headers({"content-type": "application/zip"}),
    )
    saved = await save_zip_to_landing(upload, tmp_path)
    assert saved.exists()
    assert saved.parent == tmp_path
    assert saved.name.startswith("client-portfolio-")
    assert saved.name.endswith(".zip")
    assert saved.read_bytes() == b"PK\x03\x04fake-zip"


@pytest.mark.asyncio
async def test_save_zip_rejects_non_zip(tmp_path: Path) -> None:
    upload = UploadFile(filename="notes.txt", file=BytesIO(b"hello"))
    with pytest.raises(ValueError, match=r"\.zip"):
        await save_zip_to_landing(upload, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_save_zip_rejects_oversized(tmp_path: Path) -> None:
    upload = UploadFile(filename="big.zip", file=BytesIO(b"x" * 64))
    with pytest.raises(ValueError, match="max size"):
        await save_zip_to_landing(upload, tmp_path, max_bytes=32)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_save_zip_rejects_empty(tmp_path: Path) -> None:
    upload = UploadFile(filename="empty.zip", file=BytesIO(b""))
    with pytest.raises(ValueError, match="empty"):
        await save_zip_to_landing(upload, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_default_max_matches_ingest() -> None:
    assert DEFAULT_MAX_ZIP_BYTES == 10_485_760
