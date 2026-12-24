"""Source reading: UTF-8 first, chardet for what is not UTF-8."""

from __future__ import annotations

import codecs
from pathlib import Path

# The ASCII bytes of a source text, and the ISO-2022 designation ``ESC $ B``.
_ASCII_PROBE = bytes((9, 10, 13, *range(32, 127))) + b"\x1b$B"


def _keeps_ascii(encoding: str) -> bool:
    """Whether *encoding* reads ASCII bytes as those same characters (UTF-16 / UTF-32 excepted)."""
    try:
        if codecs.lookup(encoding).name.startswith(("utf-16", "utf-32")):
            return True
        return _ASCII_PROBE.decode(encoding) == _ASCII_PROBE.decode("ascii")
    except (UnicodeDecodeError, LookupError):
        return False


def read_file(path: Path, *, prefer_utf8: bool = False) -> str:
    """Read a source file.

    Bytes that are valid UTF-8 (ASCII included) are read as UTF-8, a leading BOM removed: an estimate
    must not change such a source (chardet reads some ASCII text as UTF-7, HZ-GB-2312, ISO-2022 or, by a
    charset declaration inside the text, EBCDIC).  Only other bytes go to chardet, and an estimate that
    would read ASCII bytes as other characters is not used.

    *prefer_utf8* asked for this order before it became the only one; it is kept for the callers.
    """
    raw = path.read_bytes()
    if not raw:
        return ""

    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass

    try:
        import chardet

        detected = chardet.detect(raw)
        encoding = detected.get("encoding") or "utf-8"
    except ImportError:
        encoding = "utf-8"

    if not _keeps_ascii(encoding):
        encoding = "utf-8"

    try:
        return raw.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return raw.decode("utf-8", errors="replace")
