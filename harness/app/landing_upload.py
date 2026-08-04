"""Save an uploaded feed zip into the harness landing directory."""

from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile

from app.feed_generator import utc_timestamp

# Match ingest-api default INGEST_MAX_ZIP_BYTES (10 MiB).
DEFAULT_MAX_ZIP_BYTES = 10_485_760

_SAFE_STEM = re.compile(r"[^A-Za-z0-9._-]+")


def landing_zip_name(original_filename: str | None, *, now=None) -> str:
    """Build a unique landing zip name under the client-portfolio convention."""
    stamp = utc_timestamp(now)
    stem = Path(original_filename or "upload").name
    if stem.lower().endswith(".zip"):
        stem = stem[:-4]
    stem = _SAFE_STEM.sub("-", stem).strip(".-") or "upload"
    if len(stem) > 48:
        stem = stem[:48].rstrip(".-")
    return f"client-portfolio-{stamp}-upload-{stem}-{uuid4().hex[:8]}.zip"


async def save_zip_to_landing(
    upload: UploadFile,
    output_dir: Path,
    *,
    max_bytes: int = DEFAULT_MAX_ZIP_BYTES,
) -> Path:
    """Stream ``upload`` into ``output_dir`` and return the written path.

    Raises ``ValueError`` for empty/non-zip uploads or size over ``max_bytes``.
    """
    filename = upload.filename or ""
    if not filename.lower().endswith(".zip"):
        raise ValueError("Upload a .zip file.")

    output_dir.mkdir(parents=True, exist_ok=True)
    dest = output_dir / landing_zip_name(filename)
    written = 0
    try:
        with dest.open("wb") as handle:
            while True:
                chunk = await upload.read(64 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError(
                        f"Zip exceeds max size of {max_bytes} bytes "
                        f"(ingest-api INGEST_MAX_ZIP_BYTES)."
                    )
                handle.write(chunk)
        if written == 0:
            raise ValueError("Uploaded zip is empty.")
    except Exception:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()

    return dest
