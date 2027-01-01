"""Resolve a single retained confirmation artifact inside the Desktop Jobs evidence directory."""

import hashlib
import re

CONFIRMATION = re.compile(
    r"thank(?:s| you) for (?:applying|your application)|application (?:was |has been )?(?:successfully )?(?:received|submitted)|received your application",
    re.I,
)


def receipt(root, entry, expected=None):
    for reference in entry.get("evidence") or []:
        if not isinstance(reference, str):
            continue
        path = (root / reference).resolve()
        if (
            not path.is_relative_to(root / "evidence")
            or not path.is_file()
            or path.stat().st_size > 8_000_000
        ):
            continue
        if not re.search(
            r"confirm|post-submit|success|thank|receipt|after-submit", path.name, re.I
        ):
            continue
        suffix = path.suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg", ".txt", ".json"):
            continue
        data = path.read_bytes()
        if suffix == ".png" and data.startswith(bytes.fromhex("89504e470d0a1a0a")):
            mime = "image/png"
        elif suffix in (".jpg", ".jpeg") and data.startswith(bytes.fromhex("ffd8ff")):
            mime = "image/jpeg"
        elif (
            suffix in (".txt", ".json")
            and len(data) <= 131072
            and CONFIRMATION.search(data.decode("utf-8", errors="replace"))
        ):
            mime = "text/plain"
        else:
            continue
        fingerprint = hashlib.sha256(data).hexdigest()
        if expected is None or fingerprint == expected:
            return fingerprint, mime, data if mime.startswith("image/") else None
    return None
