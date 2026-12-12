"""The GNU-mode preprocessing oracle (C spec §3, the user's decision of 2026-12-10): GNU cpp 11 without
-pedantic-errors.  The GNU-mode analysis is compared with GCC for preprocessing (acceptance, the first error, the
token stream that decides which declarations exist) and with clang -std=c17 -fgnu-keywords for the rest; when
the two preprocessors disagree, clang parses GCC's output.

    gnu_cpp(path)                    -> (accepted, (line, column in characters) of the first error or None, message,
                                         preprocessed text or None)
    clang_preprocesses(path, flags)  -> clang -E accepts the file
    pp_tokens(text)                  -> the token texts of preprocessed text (line markers dropped)
    clang_text(path)                 -> clang's -E output of a file (GNU-mode flags)
    gnu_verdict(path, flags, clang)  -> the GNU-mode oracle's (accepted, place, message): GCC's when GCC rejects,
                                         clang on GCC's output when the preprocessors differ, clang's otherwise
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile

_DIAG = re.compile(r"^(.*?):(\d+):(?:(\d+):)? (fatal error|error): (.*)$")
_TOKEN = re.compile(r'''(?:u8|[LuU])?"(?:[^"\\\n]|\\.)*"|(?:[LuU])?'(?:[^'\\\n]|\\.)*'|\.?\d(?:[eEpP][+-]|[\w.])*'''
                    r'''|[A-Za-z_$][\w$]*|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||##|[-+*/%&|^]=|\S''')


def _wsl(path):
    p = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/mnt/" + m.group(1).lower() + "/" + m.group(2) if m else p


def _native(path):
    m = re.match(r"^/mnt/([a-z])/(.*)$", path)
    return f"{m[1].upper()}:/{m[2]}" if m else path


def _gcc_flags(path, include_dirs, options, quote_dirs):
    """-iquote / -I / -U -D (in their order) of a GNU cpp run."""
    out = []
    for d in quote_dirs:
        out += ["-iquote", _wsl(Path(d).resolve())]
    for d in (list(include_dirs) if include_dirs is not None else [Path(path).parent]):
        out += ["-I", _wsl(Path(d).resolve())]
    for kind, value in options:
        out.append("-" + kind + value)
    return out


def gnu_cpp(path, include_dirs=None, options=(), quote_dirs=(), args=()):
    """GNU cpp 11 (WSL) without -pedantic-errors on ``path`` with -I its folder (or ``include_dirs``), ``options``
    (("U", name) / ("D", definition) in order) and -iquote ``quote_dirs``."""
    from c_clang_oracle import char_column
    path = Path(path)
    cmd = ["wsl", "-e", "cpp", "-E", "-std=c17", "-fdiagnostics-column-unit=byte"]
    cmd += _gcc_flags(path, include_dirs, options, quote_dirs) + list(args)
    cmd.append(_wsl(path.resolve()))
    run = subprocess.run(cmd, capture_output=True)
    text = run.stdout.decode("utf-8", "surrogateescape")
    for line in run.stderr.decode("utf-8", "replace").splitlines():
        m = _DIAG.match(line)
        if m:
            name, ln = _native(m[1]), int(m[2])
            col = char_column(name, ln, int(m[3])) if m[3] else 0
            return False, (ln, col), m[5], None
    return run.returncode == 0, None, "", (text if run.returncode == 0 else None)


_UCN = re.compile(r"\\U([0-9a-fA-F]{8})|\\u([0-9a-fA-F]{4})")


_PRAGMA_LINE = re.compile(r"^\s*#\s*pragma\b(.*)$")


def pp_tokens(text, pragmas=False):
    """The tokens of preprocessed text; an identifier's UCNs as the characters (GCC writes `\U000000e9`).
    ``pragmas``: a `#pragma` line counts too, as `#pragma` and its tokens, where it stands among the others (GCC
    runs a `_Pragma` of a macro argument before the expansion, clang where the expansion reaches it: audit9 B6)."""
    out = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            pragma = _PRAGMA_LINE.match(line) if pragmas else None
            if pragma:
                out.append("#pragma")
                out.extend(_TOKEN.findall(pragma[1]))
            continue
        for token in _TOKEN.findall(_UCN.sub(lambda m: chr(int(m[1] or m[2], 16)), line)):
            out.append(token)
    return out


def clang_text(path, flags):
    path = Path(path)
    run = subprocess.run(["clang", *flags, "-E", "-I", str(path.parent), str(path)], capture_output=True)
    return run.stdout.decode("utf-8", "surrogateescape") if run.returncode == 0 else None


_MARKER = re.compile(r'^\s*#\s*(\d+)(?:\s+"((?:[^"\\]|\\.)*)")?')
_COND = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b")
_INCLUDE = re.compile(r"^\s*#\s*include(?:_next)?\s*(.*)$")


def gcc_resolved_copy(path, include_dirs=None, options=(), dest=None):
    """A copy of ``path`` (same lines and columns) in which the conditional groups are the ones GNU cpp takes:
    the conditional directives and the groups GCC skips are blank lines; an `#include` written with macros is
    spelled as the header GCC found; an `#include` GCC did not enter (a `#pragma once` file GCC takes for one it
    read: same size, time and contents) and a line marker GCC ignored (a `2` that cannot leave: "linemarker ignored
    due to incorrect nesting") are blank lines too (audit8 A5: Clang keeps such a file apart by its path and
    rejects such a marker).  Clang parsing the copy sees GCC's choices with its own positions (macro expansions
    included).  Returns the copy's path (a temporary folder; quoted includes need -I of the original folder) or None
    if GCC rejects the file."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    logical = []                    # (first physical line, last) of each logical line
    i = 0
    while i < len(lines):
        j = i
        while lines[j].rstrip("\r").endswith("\\") and j + 1 < len(lines):
            j += 1
        logical.append((i, j))
        i = j + 1
    probe, conds = [], []
    for first, last in logical:
        include = _INCLUDE.match(lines[first])
        if include:
            probe.append("__ORION_INCA_%d__" % first)
        probe.extend(lines[first:last + 1])
        m = _COND.match(lines[first])
        if m and m[1] != "endif":
            conds.append(first)
            probe.append("__ORION_TAKEN_%d__" % first)
        if include:
            probe.append("__ORION_INCB_%d__" % first)
        if _MARKER.match(lines[first]):
            probe.append("__ORION_LM_%d__ __LINE__ __FILE__" % first)
    work = Path(tempfile.mkdtemp())
    (work / path.name).write_text("\n".join(probe), encoding="utf-8", errors="surrogateescape")
    accepted, _, _, text = gnu_cpp(work / path.name, include_dirs if include_dirs is not None else [path.parent],
                                   options, [path.parent])
    if not accepted:
        return None
    taken = {int(n) for n in re.findall(r"__ORION_TAKEN_(\d+)__", text)}
    # an #include GCC did not enter: no `# 1 "file" 1` between the tokens put around it
    entered = set()
    for m in re.finditer(r"__ORION_INCA_(\d+)__(.*?)__ORION_INCB_\1__", text, re.S):
        if re.search(r'(?m)^# 1 "(?:[^"\\]|\\.)*" 1(?: 3)?(?: 4)?$', m[2]):
            entered.add(int(m[1]))
    seen_includes = {int(n) for n in re.findall(r"__ORION_INCA_(\d+)__", text)}
    # a line marker GCC ignored: the line after it does not have the marker's number and name
    ignored = set()
    for m in re.finditer(r'__ORION_LM_(\d+)__ (\d+) "((?:[^"\\]|\\.)*)"', text):
        first = int(m[1])
        marker = _MARKER.match(lines[first])
        number = int(marker[1]) & 0xFFFFFFFF
        name = marker[2]
        if int(m[2]) != number or (name is not None and m[3] != name):
            ignored.add(first)
    out = list(lines)
    stack = []                      # per open #if: (group start, this group taken, any taken, outer active)
    active = True
    for first, last in logical:
        m = _COND.match(lines[first])
        if m:
            kind = m[1]
            if kind in ("if", "ifdef", "ifndef"):
                stack.append(active)
                active = active and first in taken
            elif kind in ("elif", "else"):
                outer = stack[-1] if stack else True
                active = outer and first in taken
            else:
                active = stack.pop() if stack else True
            for k in range(first, last + 1):
                out[k] = "\r" if lines[k].endswith("\r") else ""
            continue
        if not active:
            for k in range(first, last + 1):
                out[k] = "\r" if lines[k].endswith("\r") else ""
            continue
        if first in ignored or (first in seen_includes and first not in entered):
            for k in range(first, last + 1):
                out[k] = "\r" if lines[k].endswith("\r") else ""
            continue
        inc = _INCLUDE.match(lines[first])
        if inc and not re.match(r'\s*[<"]', inc[1]):
            name = _gcc_include_name(work / path.name, include_dirs, first, path, options)
            if name:
                out[first] = "#include <%s>" % name
                for k in range(first + 1, last + 1):
                    out[k] = ""
    copy = Path(dest) if dest is not None else work / path.name
    copy.write_text("\n".join(out), encoding="utf-8", errors="surrogateescape")
    return copy


