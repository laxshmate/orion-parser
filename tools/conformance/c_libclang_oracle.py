"""Second Clang oracle: libclang (the syntactic form of the AST, with the expressions inside types).

Clang's ``-ast-dump=json`` (c_clang_oracle) shows the *semantic* form of an initializer list and no
expression written inside a type (an array length of a declarator, a cast, ``sizeof(T[n])``, …).
libclang walks the syntactic form and the TypeLocs, so it has both.  This module gives, for the
functions defined in the main file, the cursor tree with the place of every cursor in the terms of
the JSON oracle (c_clang_oracle._place): expansion line/col, spelling file/line/col, macro argument.

libclang does not hand out the spelling location of a token written in a ``#define``
(``clang_getSpellingLocation`` is ``getFileLoc``) nor ``isMacroArgExpansion``; both are recovered
exactly from what it does expose (the C sources of CIndex, LLVM 18):

* spelling: ``clang_tokenize`` lexes from ``getDecomposedSpellingLoc(begin)``; the first token it
  returns for the range [L, L] is the token at the spelling location of L, with a file location;
* argument: ``clang_getTokenExtent`` of a token made at the raw location L ends at a macro location
  only if ``SourceManager::isMacroArgExpansion(L)`` (``translateSourceRange`` replaces any other macro
  end by its expansion range).  This is the flag the JSON writes as ``isMacroArgExpansion``.

Requires the Python bindings ``libclang`` (pip ``libclang==18.1.1``) and the dll of the same LLVM as
the clang on PATH (default ``C:/Program Files/LLVM/bin/libclang.dll``, or ``ORION_LIBCLANG``).
Without them :func:`load` raises :class:`OracleMissing` — a check that needs this oracle fails with
that message; it is never skipped.
"""
from __future__ import annotations

import ctypes
import os

DEFAULT_LIBRARY = r"C:/Program Files/LLVM/bin/libclang.dll"
MACRO_BIT = 0x80000000


class OracleMissing(RuntimeError):
    """libclang (bindings or dll) is not available: the oracle is missing."""


_cindex = None


def load():
    """The ``clang.cindex`` module bound to the LLVM dll; raises OracleMissing."""
    global _cindex
    if _cindex is not None:
        return _cindex
    library = os.environ.get("ORION_LIBCLANG", DEFAULT_LIBRARY)
    try:
        from clang import cindex
    except ImportError as error:
        raise OracleMissing(f"libclang の正解役が無い: Python バインディング clang.cindex を読めない ({error}); "
                            "pip install libclang==18.1.1") from error
    if not os.path.exists(library):
        raise OracleMissing(f"libclang の正解役が無い: {library} が無い (ORION_LIBCLANG で指定)")
    try:
        if not cindex.Config.loaded:
            cindex.Config.set_library_file(library)
        cindex.Index.create()
    except Exception as error:      # wrong architecture, missing dependency …
        raise OracleMissing(f"libclang の正解役が無い: {library} を読み込めない ({error})") from error
    lib = cindex.conf.lib
    lib.clang_Cursor_getVarDeclInitializer.argtypes = [cindex.Cursor]
    lib.clang_Cursor_getVarDeclInitializer.restype = cindex.Cursor
    _cindex = cindex
    return cindex


def version():
    cindex = load()
    return cindex.conf.lib.clang_getClangVersion().decode() if hasattr(cindex.conf.lib, "clang_getClangVersion") \
        else "?"


def parse(path, args):
    """(translation unit, [error messages]) of ``path`` parsed with the command-line ``args``."""
    cindex = load()
    index = cindex.Index.create()
    tu = index.parse(path, args=list(args), options=0)
    errors = [str(d) for d in tu.diagnostics if d.severity >= cindex.Diagnostic.Error]
    return tu, errors


