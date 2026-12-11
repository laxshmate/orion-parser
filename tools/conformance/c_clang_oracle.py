"""Extract per-function ground truth (calls, branch counts) from Clang's AST.

Usage:
    python tools/conformance/c_clang_oracle.py file.i --main <origin file path> -o out.json

The input is a preprocessed translation unit (.i).  Clang runs on it with
``-Xclang -ast-dump=json``; the JSON is *streamed*: only one top-level
declaration is held in memory at a time (a 250k-line SQLite amalgamation
yields several GB of JSON).

Presumed lines are NOT decoded from Clang's delta-compressed ``loc`` objects
(the ``presumedLine``/``presumedFile`` omission rules are ambiguous).  Instead
the line markers of the .i are parsed here, which gives an exact
actual-line -> (presumed file, presumed line) map.  Only the *actual* line is
taken from the JSON, whose delta rule (omitted == same as the previous loc) is
unambiguous.  Where the JSON does carry ``presumedLine`` the two are
cross-checked and mismatches are counted in ``stats.presumed_mismatch``.
"""
import argparse
import array
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import time


def _loads(text):
    """json.loads of one top-level declaration of clang's AST dump; a deeply nested one (a sum of thousands of
    terms) through the pure-Python decoder with a large stack (graph.py_deep.loads_deep), not a RecursionError."""
    try:
        return json.loads(text)
    except RecursionError:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
        from orionparser.graph.py_deep import loads_deep
        return loads_deep(text.decode("utf-8") if isinstance(text, bytes) else text)

# ORION_CLANG_TARGET: the target triple of the oracle (fetch_c_corpus.py derive sets it from the manifest, e.g.
# x86_64-linux-musl / arm-linux-musleabi for the built-in targets); the default is the glibc corpus.
CLANG_TARGET = os.environ.get("ORION_CLANG_TARGET") or "x86_64-linux-gnu"
# -fgnu-keywords: Orion's graph analysis (GNU mode) reads `asm` and `typeof` as GCC's keywords, as Clang does with
# this flag (-std=c17 alone keeps them identifiers); spec §12.1.2.  `__asm__` & co. are keywords either way.
CLANG_FLAGS = ["--target=" + CLANG_TARGET, "-std=c17", "-fgnu-keywords", "-x", "cpp-output",
               "-fsyntax-only", "-w", "-Xclang", "-ast-dump=json"]
# Second ("lenient") tier, used only for files the strict flags reject.  -ffreestanding stops the
# hosted checks on main (return type, parameter types); the rest turn diagnostics that Clang 16+
# raised from warnings to errors (C89 implicit int / implicit function declarations, ...) back
# into warnings, which -w hides.  The AST of such a file is complete (no error recovery).
LENIENT_FLAGS = ["-ffreestanding", "-Wno-error=implicit-int", "-Wno-error=implicit-function-declaration",
                 "-Wno-error=return-type", "-Wno-error=int-conversion", "-Wno-error=incompatible-pointer-types"]
COUNTED = {"IfStmt": "if", "SwitchStmt": "switch", "CaseStmt": "case",
           "DefaultStmt": "default", "ForStmt": "for", "WhileStmt": "while",
           "DoStmt": "do"}
MARKER = re.compile(rb'^#\s*(?:line\s+)?(\d+)\s+"((?:[^"\\]|\\.)*)"')
DIAG = re.compile(r"^(.+?):(\d+):(\d+): (fatal error|error): (.*)$")
LINE_RE = re.compile(rb'^\s*"line": (\d+)')


def norm_path(p):
    """Normalize a path to the /mnt/c/... posix spelling used by line markers."""
    p = p.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    if m:
        p = "/mnt/" + m.group(1).lower() + "/" + m.group(2)
    return posixpath.normpath(p)