def utf8_identifier_copy(path):
    """A copy of ``path`` whose identifiers' UCNs are written as the characters (`caf\\u00e9` -> `café`; literals and
    comments unchanged), and {line: [(column in the copy, characters removed there)]} to put the copy's columns
    back.  Clang pastes `caf ## é` into `café` as GCC pastes `caf ## \\u00e9` (audit7 H6/R10); None if nothing
    changes."""
    text = Path(path).read_text(encoding="utf-8", errors="surrogateescape")
    out, shifts = [], {}
    line, col = 1, 1
    i, n = 0, len(text)
    state = None                    # None, '"', "'", "//", "/*"
    while i < n:
        c = text[i]
        if state is None:
            m = _UCN.match(text, i)
            if m:
                out.append(chr(int(m[1] or m[2], 16)))
                shifts.setdefault(line, []).append((col, len(m[0]) - 1))
                i, col = m.end(), col + 1
                continue
            if c in "\"'":
                state = c
            elif text.startswith("//", i):
                state = "//"
            elif text.startswith("/*", i):
                state = "/*"
                out.append("/*")
                i, col = i + 2, col + 2
                continue
        elif state in "\"'" and c == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i, col = i + 2, col + 2
            continue
        elif state in "\"'" and c == state:
            state = None
        elif state == "/*" and text.startswith("*/", i):
            out.append("*/")
            state = None
            i, col = i + 2, col + 2
            continue
        if c == "\n":
            line, col = line + 1, 1
            if state in ("//", '"', "'"):
                state = None
        else:
            col += 1
        out.append(c)
        i += 1
    if not shifts:
        return None
    work = Path(tempfile.mkdtemp())
    copy = work / Path(path).name
    copy.write_text("".join(out), encoding="utf-8", errors="surrogateescape")
    return copy, shifts


