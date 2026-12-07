"""The C language standards of GNU cpp 11 (``-std=``): what each one changes in the preprocessor.

    info = standard("gnu99")      # -> Std(name="gnu99", gnu=True, ...)
    info = standard("c23")        # -> None (not a standard GCC 11 knows)

``Std.lex`` holds the lexer options (cpplib's ``lang_defaults`` table of GCC 11, checked against
``cpp -E -std=...``); the predefined macros of each standard come from the target profile
(``profile.json`` ``std_predefined``, written by make_target from ``cpp -dM -std=...``), except in the
minimal profile, which uses :data:`MINIMAL_VERSION`.
"""
from __future__ import annotations

from typing import NamedTuple

from .lexer import LexOptions

DEFAULT = "c17"

# -std= spelling -> canonical name (the names GCC 11 accepts for C).
ALIASES = {
    "c89": "c89", "c90": "c89", "ansi": "c89", "iso9899:1990": "c89",
    "iso9899:199409": "c94",
    "c99": "c99", "c9x": "c99", "iso9899:1999": "c99", "iso9899:199x": "c99",
    "c11": "c11", "c1x": "c11", "iso9899:2011": "c11",
    "c17": "c17", "c18": "c17", "iso9899:2017": "c17", "iso9899:2018": "c17",
    "c2x": "c2x",
    "gnu89": "gnu89", "gnu90": "gnu89",
    "gnu99": "gnu99", "gnu9x": "gnu99",
    "gnu11": "gnu11", "gnu1x": "gnu11",
    "gnu17": "gnu17", "gnu18": "gnu17",
    "gnu2x": "gnu2x",
}
CANONICAL = ("c89", "c94", "c99", "c11", "c17", "c2x", "gnu89", "gnu99", "gnu11", "gnu17", "gnu2x")

# __STDC_VERSION__ (None: not defined) - used by the minimal profile only.
MINIMAL_VERSION = {"c89": None, "c94": "199409L", "c99": "199901L", "c11": "201112L", "c17": "201710L",
                   "c2x": "202000L", "gnu89": None, "gnu99": "199901L", "gnu11": "201112L", "gnu17": "201710L",
                   "gnu2x": "202000L"}


class Std(NamedTuple):
    name: str             # canonical name (c89 ... gnu2x)
    gnu: bool             # a GNU dialect (gnu89 ...): no trigraphs, GNU ", ## __VA_ARGS__", no __STRICT_ANSI__
    c99: bool             # C99 or later (variadic macros, long long, empty macro arguments are standard)
    c11_ids: bool         # C11 identifier characters (C11 and later; C99 has its own Annex D)
    c2x: bool             # C2X (binary constants are standard)
    va_opt: bool          # __VA_OPT__ and an omitted "..." argument without a pedantic warning (GNU modes)
    lex: LexOptions

    def lexer(self, pedantic=False):
        """The lexer options; -pedantic narrows C99's identifier characters to C99 Annex D."""
        if not self.lex.xid or self.c11_ids:
            return self.lex
        if pedantic:
            return self.lex._replace(id_ranges="c99", id_start="c99")
        return self.lex._replace(id_start="c99")


def _make(name):
    gnu = name.startswith("gnu")
    year = name[3:] if gnu else name[1:]
    c99 = year not in ("89", "94")
    c11 = year in ("11", "17", "2x")
    return Std(
        name=name, gnu=gnu, c99=c99, c11_ids=c11, c2x=year == "2x", va_opt=gnu,
        lex=LexOptions(
            trigraphs=not gnu,
            c90_comments=name in ("c89", "c94"),
            track_cxx_comments=name in ("c89", "c94", "gnu89"),
            digraphs=name != "c89",
            xnum=c99 or gnu,
            xid=c99,
            uliterals=c11 or (gnu and c99),
            u8char=year == "2x",
            raw=gnu and c99))


_TABLE = {name: _make(name) for name in CANONICAL}


def standard(spelling):
    """The :class:`Std` of a ``-std=`` value (``None`` if GCC 11 has no such C standard)."""
    if spelling is None:
        spelling = DEFAULT
    name = ALIASES.get(str(spelling).strip().lower().removeprefix("-std=").removeprefix("--std="))
    return _TABLE.get(name) if name is not None else None