class LineMap:
    """actual line (1-based) -> (presumed file, presumed line) from # markers."""

    def __init__(self, path):
        self.files = [""]
        index = {"": 0}
        file_of = array.array("i", [0])   # index 0 unused
        line_of = array.array("i", [0])
        cur_file, cur_line = 0, 0
        self.first_marker = None
        with open(path, "rb") as f:
            for raw in f:
                if raw.startswith(b"#"):
                    m = MARKER.match(raw)
                    if m:
                        name = m.group(2).decode("utf-8", "replace")
                        name = re.sub(r"\\(.)", r"\1", name)
                        if name not in index:
                            index[name] = len(self.files)
                            self.files.append(name)
                        cur_file, cur_line = index[name], int(m.group(1))
                        if self.first_marker is None and not name.startswith("<"):
                            self.first_marker = name
                        # the marker line itself maps to the line it announces
                        file_of.append(cur_file)
                        line_of.append(cur_line - 1)
                        continue
                file_of.append(cur_file)
                line_of.append(cur_line)
                cur_line += 1
        self.file_of, self.line_of = file_of, line_of

    def presumed(self, actual):
        if 0 < actual < len(self.file_of):
            return self.files[self.file_of[actual]], self.line_of[actual]
        return None, None


def callee_name(call):
    inner = call.get("inner")
    if not inner:
        return None
    node = inner[0]
    while isinstance(node, dict) and node.get("kind") in ("ParenExpr", "ImplicitCastExpr"):
        sub = node.get("inner")
        if not sub:
            return None
        node = sub[0]
    if isinstance(node, dict) and node.get("kind") == "DeclRefExpr":
        ref = node.get("referencedDecl") or {}
        if ref.get("kind") == "FunctionDecl":
            return ref.get("name")
    return None


def children(node):
    """Child nodes in dump order.

    * ``array_filler``: clang's JSON writer puts the filler of an InitListExpr, *and every
      initializer after it*, under the ``array_filler`` key instead of ``inner`` (the text
      dump shows them as ordinary children), so both keys are followed, filler first.
    * ``OpaqueValueExpr`` is a reference to an expression that already appears elsewhere
      (``a ?: b`` lists ``a`` once as the common expression and twice more as opaque values);
      its source is not walked again, so ``f() ?: x`` counts ``f`` once, as it is evaluated once.
    """
    if node.get("kind") == "OpaqueValueExpr":
        return []
    found = []
    for key in ("array_filler", "inner"):
        value = node.get(key)
        if isinstance(value, dict):
            found.append(value)
        elif value:
            found.extend(value)
    return found


def analyze_body(body):
    """Preorder walk of a function body -> (calls, counts)."""
    calls = []
    counts = dict.fromkeys(COUNTED.values(), 0)
    stack = [body]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        if kind in COUNTED:
            counts[COUNTED[kind]] += 1
        elif kind == "CallExpr":
            name = callee_name(node)
            if name is not None:
                calls.append(name)
        stack.extend(reversed(children(node)))
    return calls, counts


# wrappers with no Orion node (c_node_kinds.tsv: transparent): an asm operand is compared at the first node below
ASM_WRAPPERS = frozenset({"ImplicitCastExpr", "ParenExpr", "ConstantExpr", "FullExpr", "ExprWithCleanups",
                          "ImaginaryLiteral"})


_LINES = {}


def _file_lines(name):
    """The lines of a file as bytes (split at "\\n" only, as Clang counts lines), or None if it cannot be read."""
    if name not in _LINES:
        path = re.sub(r"^/mnt/([a-zA-Z])/", lambda m: m[1].upper() + ":/", name)
        try:
            with open(path, "rb") as f:
                _LINES[name] = [line.rstrip(b"\r") for line in f.read().split(b"\n")]
        except OSError:
            _LINES[name] = None
    return _LINES[name]


def char_column(name, line, col):
    """The column in characters of Clang's column ``col`` (UTF-8 bytes) on ``line`` of file ``name``.

    Orion counts columns in characters (code points; spec §12.3), Clang and libclang in bytes: every comparison of
    a column converts Clang's.  A file that cannot be read (``<scratch space>``, ``<built-in>``) is left as it is."""
    if not name or line is None or col is None or str(name).startswith("<"):
        return col
    lines = _file_lines(str(name))
    if not lines or not 0 < line <= len(lines):
        return col
    raw = lines[line - 1]
    if raw.isascii():
        return col
    return len(raw[:col - 1].decode("utf-8", "replace")) + 1