def _gcc_include_name(probe, include_dirs, line, original, options=()):
    """The header name GCC found for the `#include` written with macros on ``line`` (0-based) of ``original``."""
    lines = original.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    text = "\n".join(lines[:line + 1]) + "\n"
    work = Path(tempfile.mkdtemp())
    (work / original.name).write_text(text, encoding="utf-8", errors="surrogateescape")
    cmd = ["wsl", "-e", "cpp", "-E", "-std=c17", "-H"]
    cmd += _gcc_flags(original, include_dirs, options, [original.parent])
    cmd.append(_wsl((work / original.name).resolve()))
    run = subprocess.run(cmd, capture_output=True)
    heads = [l[2:] for l in run.stderr.decode("utf-8", "replace").splitlines() if l.startswith(". ")]
    if not heads:
        return None
    found = heads[-1]
    return found.rsplit("/include/", 1)[-1] if "/include/" in found else found.rsplit("/", 1)[-1]


# Clang's built-in macros GCC 11 does not have (Preprocessor::RegisterBuiltinMacros, clang 18)
_CLANG_ONLY_BUILTINS = ("__FILE_NAME__", "__has_feature", "__has_extension", "__has_warning", "__has_declspec_attribute",
                        "__has_constexpr_builtin", "__is_identifier", "__is_target_arch", "__is_target_vendor",
                        "__is_target_os", "__is_target_environment", "__is_target_variant_os",
                        "__is_target_variant_environment", "__building_module")
