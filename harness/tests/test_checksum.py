from pathlib import Path

from app.checksum import CHECKSUM_ALGORITHM, sha256_file


def test_sha256_file(tmp_path: Path) -> None:
    target = tmp_path / "sample.bin"
    target.write_bytes(b"farther-feed")
    digest = sha256_file(target)
    assert len(digest) == 64
    assert digest == sha256_file(target)
    assert CHECKSUM_ALGORITHM == "SHA-256"