def char_place(at, col):
    """(line, column in characters) of a JSON location ``_at`` = (file, line, …) whose ``col`` counts UTF-8 bytes."""
    return at[1], char_column(at[0], at[1], col)


class _SourceColumns:
    """Whether a column of the .i is the column of the source line it stands for: the .i line and the source
    line agree up to it (no macro expanded, no comment removed before it).  Where they do not, the .i column says
    nothing about the source and only the line is compared (Orion places a node of the .i by the source line;
    exact macro positions are checked on the .c by check_c_macro_origin --all-nodes)."""

    def __init__(self, i_path, lmap):
        self.i_path, self.lmap, self.i_lines, self.sources = i_path, lmap, None, {}

    def _source(self, name):
        if name not in self.sources:
            path = re.sub(r"^/mnt/([a-zA-Z])/", lambda m: m[1].upper() + ":/", name)
            lines = _file_lines(path)
            self.sources[name] = None if lines is None else [line.decode("utf-8", "replace") for line in lines]
        return self.sources[name]

    def column(self, actual, col):
        if col is None or self.i_path is None:
            return None
        if self.i_lines is None:
            self.i_lines = [line.decode("utf-8", "replace") for line in _file_lines(str(self.i_path)) or []]
        col = char_column(str(self.i_path), actual, col)       # Clang's bytes -> characters of the .i line
        name, line = self.lmap.presumed(actual)
        source = self._source(name) if name else None
        if not source or not 0 < line <= len(source) or not 0 < actual <= len(self.i_lines):
            return None
        return col if self.i_lines[actual - 1][:col] == source[line - 1][:col] else None


def asm_facts(function, body, start_line, lmap, columns=None):
    """[[line, col, [[Orion kind, line, col] of each operand]]] of the GCCAsmStmt of a function body, in preorder
    (presumed line and column of ``range.begin``; the operands are the statement's JSON children: the output
    then the input expressions, each at the first node below the wrappers Orion has no node for).  A column is
    None where the .i column is not the source column (``_SourceColumns``).

    The JSON's lines are delta-coded: the function is walked from the last line written before it."""
    if not _contains_kind(body, "GCCAsmStmt"):
        return []
    state = _LocState()
    state.line = start_line
    state.walk(function)

    def place(node):
        return _asm_place(node, lmap, columns)
    out = []
    stack = [body]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("kind") == "GCCAsmStmt":
            operands = []
            for child in children(node):
                while child.get("kind") in ASM_WRAPPERS and children(child):
                    child = children(child)[0]
                operands.append([NODE_KINDS.get(child.get("kind"), child.get("kind"))] + place(child))
            out.append(place(node) + [operands])
        stack.extend(reversed(children(node)))
    return out


def _asm_place(node, lmap, columns):
    begin = _begin(node)
    begin = begin.get("expansionLoc", begin)
    at = begin.get("_at")
    if not at or at[1] is None:
        return [None, None]
    col = columns.column(at[1], begin.get("col")) if columns is not None else begin.get("col")
    return [lmap.presumed(at[1])[1], col]


def _contains_kind(node, kind):
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if item.get("kind") == kind:
                return True
            stack.extend(children(item))
    return False


def clang_version(clang="clang"):
    out = subprocess.run([clang, "--version"], capture_output=True, text=True).stdout
    m = re.search(r"clang version (\S+)", out)
    return m.group(1) if m else "unknown"


def stream_top_level(lines):
    """Yield (text_of_top_level_decl, last_actual_line_seen_in_it) for the TU.

    Clang pretty-prints with 2-space indentation, so the TU's ``inner`` items
    start with a line that is exactly 4 spaces + '{' and end with 4 spaces + '}'
    (optionally followed by a comma).
    """
    chunk = None
    for raw in lines:
        if chunk is None:
            if raw == b"    {\n":
                chunk = [raw]
            continue
        if raw == b"    }\n" or raw == b"    },\n":
            chunk.append(raw)
            yield chunk
            chunk = None
        elif len(chunk) < 4:
            chunk.append(raw)       # (the first lines as clang wrote them: the callers look for the decl's kind there)
        else:
            # without the indentation (insignificant in JSON): clang indents each level by 2 spaces, so a deep
            # expression's text grows with the square of its depth — a sum of 2,000 terms is GBs (audit7: the
            # --all-nodes --cases run peaked at 8 GB on k12_deep_sum)
            chunk.append(raw.lstrip(b" "))


