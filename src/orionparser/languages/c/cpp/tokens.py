"""Preprocessing tokens and macro-expansion records of the C preprocessor."""
from __future__ import annotations

import re

# Token kinds.
IDENT = "ident"
NUMBER = "number"
CHAR = "char"
STRING = "string"
PUNCT = "punct"
OTHER = "other"
HEADER = "header"      # header-name (only produced for #include / __has_include)
PARAM = "param"        # macro parameter inside a replacement list (internal)
PADDING = "padding"    # cpplib-style padding (internal; never in Result.tokens)
EOF = "eof"            # end of argument / directive / input (internal)

# Token flags (cpplib names).
PREV_WHITE = 1     # white space (or a comment) before the token
BOL = 2            # first token of a logical source line
NO_EXPAND = 4      # "painted blue": names a macro that must never expand again
PASTE_LEFT = 8     # left operand of ## in a replacement list
STRINGIFY = 16     # parameter preceded by # in a replacement list
DIGRAPH = 32       # spelled as a digraph (<: :> <% %> %: %:%:)
VIA_ARG = 64       # the last macro substitution that placed the token was an argument substitution
                   # (Clang's isMacroArgExpansion of the token's location)
PASTED = 128       # made by ## (its place is that of the left operand; Clang spells it in <scratch space>)
SYNTH = 256        # made by the preprocessor, not spelled anywhere: the string of # (stringizing) and the
                   # result of a built-in macro (__LINE__, __FILE__, __COUNTER__, __has_include(...), ...);
                   # its place is the # parameter / the built-in macro name (Clang: <scratch space>)
RAW_UCN = 512      # an identifier made by ## whose spelling has a UCN, in the strict (Clang) analysis: Clang
                   # re-lexes the pasted text in raw mode, the UCN is not expanded, so the identifier is its
                   # spelling (`caf\u00e9`), not `café` — no macro, kept apart by the C lexer (audit7 R10)
PRAGMA_LATER = 1024  # a `_Pragma` met while a macro argument is pre-expanded, in the strict (Clang) analysis:
                   # its syntax is checked, then it waits for the final rescan (Preprocessor::Handle_Pragma
                   # with InMacroArgPreExpansion: TokenCollector::revert; audit9 D10)

# Digraph spelling -> canonical punctuator.
DIGRAPHS = {"<:": "[", ":>": "]", "<%": "{", "%>": "}", "%:": "#", "%:%:": "##"}


class SourceRef:
    """One inclusion of one file (a node of the include tree).

    ``sysp``: 0 user file, 1 system header (``#pragma GCC system_header``), 2 C system header
    (line-marker flags ``3 4``), -1 the ``<built-in>`` pseudo file.
    ``path`` is the native path, ``spelled`` the name GNU cpp would print (it depends on
    ``path_style``), ``presumed``/``delta`` follow ``#line``.  ``parent`` is the includer
    (``None`` for the main file and the predefined pseudo files) and ``include_line`` the line of
    the ``#include`` in the parent.
    """
    __slots__ = ("path", "spelled", "sysp", "parent", "include_line", "presumed", "delta", "depth", "dir",
                 "host", "__weakref__")

    def __init__(self, path, spelled, sysp=0, parent=None, include_line=0, dir=None, host=None):
        self.path = path
        self.spelled = spelled
        self.sysp = sysp
        self.parent = parent
        self.include_line = include_line
        self.presumed = spelled
        self.delta = 0
        self.depth = parent.depth + 1 if parent is not None else 0
        self.dir = dir
        self.host = host

    @property
    def include_stack(self):
        """((path, line), ...) from the main file down to this file's #include."""
        out = []
        node = self
        while node.parent is not None:
            out.append((node.parent.path, node.include_line))
            node = node.parent
        return tuple(reversed(out))

    def __repr__(self):
        return "SourceRef(%r)" % self.path