_clang_only = {}


def clang_only_macros(flags):
    """The names clang defines (built-in or predefined) and GNU cpp 11 does not: in clang's cpp-output mode they
    still expand, where GCC left the identifier as it is (audit6 H6)."""
    key = tuple(flags)
    if key not in _clang_only:
        run = subprocess.run(["clang", *flags, "-dM", "-E", "-x", "c", "-"], input=b"", capture_output=True)
        theirs = set(re.findall(r"(?m)^#define (\w+)", run.stdout.decode()))
        run = subprocess.run(["wsl", "-e", "cpp", "-dM", "-E", "-std=c17", "-"], input=b"", capture_output=True)
        gcc = set(re.findall(r"(?m)^#define (\w+)", run.stdout.decode()))
        _clang_only[key] = sorted((theirs - gcc) | set(_CLANG_ONLY_BUILTINS))
    return _clang_only[key]


def clang_on_text(text, flags, clang):
    """``clang`` (path, flags) -> verdict, run on GCC's preprocessed ``text`` (as cpp-output; the macros only clang
    has are undefined first: they would expand in the text, GCC did not define them)."""
    handle, name = tempfile.mkstemp(suffix=".i")
    os.close(handle)
    try:
        undefs = "".join("#undef %s\n" % n for n in clang_only_macros(flags))
        Path(name).write_text(undefs + text, encoding="utf-8", errors="surrogateescape")
        return clang(Path(name), [*flags, "-x", "cpp-output"])
    finally:
        os.unlink(name)


_UCN_IDENTIFIER = re.compile(r"(?:[A-Za-z_$]|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|[^\x00-\x7f])"
                             r"(?:[A-Za-z_0-9$]|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|[^\x00-\x7f])*")


def pasted_ucn_identifiers(path, clang_output):
    """Identifiers with a UCN in clang's ``-E`` output that are not written so in the file: made by `##`.  Clang
    re-lexes a pasted identifier in raw mode and keeps its UCN, so it is not the identifier spelled with the
    character (`caf ## \\u00e9` is not `café`); GCC makes them one identifier (audit7 H6/R10)."""
    files = {}

    def source_line(name, number):
        if name not in files:
            try:
                files[name] = Path(name).read_text(encoding="utf-8", errors="surrogateescape").split("\n")
            except OSError:
                files[name] = None
        lines = files[name]
        return lines[number - 1] if lines is not None and 1 <= number <= len(lines) else ""
    found = []
    name, number = str(path), 1
    for line in clang_output.splitlines():
        marker = re.match(r'^#\s*(\d+)\s+"((?:[^"\\]|\\.)*)"', line)
        if marker:
            number, name = int(marker[1]), marker[2].replace("\\\\", "\\")
            continue
        if line.lstrip().startswith("#"):
            number += 1
            continue
        # (an identifier written with the UCN is printed on its own line as written; one made by `##` is on the
        # line of the macro's invocation, which does not spell it)
        written = set(_UCN_IDENTIFIER.findall(source_line(name, number)))
        for word in _UCN_IDENTIFIER.findall(line):
            if "\\" in word and word not in written:
                found.append(word)
        number += 1
    return found


def same_preprocessing(path, flags, gcc_text):
    """GCC's and clang's preprocessed token streams are the same (then clang may parse the file itself): the same
    tokens, and no identifier that clang made by `##` with a UCN (clang-only: a different identifier there)."""
    theirs = clang_text(path, flags)
    return theirs is not None and pp_tokens(theirs, pragmas=True) == pp_tokens(gcc_text, pragmas=True) and \
        not pasted_ucn_identifiers(path, theirs)