class Tree:
    """The cursors of one function definition, with places (see the module docstring)."""

    __slots__ = ("tu", "cindex", "_spell", "_args")

    def __init__(self, tu):
        self.tu = tu
        self.cindex = load()
        self._spell = {}
        self._args = {}

    # -- locations ---------------------------------------------------------------------------------
    def _file_location(self, location):
        """(file, line, column, offset): the column in characters (libclang counts UTF-8 bytes, Orion characters:
        spec §12.3), the offset in bytes."""
        from c_clang_oracle import char_column
        f, line, col, offset = location._get_instantiation()
        name = f.name if f is not None else None
        return name, line, char_column(name, line, col), offset

    def spelling(self, location):
        """(file, line, col, offset, token text) of the spelling of a location (any kind)."""
        raw = location.int_data
        found = self._spell.get(raw)
        if found is not None:
            return found
        if not raw & MACRO_BIT:
            name, line, col, offset = self._file_location(location)
            text = None
        else:
            cindex = self.cindex
            rng = cindex.conf.lib.clang_getRange(location, location)
            tokens = list(cindex.TokenGroup.get_tokens(self.tu, rng))
            if not tokens:
                found = ("<scratch space>", None, None, None, None)
                self._spell[raw] = found
                return found
            name, line, col, offset = self._file_location(tokens[0].location)
            text = tokens[0].spelling
            if name is None:
                name = "<scratch space>"
        found = (name, line, col, offset, text)
        self._spell[raw] = found
        return found

    def is_macro_arg(self, raw):
        """SourceManager::isMacroArgExpansion of a raw location: ``clang_getTokenExtent`` of a token made at
        that location ends at a macro location only for a macro-argument expansion (translateSourceRange)."""
        found = self._args.get(raw)
        if found is None:
            cindex = self.cindex
            token = cindex.Token()
            token.int_data[0] = 0
            token.int_data[1] = raw
            token.int_data[2] = 0
            token.int_data[3] = 0
            token.ptr_data = None
            extent = cindex.conf.lib.clang_getTokenExtent(self.tu, token)
            found = self._args[raw] = bool(extent.end.int_data & MACRO_BIT)
        return found

    def expansion(self, location):
        name, line, col, _ = self._file_location(location)
        return name, line, col


class Node:
    """One cursor: kind, children and (on demand) the raw locations of its extent and its place."""

    __slots__ = ("cursor", "kind", "children", "_extent", "hash", "parent", "place")

    def __init__(self, cursor, kind, parent, h=None):
        self.cursor = cursor
        self.kind = kind
        self.children = []
        self._extent = None
        self.hash = h
        self.parent = parent
        self.place = None

    @property
    def begin(self):
        if self._extent is None:
            self._extent = self.cursor.extent
        return self._extent.start

    @property
    def end(self):
        if self._extent is None:
            self._extent = self.cursor.extent
        return self._extent.end


def function_trees(tu, main_file):
    """[(name, root Node)] of the function definitions whose location is in ``main_file`` (normcase'd
    absolute path), in order; every cursor is visited once (a cursor met again, as the VLA bound of
    ``sizeof(int[n])`` is, through the TypeLoc and through the expression's children, is dropped)."""
    cindex = load()
    out = []
    for cursor in tu.cursor.get_children():
        if cursor.kind != cindex.CursorKind.FUNCTION_DECL or not cursor.is_definition():
            continue
        location = cursor.location
        if location.file is None or os.path.normcase(os.path.abspath(location.file.name)) != main_file:
            continue
        root = _tree(cursor)
        out.append((cursor.spelling, root))
    return out


def place(tree, node):
    """(expansion line, col, spelling file, line, col, argument?, from a macro?) of the first token of a
    cursor, as c_clang_oracle._place gives it for a JSON location (see the module docstring)."""
    if node.place is not None:
        return node.place
    location = node.begin if node.kind not in _NAME_LOCATED else node.cursor.location
    raw = location.int_data
    _, eline, ecol = tree.expansion(location)
    if not raw & MACRO_BIT:
        name, line, col, _, _ = tree.spelling(location)
        node.place = (eline, ecol, name, line, col, False, False)
        return node.place
    sname, sline, scol, _, _ = tree.spelling(location)
    node.place = (eline, ecol, sname, sline, scol, tree.is_macro_arg(raw), True)
    return node.place