class Expansion:
    """One macro expansion a token went through.

    ``macro`` is the macro name; ``call_file/line/col`` is where the name token of that invocation is
    spelled; ``from_arg`` tells whether the token came from an argument of the invocation (True) or
    from the replacement list (False); ``def_file``/``def_line`` locate the ``#define`` (None for
    built-in macros such as ``__LINE__``).
    """
    __slots__ = ("macro", "call_ref", "call_line", "call_col", "from_arg", "def_file", "def_line", "inv",
                 "_end", "outer")

    def __init__(self, macro, call_ref, call_line, call_col, from_arg, def_file, def_line, inv=None):
        self.macro = macro
        self.call_ref = call_ref
        self.call_line = call_line
        self.call_col = call_col
        self.from_arg = from_arg
        self.def_file = def_file
        self.def_line = def_line
        self.inv = inv if inv is not None else self    # shared by the body and argument records of one call
        self._end = None
        self.outer = None      # the body record of a function-like call: the expansions of its name token

    @property
    def end(self):
        """(ref, line, col) of the last character of the invocation: the closing parenthesis of a
        function-like call, the last character of the name of an object-like one."""
        own = self.inv._end
        if own is not None:
            return own
        return self.call_ref, self.call_line, self.call_col + len(self.macro) - 1

    @property
    def end_file(self):
        ref = self.end[0]
        return ref.path if ref is not None else None

    @property
    def call_file(self):
        return self.call_ref.path if self.call_ref is not None else None

    def __repr__(self):
        return "Expansion(%s%s @%s:%d:%d)" % (self.macro, " arg" if self.from_arg else "", self.call_file,
                                             self.call_line, self.call_col)


_NO_EXPANSION = ()


class Token:
    r"""A preprocessing token.

    ``text``/``kind``; ``file``/``line``/``col`` = where its characters are spelled (physical line and
    1-based column, after undoing line splices and trigraphs).  ``expansion`` lists the macro
    expansions that produced it, outermost first.

    ``text`` is what ``cpp -E`` prints: for an identifier with UCNs or UTF-8 letters every non-ASCII
    character is written ``\UXXXXXXXX`` (GNU cpp 11), the same for ``caf\u00e9`` and ``café``, so that
    equal identifiers have equal ``text``.  ``spelling`` is the token as written in the source
    (``caf\u00e9``); ``name`` the identifier as UTF-8 text (``café``; None for other kinds).
    """
    __slots__ = ("text", "kind", "ref", "line", "col", "flags", "expansion", "src", "arg", "off", "sp")

    def __init__(self, text, kind, ref, line, col, flags=0, expansion=_NO_EXPANSION):
        self.text = text
        self.kind = kind
        self.ref = ref
        self.line = line
        self.col = col
        self.flags = flags
        self.expansion = expansion
        self.src = None        # padding: the token whose white space it stands for
        self.arg = -1          # PARAM: parameter index
        self.off = -1          # offset in the logical text of its file (lexer tokens)
        self.sp = None         # spelling as written, when it differs from ``text`` (UCNs, UTF-8)

    @property
    def spelling(self):
        return self.sp if self.sp is not None else self.text

    @property
    def name(self):
        if self.kind != IDENT:
            return None
        text = self.text
        if "\\" not in text:
            return text
        return re.sub(r"\\U([0-9a-f]{8})", lambda m: chr(int(m.group(1), 16)), text)

    @property
    def file(self):
        return self.ref.path if self.ref is not None else None

    @property
    def in_system_header(self):
        return bool(self.ref is not None and self.ref.sysp > 0)

    @property
    def include_stack(self):
        return self.ref.include_stack if self.ref is not None else ()

    @property
    def prev_white(self):
        return bool(self.flags & PREV_WHITE)

    @property
    def canon(self):
        """Spelling with digraphs replaced by the punctuator they stand for."""
        return DIGRAPHS.get(self.text, self.text) if self.flags & DIGRAPH else self.text

    def copy(self, flags=None, expansion=None):
        t = Token(self.text, self.kind, self.ref, self.line, self.col,
                  self.flags if flags is None else flags,
                  self.expansion if expansion is None else expansion)
        t.arg = self.arg
        t.sp = self.sp
        return t

    def __repr__(self):
        if self.kind == PADDING:
            return "<pad %r>" % (self.src.text if self.src is not None else None)
        return "Token(%r, %s, %s:%d:%d)" % (self.text, self.kind, self.file, self.line, self.col)


def padding(source):
    t = Token("", PADDING, None, 0, 0)
    t.src = source
    return t


AVOID_PASTE = padding(None)      # the padding cpplib returns when a macro context ends