def gnu_verdict(path, flags, clang):
    accepted, place, message, text = gnu_cpp(path)
    if not accepted:
        # both preprocessors reject: the place is clang's (the analysis reports clang's place, spec §3 / §12.1.3);
        # only GCC rejects: GCC's place
        if clang_text(path, flags) is None:
            return clang(path, flags)
        # only GCC rejects: the first error in the order of the text (one pass, as a compiler reads): an error clang
        # reports at an earlier place (a syntax error before the directive GCC rejects) comes first (audit5)
        theirs = clang(path, flags)
        if not theirs[0] and theirs[1] is not None and place is not None and tuple(theirs[1]) < tuple(place):
            return theirs
        return False, place, "GNU cpp: " + message
    if same_preprocessing(path, flags, text):
        return clang(path, flags)
    copy = gcc_resolved_copy(path)
    if copy is not None:
        # only when clang preprocesses the copy as GCC did: a macro only clang predefines (`__FILE_NAME__`, GCC 12)
        # would otherwise expand in clang and not in GCC (audit6 H6) - then clang parses GCC's output
        copy_flags = [*flags, "-I", str(Path(path).parent)]
        if same_preprocessing(copy, copy_flags, text):
            return _traced("copy", clang(copy, copy_flags))
        # an identifier clang makes by `##` with a UCN (another identifier for clang, not for GCC): the copy with
        # the UCNs of identifiers written as characters, its columns put back (audit7 H6)
        converted = utf8_identifier_copy(copy)
        if converted is not None:
            copy2, shifts = converted
            if same_preprocessing(copy2, copy_flags, text):
                verdict = clang(copy2, copy_flags)
                place = verdict[1]
                if place is not None and len(place) >= 2:
                    at = place[1]
                    at += sum(delta for column, delta in shifts.get(place[0], ()) if column < place[1])
                    place = (place[0], at, *place[2:])
                return _traced("utf8-copy", (verdict[0], place, *verdict[2:]))
    on_text = clang_on_text(text, flags, clang)
    return _traced(*original_place(on_text, clang(path, flags)))


TRACE = []          # (path in the oracle's decision, verdict) of the gnu_verdict calls that came past the same-token test


def _traced(how, verdict):
    TRACE.append((how, verdict))
    return verdict


def original_place(on_text, on_file):
    """("text" | "original", verdict) for a file whose preprocessing GCC and clang do not share: clang's verdict on
    GCC's output decides acceptance and the error, but its column counts characters of GCC's expanded line (a
    macro's replacement written out: `va_arg(ap, int(*)[-1])` is `__builtin_va_arg(ap,int(*)[-1])` there), not
    the source's.  When clang on the original file reports the same error (message) on the same line, its place is
    the one in the source's terms (a macro argument at its spelling, an expansion at the macro's name, as for
    every other file) and is taken; otherwise GCC's output stays the oracle, place included."""
    accepted, place, message = on_text
    if accepted or place is None:
        return "text", on_text
    ok, file_place, file_message = on_file
    if not ok and file_place is not None and file_place[0] == place[0] and             _without_paths(file_message) == _without_paths(message):
        return "original", (False, file_place, message)
    return "text", on_text


# -- the GNU-mode view of a .c for the tools that hand a source file to clang / libclang (audit8 A5) -----------------
_VIEWS = [0]
_MASK = "__ORION_BUILTIN__"
_MASK_ARGS = ["-D%s=%s" % (name, _MASK) for name in ("__LINE__", "__TIME__", "__DATE__")]


def _comparable(tokens):
    """Tokens with the spellings of a file name made comparable (GCC writes /mnt/c/..., clang C:\\...)."""
    out = []
    for t in tokens:
        if t.startswith('"'):
            t = t.replace("\\\\", "/")
            t = re.sub(r'^"/mnt/([a-z])/', lambda m: '"' + m[1].upper() + ":/", t)
            t = re.sub(r'^"([a-z]):/', lambda m: '"' + m[1].upper() + ":/", t)
        out.append(t)
    return out