# cursors placed at their name (Clang's ``loc`` of a declaration), not at the first token
_NAME_LOCATED = {"VAR_DECL", "PARM_DECL", "FIELD_DECL", "ENUM_CONSTANT_DECL", "FUNCTION_DECL", "TYPEDEF_DECL",
                 "MEMBER_REF", "LABEL_REF"}


def next_token(tree, location):
    """The text of the first token at or after a location (the end of an extent is one past its last
    token), in the buffer its spelling is in."""
    cindex = tree.cindex
    rng = cindex.conf.lib.clang_getRange(location, location)
    tokens = list(cindex.TokenGroup.get_tokens(tree.tu, rng))
    return tokens[0].spelling if tokens else None


def token_text(tree, location):
    return tree.spelling(location)[4] if location.int_data & MACRO_BIT else next_token(tree, location)


def var_initializer_hash(node):
    """The hash of the initializer cursor of a VAR_DECL, or None."""
    cindex = load()
    init = cindex.conf.lib.clang_Cursor_getVarDeclInitializer(node.cursor)
    if init is None or init.kind.is_invalid():
        return None
    return identity(init)


def field_bit_width(node):
    return node.cursor.get_bitfield_width() if node.cursor.is_bitfield() else -1


# -- calls and branch counts in the syntactic form (check_c_graph / check_c_cases) ------------------------------------
COUNTED = {"IF_STMT": "if", "SWITCH_STMT": "switch", "CASE_STMT": "case", "DEFAULT_STMT": "default",
           "FOR_STMT": "for", "WHILE_STMT": "while", "DO_STMT": "do"}


