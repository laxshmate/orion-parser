"""Reading a Python file as CPython does (PEP 263; audit L9).

``decode_source(data)`` → ``(text, encoding, error)``:

* a UTF-8 BOM means UTF-8; a coding declaration that names another encoding is an error
  ("encoding problem: utf-8");
* otherwise a coding declaration (``# -*- coding: latin-1 -*-``, ``# vim: set fileencoding=…``: the
  regular expression of PEP 263) on line 1, or on line 2 when line 1 is blank or a comment, names
  the encoding; an encoding Python does not know is an error ("unknown encoding: …");
* otherwise UTF-8.
Bytes the encoding cannot decode are an error too.  On an error the text is still returned (decoded
with replacement characters) so that the parser can go on; ``error`` says what CPython reports.

``read_source(path)`` reads a file this way.  ``core/encoding.read_file`` (chardet), which the other
languages use, is not involved.
"""
from __future__ import annotations

import codecs
import re
from pathlib import Path

COOKIE = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")
BLANK = re.compile(rb"^[ \t\f]*(?:[#\r\n]|$)")
BOM = b"\xef\xbb\xbf"


def _normal(name):
    """CPython's ``get_normal_name``: utf-8 and latin-1 spellings folded."""
    enc = name[:12].lower().replace("_", "-")
    if enc == "utf-8" or enc.startswith("utf-8-"):
        return "utf-8"
    if enc in ("latin-1", "iso-8859-1", "iso-latin-1") or enc.startswith(("latin-1-", "iso-8859-1-", "iso-latin-1-")):
        return "iso-8859-1"
    return name


def _cookie(line):
    match = COOKIE.match(line)
    if not match:
        return None
    try:
        return _normal(match.group(1).decode("ascii"))
    except UnicodeDecodeError:
        return None


def decode_source(data):
    error = None
    bom = data.startswith(BOM)
    body = data[len(BOM):] if bom else data
    lines = body.split(b"\n", 2)
    encoding = _cookie(lines[0]) if lines else None
    if encoding is None and len(lines) > 1 and BLANK.match(lines[0]):
        encoding = _cookie(lines[1])
    if encoding is not None:
        try:
            codec = codecs.lookup(encoding)
        except LookupError:
            error = f"unknown encoding: {encoding}"
            encoding = "utf-8"
        else:
            if bom and codec.name != "utf-8":
                error = "encoding problem: utf-8"
                encoding = "utf-8"
    elif bom or encoding is None:
        encoding = "utf-8"
    try:
        text = body.decode(encoding)
    except UnicodeDecodeError as decode_error:
        if error is None:
            error = f"(unicode error) '{encoding}' codec can't decode byte at position {decode_error.start}"
        text = body.decode(encoding, errors="replace")
    return text, encoding, error


def read_source(path):
    """(text, encoding, error) of a Python file read with CPython's rules."""
    return decode_source(Path(path).read_bytes())