def run(i_path, main=None, clang="clang", extra_flags=(), stats_out=None):
    t0 = time.time()
    lmap = LineMap(i_path)
    if main is None:
        main = lmap.first_marker
    main_n = norm_path(main) if main else None
    errfile = tempfile.TemporaryFile()
    proc = subprocess.Popen([clang, *CLANG_FLAGS, *extra_flags, i_path],
                            stdout=subprocess.PIPE, stderr=errfile, bufsize=1 << 20)
    try:
        import psutil
        ps = psutil.Process(proc.pid)
    except Exception:  # pragma: no cover - psutil is optional
        ps = None
    peak_clang = 0
    last_line = 0           # JSON delta state: last emitted "line"
    functions = []
    declarations = {}      # name -> [{storage, inline, weak, definition}] of every file-scope FunctionDecl
    definition_lines = {}  # name -> presumed begin line of its definition (any file of the unit)
    mismatch = 0
    nchunks = 0
    file_asm = []          # [[line, col]] of the FileScopeAsmDecl written in the origin file
    columns = _SourceColumns(i_path, lmap)
    for chunk in stream_top_level(proc.stdout):
        nchunks += 1
        is_fn = is_asm = False
        for raw in chunk[:4]:
            if raw == b'      "kind": "FunctionDecl",\n':
                is_fn = True
                break
            if raw == b'      "kind": "FileScopeAsmDecl",\n':
                is_asm = True
                break
        text = None
        if is_fn or is_asm:
            # every file-scope function declaration is read (linkage, inline, weak); bodies only of definitions
            text = b"".join(chunk)
        start_line = last_line
        # advance delta state through the chunk (last "line" emitted in it)
        for raw in chunk:
            if b'"line": ' in raw:
                m = LINE_RE.match(raw)
                if m:
                    last_line = int(m.group(1))
        if nchunks % 20000 == 0 and ps is not None:
            try:
                peak_clang = max(peak_clang, ps.memory_info().rss)
            except Exception:
                pass
        if text is None:
            continue
        node = _loads(text.rstrip().rstrip(b","))
        del text
        if is_asm:
            # file-scope asm("…"): its place, if it is written in the origin file
            state = _LocState()
            state.line = start_line
            state.walk(node)
            begin = _begin(node)
            begin = begin.get("expansionLoc", begin)
            at = begin.get("_at")
            if at and at[1] is not None:
                pfile, _ = lmap.presumed(at[1])
                if pfile is not None and main_n is not None and norm_path(pfile) == main_n:
                    file_asm.append(_asm_place(node, lmap, columns))
            continue
        inner = node.get("inner") or []
        body = next((c for c in inner if isinstance(c, dict) and c.get("kind") == "CompoundStmt"), None)
        label = next((c for c in inner if isinstance(c, dict) and c.get("kind") == "AsmLabelAttr"), None)
        declarations.setdefault(node.get("name"), []).append({
            "storage": node.get("storageClass", ""), "inline": bool(node.get("inline")),
            "weak": any(isinstance(c, dict) and c.get("kind") == "WeakAttr" for c in inner),
            "definition": body is not None,
            "label": ((label.get("range") or {}).get("begin") or {}).get("offset") if label else None})
        if body is None:
            continue
        begin = ((node.get("range") or {}).get("begin") or {}).get("line", (node.get("loc") or {}).get("line", last_line))
        definition_lines.setdefault(node.get("name"), lmap.presumed(begin)[1])
        # loc is the first location of the node; range.begin the second
        loc = node.get("loc") or {}
        line = loc.get("line", start_line)
        rng = (node.get("range") or {}).get("begin") or {}
        begin_line = rng.get("line", line)
        pfile, pline = lmap.presumed(line)
        if "presumedLine" in loc and loc["presumedLine"] != pline:
            mismatch += 1
        if pfile is None or norm_path(pfile) != main_n:
            continue
        _, bline = lmap.presumed(begin_line)
        calls, counts = analyze_body(body)
        functions.append({"name": node.get("name"), "line": pline, "line_begin": bline,
                          "calls": calls, "counts": counts,
                          "storage": node.get("storageClass", ""),    # "static" / "extern" / "" (Clang's storageClass)
                          "asm": asm_facts(node, body, start_line, lmap, columns)})
    if ps is not None:
        try:
            peak_clang = max(peak_clang, ps.memory_info().rss)
        except Exception:
            pass
    inline_candidates = []
    for function in functions:
        found = declarations.get(function["name"], [])
        # C17 6.2.2: `static` on any file-scope declaration gives internal linkage to all of them.
        function["linkage"] = "internal" if any(d["storage"] == "static" for d in found) else "external"
        # an inline definition is not the function's external definition (C17 6.7.4p7, and GNU89 inline with the
        # gnu_inline attribute: spec §12.7): what Clang's object file defines decides, not a rule of ours
        function["inline_definition"] = False
        if function["linkage"] == "external" and any(d["inline"] for d in found):
            name = next((_label_at(i_path, d["label"]) for d in found if d.get("label") is not None),
                        function["name"])
            inline_candidates.append((function, name))
        function["weak"] = any(d["weak"] for d in found)
        function["call_defs"] = [definition_lines.get(name) for name in function["calls"]]
    rc = proc.wait()
    errfile.seek(0)
    err = errfile.read().decode("utf-8", "replace")
    errfile.close()
    diags = []
    for ln in err.splitlines():
        m = DIAG.match(ln)
        if m:
            diags.append({"file": m.group(1), "line": int(m.group(2)),
                          "col": int(m.group(3)), "message": m.group(5)})
    accepted = not diags and rc == 0
    if accepted and inline_candidates:
        symbols = defined_symbols(i_path, clang, extra_flags)
        for function, name in inline_candidates:
            function["inline_definition"] = name not in symbols
    result = {"clang_version": clang_version(clang), "file": main, "accepted": accepted,
              "diagnostics": diags[:5], "n_errors": len(diags), "functions": functions, "file_asm": file_asm,
              "stats": {"seconds": round(time.time() - t0, 2), "top_level_decls": nchunks,
                        "clang_rc": rc, "presumed_mismatch": mismatch,
                        "clang_peak_rss_mb": round(peak_clang / 1e6, 1)}}
    if not accepted and not diags:
        result["diagnostics"] = [{"file": "", "line": 0, "col": 0,
                                  "message": "clang exit code %d: %s" % (rc, err.strip()[:300])}]
    return result