def gnu_view(path, flags, include_dirs=(), options=()):
    """The source clang must read to see a .c as GNU cpp 11 does (the GNU-mode analysis): ``(kind, view path)``.
    ``kind`` is "same" (GCC's and clang's preprocessed tokens of the file are the same: the file itself) or "copy"
    (``gcc_resolved_copy`` written beside the file as ``.gnuview_<pid>_<n>_<name>``: GCC's conditional groups, its
    #include names, no #include it did not enter, no line marker it ignored; the caller removes it).  ``flags``: the
    clang flags that preprocess the file (``-E`` is added; -fsyntax-only / -ast-dump dropped).  Raises ValueError
    when GCC rejects the file or when even the copy is preprocessed differently (no GNU view: fail loudly)."""
    path = Path(path)

    def gcc_tokens(file, masked):
        accepted, place, message, gcc = gnu_cpp(file, include_dirs, options, [path.parent],
                                                _MASK_ARGS if masked else ())
        if not accepted:
            raise ValueError("GNU cpp rejects %s: %s %s" % (path.name, place, message))
        return _comparable(pp_tokens(gcc))

    def clang_tokens(file, masked):
        cut = [f for f in flags if f not in ("-fsyntax-only", "-Xclang", "-ast-dump=json")]
        run = subprocess.run(["clang", *cut, *(_MASK_ARGS if masked else ()), "-E", str(file)], capture_output=True)
        if run.returncode:
            return None
        return _comparable(pp_tokens(run.stdout.decode("utf-8", "surrogateescape")))

    def alike(file):
        """The same tokens, or tokens that differ only where a clock / line built-in was expanded: GCC 11 and clang
        give `__LINE__` in a macro's arguments over several lines different values (GCC the line where the
        invocation begins, clang the line of its closing parenthesis), and two runs may see two seconds.  Run again with those
        built-ins defined as a marker: the tokens must then be equal, and every difference of the first run must
        be at a marker."""
        mine, theirs = clang_tokens(file, False), gcc_tokens(file, False)
        if mine == theirs:
            return True
        if mine is None or len(mine) != len(theirs):
            return False
        mine_m, theirs_m = clang_tokens(file, True), gcc_tokens(file, True)
        if mine_m != theirs_m or len(mine_m) != len(mine):
            return False
        return all(a == b or m == _MASK for a, b, m in zip(mine, theirs, mine_m))
    if alike(path):
        return "same", path
    _VIEWS[0] += 1
    dest = path.parent / (".gnuview_%d_%d_%s" % (os.getpid(), _VIEWS[0], path.name))
    copy = gcc_resolved_copy(path, include_dirs, options, dest=dest)
    if copy is None:
        raise ValueError("GNU cpp rejects %s" % path.name)
    if not alike(copy):
        os.unlink(copy)
        raise ValueError("GCC and clang preprocess %s differently, its GCC-resolved copy too: no GNU view"
                         % path.name)
    return "copy", copy


def gcc_args(system_include_dirs=(), forced_includes=(), standard=None):
    """The other GNU cpp options of a unit: -isystem, -include, -std (WSL paths)."""
    out = []
    for d in system_include_dirs:
        out += ["-isystem", _wsl(Path(d).resolve())]
    for f in forced_includes:
        out += ["-include", _wsl(Path(f).resolve())]
    if standard:
        out.append("-std=" + standard)
    return out


def text_is_gnu(text, path, include_dirs=(), options=(), args=()):
    """The preprocessed ``text`` a tool gives clang (the built-in preprocessor's output of ``path``) has GNU cpp 11's
    tokens (audit8 A5): (True, "") or (False, why).  A tool that reads such a text instead of the .c sees the file as
    the GNU-mode analysis does only when this holds; otherwise it must fail loudly."""
    accepted, place, message, gcc = gnu_cpp(path, include_dirs, options, (), args)
    if not accepted:
        return False, "GNU cpp rejects it: %s %s" % (place, message)
    mine, theirs = _comparable(pp_tokens(text)), _comparable(pp_tokens(gcc))
    if mine == theirs:
        return True, ""
    k = next((i for i, (a, b) in enumerate(zip(mine, theirs)) if a != b), min(len(mine), len(theirs)))
    return False, "token %d: %r / GNU cpp %r" % (k, mine[k:k + 3], theirs[k:k + 3])
def _without_paths(message):
    """A message without the directories of the files it names (`(unnamed struct at /usr/lib/gcc/…/stdatomic.h:218:17)`:
    GCC's output names the header by GCC's path, clang on the file by the sysroot's — audit8)."""
    import re
    return re.sub(r"(?<= at )(?:[A-Za-z]:)?[^():]*[/\\]([^/\\():]+:\d+:\d+)", r"\1", message or "")