def presumed(location):
    """(file, line, col) of a location through the line markers of a .i (clang_getPresumedLocation)."""
    cindex = load()
    lib = cindex.conf.lib
    if not getattr(lib.clang_getPresumedLocation, "_orion", False):
        lib.clang_getPresumedLocation.argtypes = [cindex.SourceLocation, ctypes.POINTER(cindex._CXString),
                                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        lib.clang_getPresumedLocation.restype = None
        lib.clang_getPresumedLocation._orion = True
    name, line, col = cindex._CXString(), ctypes.c_uint(), ctypes.c_uint()
    lib.clang_getPresumedLocation(location, ctypes.byref(name), ctypes.byref(line), ctypes.byref(col))
    return cindex._CXString.from_result(name), line.value, col.value


def _callee(node):
    """The FunctionDecl name a CALL_EXPR calls directly (through parentheses and implicit casts), or None."""
    callee = node.children[0] if node.children else None
    while callee is not None and callee.kind in ("UNEXPOSED_EXPR", "PAREN_EXPR") and callee.children:
        callee = callee.children[0]
    if callee is None or callee.kind != "DECL_REF_EXPR":
        return None
    target = callee.cursor.referenced
    if target is None or target.kind.name != "FUNCTION_DECL":
        return None
    return target.spelling


def syntactic_facts(path, main, extra_flags=(), constants=None):
    """[{name, calls, counts}] of the functions defined in ``main`` (the origin file named by the line markers of
    the .i ``path``): the direct calls in preorder and the if / switch / case / default / for / while / do, read from
    libclang's cursors — the syntactic form, with the expressions written inside types.

    ``constants``: a list that receives the integer constants clang computed for the declarations of ``main``
    (see constant_facts)."""
    from c_clang_oracle import CLANG_FLAGS, norm_path
    flags = [f for f in CLANG_FLAGS if f not in ("-fsyntax-only", "-Xclang", "-ast-dump=json")]
    tu, errors = parse(str(path), [*flags, *extra_flags])
    if errors:
        raise ValueError("libclang が受理しない: " + errors[0])
    cindex = load()
    wanted = norm_path(main)
    out = []
    seen = set()
    for cursor in tu.cursor.get_children():
        name, _, _ = presumed(cursor.location)
        if norm_path(name) != wanted:
            continue
        if cursor.kind != cindex.CursorKind.FUNCTION_DECL or not cursor.is_definition():
            if constants is not None:
                constant_facts(_tree(cursor), constants, seen, wanted)
            continue
        root = _tree(cursor)
        if constants is not None:
            constant_facts(root, constants, seen, wanted)
        calls, counts = [], dict.fromkeys(COUNTED.values(), 0)
        stack = [root]
        while stack:
            node = stack.pop()
            if node.kind in COUNTED:
                counts[COUNTED[node.kind]] += 1
            elif node.kind == "CALL_EXPR":
                callee = _callee(node)
                if callee is not None:
                    calls.append(callee)
            stack.extend(reversed(node.children))
        out.append({"name": cursor.spelling, "calls": calls, "counts": counts})
    del tu
    return out


_ARRAY_KINDS = {"CONSTANTARRAY", "INCOMPLETEARRAY", "VARIABLEARRAY", "DEPENDENTSIZEDARRAY"}


def enumerator_value(cursor):
    """The value of an enumerator cursor.  libclang's clang_getEnumConstantDeclValue sign-extends the APSInt of an
    enumeration whose underlying type is _Bool (one bit): `enum B : _Bool { BF, BT }` gives BT -1, where clang's
    own value is 1 (its JSON AST folds `X = BT` to true, `_Static_assert(BT == 1, "")` holds) — read it unsigned."""
    value = cursor.enum_value
    try:
        underlying = cursor.semantic_parent.enum_type.get_canonical().kind.name
    except (AttributeError, ValueError):
        underlying = None
    return value & 1 if underlying == "BOOL" and isinstance(value, int) else value


def array_lengths(ctype):
    """Lengths of the leading array derivations of a libclang type: int, None (``[]``) or "?" (variable)."""
    out = []
    while True:
        try:
            kind = ctype.kind.name
        except ValueError:          # a kind the Python bindings of libclang 18.1.1 do not name (32: Int128): no array
            break
        if kind not in _ARRAY_KINDS:
            break
        out.append(ctype.get_array_size() if kind == "CONSTANTARRAY" else None if kind == "INCOMPLETEARRAY" else "?")
        ctype = ctype.element_type
    return out


def evaluate(cursor):
    """clang_Cursor_Evaluate of an expression cursor: int, or None."""
    cindex = load()
    lib = cindex.conf.lib
    if not getattr(lib.clang_Cursor_Evaluate, "_orion", False):
        lib.clang_Cursor_Evaluate.argtypes = [cindex.Cursor]
        lib.clang_Cursor_Evaluate.restype = ctypes.c_void_p
        for name, res in (("clang_EvalResult_getKind", ctypes.c_int), ("clang_EvalResult_isUnsignedInt", ctypes.c_uint),
                          ("clang_EvalResult_getAsUnsigned", ctypes.c_ulonglong),
                          ("clang_EvalResult_getAsLongLong", ctypes.c_longlong),
                          ("clang_EvalResult_dispose", None)):
            getattr(lib, name).argtypes = [ctypes.c_void_p]
            getattr(lib, name).restype = res
        lib.clang_Cursor_Evaluate._orion = True
    result = lib.clang_Cursor_Evaluate(cursor)
    if not result:
        return None
    try:
        if lib.clang_EvalResult_getKind(result) != 1:          # CXEval_Int
            return None
        if lib.clang_EvalResult_isUnsignedInt(result):
            return lib.clang_EvalResult_getAsUnsigned(result)
        return lib.clang_EvalResult_getAsLongLong(result)
    finally:
        lib.clang_EvalResult_dispose(result)


def _written(node):
    """The expression as written below implicit wrappers (ConstantExpr, implicit casts: same extent)."""
    while node.kind == "UNEXPOSED_EXPR" and len(node.children) == 1 \
            and node.children[0].begin.int_data == node.begin.int_data \
            and node.children[0].end.int_data == node.end.int_data:
        node = node.children[0]
    return node


def constant_facts(root, out, seen=None, main=None):
    """Append (category, line, name, value) for the integer constants clang computed below ``root``:
    ("array", line, name, [lengths]) of a variable definition / field / typedef with array type,
    ("enumerator", line, name, value), ("case", line, "", value [, last]), ("bit-width", line, name, width),
    ("static-assert", line, "", value of the condition).  Lines are presumed lines (the original file)."""
    seen = set() if seen is None else seen
    stack = [root]
    while stack:
        node = stack.pop()
        kind = node.kind
        cursor = node.cursor
        if kind in ("VAR_DECL", "FIELD_DECL", "TYPEDEF_DECL", "ENUM_CONSTANT_DECL", "CASE_STMT", "STATIC_ASSERT"):
            key = identity(cursor)
            if key in seen:                 # a declaration met again (an enum defined inside a typedef …)
                continue
            seen.add(key)
            if main is not None:
                from c_clang_oracle import norm_path
                if norm_path(presumed(cursor.location)[0]) != main:
                    stack.extend(node.children)     # declared in an included file (inside a function)
                    continue
        if kind in ("VAR_DECL", "FIELD_DECL", "TYPEDEF_DECL"):
            ctype = cursor.underlying_typedef_type if kind == "TYPEDEF_DECL" else cursor.type
            lengths = array_lengths(ctype)
            # a variable: its definitions, tentative ones included (any declaration without extern; libclang's
            # is_definition() is false for the second declarator of `char a[16], b[16];`)
            if lengths and (kind != "VAR_DECL" or cursor.storage_class.name != "EXTERN"):
                out.append(("array", presumed(cursor.location)[1], cursor.spelling, lengths))
            if kind == "FIELD_DECL" and cursor.is_bitfield():
                out.append(("bit-width", presumed(cursor.location)[1], cursor.spelling, cursor.get_bitfield_width()))
        elif kind == "ENUM_CONSTANT_DECL":
            out.append(("enumerator", presumed(cursor.location)[1], cursor.spelling, enumerator_value(cursor)))
        elif kind == "CASE_STMT":
            values = [evaluate(_written(c).cursor) for c in node.children[:-1]]
            out.append(("case", presumed(cursor.location)[1], "", values))
        elif kind == "STATIC_ASSERT":
            out.append(("static-assert", presumed(cursor.location)[1], "",
                        evaluate(_written(node.children[0]).cursor) if node.children else None))
        stack.extend(node.children)


def identity(cursor):
    """What makes a cursor itself: the Stmt* of a statement / expression, the Decl* of a declaration, the referenced
    Decl* and the location of a reference (CXCursor.data; clang_hashCursor is a 32-bit hash of these and collides
    in a large unit)."""
    kind = cursor.kind
    if kind.is_expression() or kind.is_statement():
        return (cursor._kind_id, cursor.data[1])
    return (cursor._kind_id, cursor.data[0], cursor.data[1])


def _tree(cursor):
    """The Node tree of one cursor, each cursor once (a cursor met again, as the VLA bound of ``sizeof(int[n])``
    is, through the TypeLoc and through the expression's children, is dropped)."""
    seen = set()
    root = Node(cursor, cursor.kind.name, None, identity(cursor))
    stack = [root]
    while stack:
        node = stack.pop()
        for child in node.cursor.get_children():
            h = identity(child)
            if h in seen:
                continue
            seen.add(h)
            node.children.append(Node(child, child.kind.name, node, h))
        stack.extend(reversed(node.children))
    return root