def defined_symbols(i_path, clang="clang", extra_flags=()):
    """The external symbols the object file of ``i_path`` defines (``clang -c``, then ``llvm-nm --defined-only``:
    T, W, V, D, B, R … in upper case)."""
    flags = [f for f in CLANG_FLAGS if f not in ("-fsyntax-only", "-Xclang", "-ast-dump=json")]
    handle, obj = tempfile.mkstemp(suffix=".o")
    os.close(handle)
    try:
        made = subprocess.run([clang, *flags, *extra_flags, "-c", "-o", obj, i_path], capture_output=True)
        if made.returncode:
            raise RuntimeError("clang -c failed on %s: %s" % (i_path, made.stderr.decode("utf-8", "replace")[:300]))
        listed = subprocess.run(["llvm-nm", "--defined-only", obj], capture_output=True)
        if listed.returncode:
            raise RuntimeError("llvm-nm failed on %s" % i_path)
        out = set()
        for line in listed.stdout.decode("utf-8", "replace").splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[-2].isupper():
                out.add(parts[-1])
        return out
    finally:
        if os.path.exists(obj):
            os.unlink(obj)


def _label_at(i_path, offset):
    """The asm label (``int f(void) __asm__("g")``: g) whose string literal starts at byte ``offset`` of the file."""
    with open(i_path, "rb") as stream:
        data = stream.read()
    m = re.match(rb'"((?:[^"\\]|\\.)*)"', data[offset:])
    return m.group(1).decode("utf-8", "replace") if m else None


def run_tiered(i_path, main=None, clang="clang", extra_flags=()):
    """Strict flags first; only if Clang rejects the file, once more with LENIENT_FLAGS.

    The result records ``tier`` ("strict" or "lenient": the last tier tried) and ``flags``; a file
    rejected by both stays ``accepted: false`` and keeps the strict diagnostics as well.
    """
    extra_flags = list(extra_flags)
    result = run(i_path, main, clang, extra_flags=extra_flags)
    result["tier"], result["flags"] = "strict", list(CLANG_FLAGS) + extra_flags
    if result["accepted"]:
        return result
    lenient = run(i_path, main, clang, extra_flags=LENIENT_FLAGS + extra_flags)
    lenient["tier"], lenient["flags"] = "lenient", CLANG_FLAGS + LENIENT_FLAGS + extra_flags
    lenient["strict_diagnostics"] = result["diagnostics"]
    return lenient


# -- macro origins: clang on the .c itself ------------------------------------------------------------------
# The .i carries no macro information, so for the origin of calls clang preprocesses the .c.  To make its
# preprocessing the one of GNU cpp, it gets no predefined macros of its own (-undef, -nostdinc): the target
# profile's predefined macros, the command-line -U/-D and stdc-predef.h come from a forced include, the
# system headers from the profile's sysroot.  ``run_source`` reports the same calls / counts as ``run``
# (a guard: the check compares them with the .i oracle) plus, for every direct call whose first token
# comes from a macro expansion, where it is expanded and spelled.
FILE_RE = re.compile(rb'^\s*"file": (".*"),?\s*$')
INCLUDED_FROM = re.compile(rb'"includedFrom": \{\s*$')


class _LocState:
    """Clang's JSON location delta state (file and line are omitted when unchanged since the last location
    written, in document order; ``includedFrom`` objects do not take part)."""

    def __init__(self):
        self.file = None
        self.line = None

    def scan_raw(self, chunk):
        skip_file = False
        for raw in chunk:
            if skip_file:
                if b'"file": ' in raw:
                    skip_file = False
                    continue
            if INCLUDED_FROM.search(raw):
                skip_file = True
                continue
            m = FILE_RE.match(raw)
            if m:
                self.file = json.loads(m.group(1))
                continue
            m = LINE_RE.match(raw)
            if m:
                self.line = int(m.group(1))

    def bare(self, loc):
        if "file" in loc:
            self.file = loc["file"]
        if "line" in loc:
            self.line = loc["line"]
        loc["_at"] = (self.file, self.line, loc.get("col"))

    def walk(self, obj):
        """Resolve every location of a parsed chunk in document order (adds ``_at`` = (file, line, col)).  Without
        recursion: a sum of thousands of terms nests as deep."""
        stack = [obj]
        while stack:
            obj = stack.pop()
            if isinstance(obj, dict):
                if "spellingLoc" in obj or "expansionLoc" in obj:
                    for key in ("spellingLoc", "expansionLoc"):
                        if key in obj:
                            self.bare(obj[key])
                    continue
                if "offset" in obj and "col" in obj:
                    self.bare(obj)
                    continue
                stack.extend(value for key, value in reversed(obj.items()) if key != "includedFrom")
            elif isinstance(obj, list):
                stack.extend(reversed(obj))


def _begin(node):
    rng = node.get("range") or {}
    begin = rng.get("begin")
    return begin if begin else node.get("loc") or {}


def _macro_origin(node):
    """(expansion (file, line), spelling (file, line), is macro-argument expansion) or None."""
    begin = _begin(node)
    if "expansionLoc" not in begin:
        return None
    expansion = begin["expansionLoc"]
    spelling = begin.get("spellingLoc") or expansion
    return (expansion["_at"][0], expansion["_at"][1]), (spelling["_at"][0], spelling["_at"][1]), \
        bool(expansion.get("isMacroArgExpansion"))


def analyze_body_origins(body):
    """Like analyze_body, with the macro origin of each counted call (None: not from a macro)."""
    calls, origins = [], []
    counts = dict.fromkeys(COUNTED.values(), 0)
    stack = [body]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        if kind in COUNTED:
            counts[COUNTED[kind]] += 1
        elif kind == "CallExpr":
            name = callee_name(node)
            if name is not None:
                calls.append(name)
                origins.append(_macro_origin(node))
        stack.extend(reversed(children(node)))
    return calls, counts, origins


# clang kind -> Orion kind, for the all-node comparison (check_c_macro_origin --all-nodes)
NODE_KINDS = {"CallExpr": "Call", "DeclRefExpr": "Use", "BinaryOperator": "Ope", "CompoundAssignOperator": "Ope",
              "UnaryOperator": "Ope", "ConditionalOperator": "Ope", "BinaryConditionalOperator": "Ope",
              "CStyleCastExpr": "Ope", "ArraySubscriptExpr": "Ope", "MemberExpr": "Ope",
              "UnaryExprOrTypeTraitExpr": "Ope", "IntegerLiteral": "Num", "FloatingLiteral": "Num",
              "CharacterLiteral": "Num", "StringLiteral": "Str", "IfStmt": "Sel", "SwitchStmt": "Sel",
              "CaseStmt": "Sel", "DefaultStmt": "Sel", "ForStmt": "Loop", "WhileStmt": "Loop", "DoStmt": "Loop",
              "ReturnStmt": "Jump", "BreakStmt": "Jump", "ContinueStmt": "Jump", "GotoStmt": "Jump",
              "IndirectGotoStmt": "Jump", "AddrLabelExpr": "Ope", "CompoundLiteralExpr": "Ope",
              "VarDecl": "Var", "ParmVarDecl": "Var", "VAArgExpr": "Ope", "OffsetOfExpr": "Ope",
              "GCCAsmStmt": "Asm", "FileScopeAsmDecl": "Asm",
              # as c_node_kinds.tsv reads them: ({ … }) is Orion's Block, __func__ a Use of the predefined
              # variable, the builtins that are no CallExpr an Ope
              "StmtExpr": "Block", "PredefinedExpr": "Use", "GenericSelectionExpr": "Ope", "ChooseExpr": "Ope",
              "TypeTraitExpr": "Ope", "AtomicExpr": "Ope"}


def _place(loc):
    """(expansion line, col, spelling file, line, col, argument?, from a macro?) of a location."""
    if not loc:
        return None
    if "expansionLoc" in loc:
        e, sp = loc["expansionLoc"], loc.get("spellingLoc") or loc["expansionLoc"]
        return (e["_at"][1], char_column(e["_at"][0], e["_at"][1], e.get("col")), sp["_at"][0], sp["_at"][1],
                char_column(sp["_at"][0], sp["_at"][1], sp.get("col")), bool(e.get("isMacroArgExpansion")), True)
    col = char_column(loc["_at"][0], loc["_at"][1], loc.get("col"))       # bytes -> characters (spec §12.3)
    return (loc["_at"][1], col, loc["_at"][0], loc["_at"][1], col, False, False)


def all_node_places(function):
    """[(Orion kind, clang kind, place)] of the nodes of one FunctionDecl (parameters and body)."""
    out = []
    stack = [function]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        kind = node.get("kind", "")
        if kind.endswith("Attr"):
            continue
        if kind == "PredefinedExpr":            # __func__: Orion has a Use of the predefined variable
            place = _place(_begin(node))
            if place is not None:
                out.append(("Use", kind, place))
            continue
        if kind in NODE_KINDS and not node.get("isImplicit"):
            loc = node.get("loc") if kind in ("VarDecl", "ParmVarDecl") else _begin(node)
            place = _place(loc)
            if place is not None:
                label = kind + (":__extension__" if node.get("opcode") == "__extension__" else "")
                out.append((NODE_KINDS[kind], label, place))
        stack.extend(reversed(children(node)))
    return out


def source_flags(profile_dir, include_dirs=(), options=(), extra_flags=(), work=None):
    """(flags, forced include file, sysroot) to have clang preprocess a .c as GNU cpp with the target profile:
    -undef -nostdinc, the profile's predefined macros, ``options`` (ordered ("U", name) / ("D", definition)) and
    the pre-include from a forced include, the profile's system directories with -isystem.  The caller removes
    the forced include file."""
    profile = json.loads(open(os.path.join(profile_dir, "profile.json"), encoding="utf-8").read())
    sysroot = os.path.join(profile_dir, profile.get("sysroot", "sysroot"))
    # clang's own feature-test macros GNU cpp does not have (sqlite tests `__has_extension(c_atomic)`)
    lines = ["#undef %s" % name for name in ("__has_extension", "__has_feature", "__has_declspec_attribute",
                                            "__has_warning", "__is_identifier")]
    for head, body in profile["predefined"]:
        lines.append("#define %s %s" % (head, body))
    for kind, value in options:
        if kind == "U":
            lines.append("#undef %s" % value)
        else:
            name, _, body = value.partition("=")
            lines.append("#undef %s" % name.split("(")[0])
            lines.append("#define %s %s" % (name, body if "=" in value else "1"))
    if profile.get("pre_include"):
        lines.append("#include <%s>" % profile["pre_include"])
    handle, predef = tempfile.mkstemp(suffix=".h", dir=work)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    base = list(CLANG_FLAGS)
    base[base.index("cpp-output")] = "c"            # the .c is preprocessed by clang itself here
    flags = [*base, *extra_flags, "-undef", "-nostdinc", "-include", predef]
    for d in include_dirs:
        flags += ["-I", d]
    for d in profile["system_dirs"]:
        flags += ["-isystem", os.path.join(sysroot, *d["path"].strip("/").split("/"))]
    return flags, predef, sysroot


def run_source(c_path, profile_dir, include_dirs=(), options=(), extra_flags=(), clang="clang", work=None,
               all_nodes=False):
    """Clang on the .c with GNU cpp's predefined macros: [{name, calls, counts, origins}] of the functions
    defined in the .c, and the diagnostics.  ``options``: ordered ("U", name) / ("D", definition).
    ``all_nodes``: True adds ``nodes`` (all_node_places); a callable(FunctionDecl JSON) adds what it returns."""
    flags, predef, sysroot = source_flags(profile_dir, include_dirs, options, extra_flags, work)
    main_n = os.path.normcase(os.path.abspath(c_path))
    proc = subprocess.Popen([clang, *flags, c_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            bufsize=1 << 20)
    state = _LocState()
    functions = []
    err = b""
    try:
        for chunk in stream_top_level(proc.stdout):
            is_fn = any(raw == b'      "kind": "FunctionDecl",\n' for raw in chunk[:4])
            if not is_fn or not any(b'"kind": "CompoundStmt"' in raw for raw in chunk):
                state.scan_raw(chunk)
                continue
            node = _loads(b"".join(chunk).rstrip().rstrip(b","))
            state.walk(node)
            inner = node.get("inner") or []
            body = next((c for c in inner if isinstance(c, dict) and c.get("kind") == "CompoundStmt"), None)
            if body is None:
                continue
            loc = node.get("loc") or {}
            at = (loc.get("expansionLoc") or loc).get("_at") or (None, None, None)
            if at[0] is None or os.path.normcase(os.path.abspath(at[0])) != main_n:
                continue
            calls, counts, origins = analyze_body_origins(body)
            entry = {"name": node.get("name"), "calls": calls, "counts": counts, "origins": origins}
            if callable(all_nodes):
                entry["nodes"] = all_nodes(node)
            elif all_nodes:
                entry["nodes"] = all_node_places(node)
            functions.append(entry)
    finally:
        err = proc.stderr.read()
        rc = proc.wait()
        os.unlink(predef)
    diags = []
    for ln in err.decode("utf-8", "replace").splitlines():
        m = DIAG.match(ln)
        if m:
            diags.append({"file": m.group(1), "line": int(m.group(2)), "col": int(m.group(3)),
                          "message": m.group(5)})
    return {"accepted": not diags and rc == 0, "diagnostics": diags[:5], "functions": functions,
            "sysroot": sysroot}


def main_cli(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", help="preprocessed .i file")
    ap.add_argument("--main", help="origin file path as spelled in the line markers "
                                   "(default: first marker of the .i); C:\\ paths are mapped to /mnt/c/")
    ap.add_argument("--clang", default="clang")
    ap.add_argument("--tiered", action="store_true", help="retry a rejected file with the lenient flags")
    ap.add_argument("-o", "--output")
    args = ap.parse_args(argv)
    res = run_tiered(args.input, args.main, args.clang) if args.tiered else run(args.input, args.main, args.clang)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main_cli())
