"""Check ``orion-parser list`` (graph/lists.py) against Clang (docs/specs/c-property-graph-spec.md §12.16).

    PYTHONUTF8=1 python tools/conformance/check_c_lists.py [--corpus NAME …] [--file SUBSTR …] [--show 20]

For every file of the corpus that Clang accepts (the files check_c_macro_origin.py uses; Clang preprocesses the
.c itself as GNU cpp with the target profile) the same lists are taken from Clang and compared, exactly, with the
rows Orion's own preprocessor and parser give for the .c (``list --kind K --include-system`` of the file:
system headers too, so every declaration of the translation unit is compared):

  functions  every file-scope FunctionDecl (not implicit): name, file, line, col (of the name), type, storage
             class as written, definition (has a body) or declaration            <- clang -ast-dump=json
  globals    every file-scope VarDecl: the same; definition = initialized or not ``extern``
  typedefs   every TypedefDecl (not implicit): name, file, line, col, type
  structs    every struct / union (named once: its definition, else its first declaration; every anonymous one):
             name, file, line, col of the keyword (range.begin), definition or declaration, and its members in
             order (FieldDecl: name, line, col, type, bit width)
  enums      every enum the same way; members: name, value, line, col (the value of an enumerator without
             initializer is the previous one + 1; an explicit one is Clang's ConstantExpr value)
  macros     every #define of a real file (predefined and command-line ones are the profile's, not listed):
             name, file, line, parameters and body as preprocessing tokens, #undef (file, line)
                                                          <- clang -E -dD (libclang gives the column of the name)
  includes   every #include that entered its file (includer, included file, line) <- the line markers of GNU
             cpp (WSL ``cpp -E``: the preprocessor Orion models and the corpus .i files come from);
             every #include / #include_next / #import processed, entered or skipped by an include guard
             (includer, line, directive, operand as written)       <- GNU cpp ``-dI``;
             and for every directive Clang's libclang sees (InclusionDirective cursors): the column of the
             ``#``, the file found (not for #include_next, whose search GNU cpp and Clang run differently
             when the includer was found beside its includer: gcc's syslimits.h) and the operand

Locations are those of the first token of a declaration's name as the user wrote it: when it comes from a macro
expansion, the expansion's (Clang's expansionLoc).  Clang reads columns as UTF-8 bytes; Orion counts characters:
a column is compared as the byte offset of the character in its source line.

Normalization of type strings (both sides, ``norm_type``; nothing else is changed):
  T1 whitespace is not significant (the tokens are compared);
  T2 ``__attribute__((...))`` groups are removed (Orion drops them in the lexer; Clang prints some);
  T3 anonymous tags: Clang's ``struct (unnamed struct at F:L:C)`` / ``(anonymous struct at …)``, Orion's
     ``struct <anonymous>`` / ``struct@N`` all become ``struct (anonymous)`` (same for union / enum);
  T4 builtin type specifier words in any order and with any redundant spelling become Clang's name
     (``long unsigned int`` = ``unsigned long``, ``short int`` = ``short``, ``signed`` = ``int``, …);
  T5 qualifiers (const volatile restrict __restrict _Atomic) written after the base type or in another order
     are put first, sorted (``char const *`` = ``const char *``);
  T6 a parameter written as an array or a function is the pointer it is adjusted to (C17 6.7.6.3p7-8):
     ``int a[]`` / ``int a[3]`` = ``int *``, ``int [3][4]`` = ``int (*)[4]``, ``int (void)`` = ``int (*)(void)``;
  T6b a parameter whose type is a typedef name of an array type (``va_list`` = ``__builtin_va_list`` =
     ``struct __va_list_tag[1]``, ``jmp_buf``) is the pointer to the element type;
  T8 parentheses a declarator was written with are dropped when nothing follows them: ``int (*const)`` =
     ``int *const``;
  T9 only in a translation unit that defines the macro ``bool`` as ``_Bool`` (<stdbool.h>): Clang prints the type
     _Bool as ``bool`` there (its printing policy follows the macro), so ``bool`` = ``_Bool``;
  T7 only for a function declaration whose ``previousDecl`` is one of Clang's implicit declarations of a library
     function (printf, fread, malloc, …): Clang then prints the type of its own built-in prototype, without
     ``restrict`` and with scalar typedefs like ``size_t`` resolved (``unsigned long``).  For these declarations
     (counted in the report) both strings are compared with ``restrict`` removed and the typedef names that
     stand for a builtin scalar type or for ``__builtin_va_list`` (``struct __va_list_tag *``; from the TU's own
     typedef rows) replaced by it.
Nothing is set aside: any difference is a mismatch.  Exit code 1 on any mismatch or any file that cannot be compared.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]
os.environ.setdefault("ORION_C_TARGET", str(TARGET))


# -- paths ----------------------------------------------------------------------------------------------------
def norm_path(path, sysroot):
    """A comparable spelling of a file: /usr/... for the sysroot, a normalized absolute path otherwise."""
    if path is None or str(path).startswith("<"):
        return path
    text = str(path).replace("\\", "/")
    root = str(sysroot).replace("\\", "/").rstrip("/")
    if text.lower().startswith(root.lower() + "/"):
        return text[len(root):]
    if text.startswith("/"):
        return text
    return os.path.normcase(os.path.abspath(text)).replace("\\", "/")


# -- type strings ---------------------------------------------------------------------------------------------
QUALIFIERS = {"const", "volatile", "restrict", "_Atomic"}
QUALIFIER_SPELLINGS = {"__restrict": "restrict", "__restrict__": "restrict", "__const": "const",
                       "__volatile__": "volatile"}
BUILTIN_WORDS = {"void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "_Bool",
                 "_Complex", "__int128"}
_TOKEN = re.compile(r"\s*(\.\.\.|[A-Za-z_]\w*|\d+|\S)")
_ANON = re.compile(r"(?:\b(?:struct|union|enum)\s+)?(?:\w+::)*\((?:unnamed|anonymous) (struct|union|enum) at [^()]*\)")
_ANON_MEMBER = re.compile(r"\b(struct|union|enum)\s+(?:\w+::)+\((?:unnamed|anonymous) at [^()]*\)")


def _strip_attributes(text):
    while True:
        at = text.find("__attribute__")
        if at < 0:
            return text
        depth, i = 0, text.find("(", at)
        if i < 0:
            return text
        while i < len(text):
            depth += text[i] == "("
            depth -= text[i] == ")"
            i += 1
            if depth == 0:
                break
        text = text[:at] + " " + text[i:]


def _builtin(words):
    """Clang's spelling of a combination of builtin type specifier words, or None if they are not builtin ones."""
    count = Counter(words)
    unsigned, signed = count.pop("unsigned", 0), count.pop("signed", 0)
    longs, short, complex_ = count.pop("long", 0), count.pop("short", 0), count.pop("_Complex", 0)
    bases = [w for w in count if w in ("void", "char", "int", "float", "double", "_Bool", "__int128")]
    if set(count) - set(bases) or len(bases) > 1 or any(v > 1 for v in count.values()):
        return None
    base = bases[0] if bases else "int"
    if base == "double" and longs == 1:
        return ("_Complex " if complex_ else "") + "long double"
    if base == "char":
        return ("unsigned " if unsigned else "signed " if signed else "") + "char"
    if base == "int":
        name = "long long" if longs == 2 else "long" if longs == 1 else "short" if short else "int"
        return ("unsigned " if unsigned else "") + name
    if base == "__int128":
        return ("unsigned " if unsigned else "") + "__int128"
    return ("_Complex " if complex_ else "") + base


def _canon_run(words):
    """One run of consecutive words: qualifiers first (sorted), builtin specifiers in Clang's spelling."""
    words = [QUALIFIER_SPELLINGS.get(w, w) for w in words]
    quals = sorted(w for w in words if w in QUALIFIERS)
    rest = [w for w in words if w not in QUALIFIERS]
    if rest and all(w in BUILTIN_WORDS for w in rest):
        spelled = _builtin(rest)
        if spelled is not None:
            rest = spelled.split()
    return quals + rest


def _split_params(tokens):
    params, depth, current = [], 0, []
    for token in tokens:
        depth += token in "([" and len(token) == 1
        depth -= token in ")]" and len(token) == 1
        if token == "," and depth == 0:
            params.append(current)
            current = []
        else:
            current.append(token)
    params.append(current)
    return params


def _match(tokens, start):
    """Index of the token closing the bracket at ``start``."""
    depth = 0
    for i in range(start, len(tokens)):
        if tokens[i] in ("(", "["):
            depth += 1
        elif tokens[i] in (")", "]"):
            depth -= 1
            if depth == 0:
                return i
    return len(tokens) - 1


PARAM_TYPEDEFS = {}     # typedef name of an array type -> the tokens of the pointer type a parameter of it has


def _adjust_param(tokens):
    """T6 for one parameter (its tokens, already adjusted inside)."""
    if len(tokens) == 1 and tokens[0] in PARAM_TYPEDEFS:        # T6b: `va_list ap` is `struct __va_list_tag *`
        return list(PARAM_TYPEDEFS[tokens[0]])
    # top-level pieces: find a depth-0 '[' (array) or a depth-0 '(' that opens a parameter list (function)
    depth = 0
    first_bracket = None
    for i, token in enumerate(tokens):
        if token == "[" and depth == 0 and first_bracket is None:
            first_bracket = i
        depth += token == "("
        depth -= token == ")"
    grouped = first_bracket is not None and any(
        t == "(" and i + 1 < len(tokens) and tokens[i + 1] == "*" for i, t in enumerate(tokens[:first_bracket]))
    if first_bracket is not None and not grouped:       # `int (*)[3]` is a pointer already
        end = _match(tokens, first_bracket)
        rest = tokens[end + 1:]
        before = tokens[:first_bracket]
        quals = [t for t in tokens[first_bracket + 1:end] if t in QUALIFIERS]
        if rest:
            return before + ["(", "*"] + quals + [")"] + rest
        return before + ["*"] + quals
    for i, token in enumerate(tokens):            # an array inside a declarator group: `int (*[4])(int)`
        if token == "(" and i + 1 < len(tokens) and tokens[i + 1] == "*":
            end = _match(tokens, i)
            inner = tokens[i + 1:end]
            if "[" in inner and "(" not in inner[:inner.index("[")]:
                at = inner.index("[")
                close = _match(inner, at)
                quals = [t for t in inner[at + 1:close] if t in QUALIFIERS]
                return tokens[:i + 1] + inner[:at] + ["*"] + quals + inner[close + 1:] + tokens[end:]
            break
    # a function type: the last depth-0 group is a parameter list not preceded by a pointer group
    if tokens and tokens[-1] == ")":
        start, depth = None, 0
        for i in range(len(tokens) - 1, -1, -1):
            depth += tokens[i] == ")"
            depth -= tokens[i] == "("
            if depth == 0:
                start = i
                break
        if start is not None and start > 0 and not (start + 1 < len(tokens) and tokens[start + 1] == "*") \
                and tokens[start - 1] not in ("(",):
            before = tokens[:start]
            if before and (before[-1].isidentifier() or before[-1] in (")", "*")) and \
                    not (before[-1] == ")" and False):
                if not any(t == "(" for t in before):    # `int (void)`: a bare function type
                    return before + ["(", "*", ")"] + tokens[start:]
    return tokens


def _adjust_lists(tokens):
    """T6 over a token list: every parameter list's parameters are adjusted, innermost first."""
    out = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "(" and i + 1 < len(tokens) and tokens[i + 1] not in ("*", "(", "^") and i > 0:
            end = _match(tokens, i)
            inner = _adjust_lists(tokens[i + 1:end])
            params = [_adjust_param(p) for p in _split_params(inner)] if inner else []
            joined = []
            for index, param in enumerate(params):
                if index:
                    joined.append(",")
                joined += param
            out += ["("] + joined + [")"]
            i = end + 1
        else:
            out.append(token)
            i += 1
    return out


def _unparen(tokens):
    """T8: ``int (*const)`` (Clang keeps the parentheses a declarator was written with) is ``int *const``: a group
    of pointers and qualifiers that no ``(`` or ``[`` follows."""
    out = list(tokens)
    changed = True
    while changed:
        changed = False
        for i, token in enumerate(out):
            if token == "(" and i + 1 < len(out) and out[i + 1] == "*":
                end = _match(out, i)
                inner = out[i + 1:end]
                if all(t == "*" or t in QUALIFIERS for t in inner) and (end + 1 >= len(out)
                                                                        or out[end + 1] not in ("(", "[")):
                    out = out[:i] + inner + out[end + 1:]
                    changed = True
                    break
    return out


BOOL_MACRO = [False]    # the TU defines the macro ``bool`` as ``_Bool``: Clang prints _Bool as ``bool``


def norm_type(text, builtin_typedefs=None):
    """The normalized form of a type string (rules T1-T6 in the module docstring).  ``builtin_typedefs`` (a
    {name: type words} table) switches on T7, for a declaration Clang merged with its built-in prototype."""
    if text is None:
        return None
    text = _strip_attributes(text)
    if builtin_typedefs is not None:
        text = re.sub(r"\b(?:__restrict__|__restrict|restrict)\b", " ", text)
        for _ in range(4):
            text = re.sub(r"[A-Za-z_]\w*", lambda m: builtin_typedefs.get(m[0], m[0]), text)
    text = _ANON_MEMBER.sub(lambda m: f"{m[1]} __anonymous__", text)    # union s::(anonymous at F:L:C)
    text = _ANON.sub(lambda m: f"{m[1]} __anonymous__", text)
    text = text.replace("<anonymous>", "__anonymous__").replace("(anonymous)", "__anonymous__")
    text = re.sub(r"\b(struct|union|enum)@\d+", r"\1 __anonymous__", text)
    tokens = _TOKEN.findall(text)
    if BOOL_MACRO[0]:
        tokens = ["_Bool" if t == "bool" else t for t in tokens]
    tokens = _adjust_lists(tokens)
    tokens = _unparen(tokens)
    out, run = [], []

    def flush():
        out.extend(_canon_run(run))
        run.clear()

    for token in tokens:
        if token[0].isalpha() or token[0] == "_":
            run.append(token)
        else:
            flush()
            out.append(token)
    flush()
    result = ""
    for token in out:
        if result and (result[-1].isalnum() or result[-1] == "_") and (token[0].isalnum() or token[0] == "_"):
            result += " "
        result += token
    return result


# -- Clang: the AST -------------------------------------------------------------------------------------------
def _place(loc, byte_col=True):
    """(file, line, col) of the expansion location of a JSON loc (or None)."""
    if not loc:
        return None
    at = (loc.get("expansionLoc") or loc).get("_at")
    return at


def _begin_place(node):
    rng = node.get("range") or {}
    begin = rng.get("begin") or node.get("loc")
    return _place(begin)


def clang_decls(c_path, flags, sysroot):
    """The lists of the AST of the .c, streamed: {functions, globals, typedefs, structs, enums} of tuples."""
    import c_clang_oracle as oracle
    proc = subprocess.Popen(["clang", *flags, c_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1 << 20)
    state = oracle._LocState()
    out = {"functions": [], "globals": [], "typedefs": [], "structs": [], "enums": []}
    tags = {}          # (tag, name) -> (is definition, row) ; anonymous: appended directly
    order = []
    implicit_ids, merged_ids = set(), set()     # implicit FunctionDecls; declarations merged with one (T7)

    def at(place):
        return None if place is None else (norm_path(place[0], sysroot), place[1], place[2])

    def record(node):
        kind = node.get("kind")
        if node.get("isImplicit"):
            if kind == "FunctionDecl":
                implicit_ids.add(node["id"])
            return
        if kind == "FunctionDecl":
            previous = node.get("previousDecl")
            merged = previous in implicit_ids or previous in merged_ids
            if merged:
                merged_ids.add(node["id"])
            place = at(_place(node.get("loc")))
            body = any(isinstance(c, dict) and c.get("kind") == "CompoundStmt" for c in node.get("inner") or ())
            out["functions"].append((node["name"],) + place + (node["type"]["qualType"],
                                                               node.get("storageClass", "") if
                                                               node.get("storageClass") in ("static", "extern") else "",
                                                               "definition" if body else "declaration", merged))
        elif kind == "VarDecl":
            place = at(_place(node.get("loc")))
            storage = node.get("storageClass", "")
            definition = "init" in node or storage != "extern"
            out["globals"].append((node["name"],) + place + (node["type"]["qualType"],
                                                             storage if storage in ("static", "extern") else "",
                                                             "definition" if definition else "declaration"))
        elif kind == "TypedefDecl":
            place = at(_place(node.get("loc")))
            out["typedefs"].append((node["name"],) + place + (node["type"]["qualType"],))
        elif kind in ("RecordDecl", "EnumDecl"):
            tag = node.get("tagUsed") if kind == "RecordDecl" else "enum"
            name = node.get("name") or ""
            place = at(_begin_place(node))
            complete = bool(node.get("completeDefinition")) if kind == "RecordDecl" else \
                any(c.get("kind") == "EnumConstantDecl" for c in node.get("inner") or ())
            members = []
            nested = []
            if kind == "RecordDecl":
                for child in node.get("inner") or ():
                    if child.get("kind") == "FieldDecl":
                        width = None
                        if child.get("isBitfield"):
                            for sub in child.get("inner") or ():
                                if sub.get("kind") == "ConstantExpr":
                                    width = int(sub["value"])
                        fplace = at(_place(child.get("loc")))
                        members.append((child.get("name") or "", fplace[1], fplace[2], child["type"]["qualType"],
                                        width))
                    elif child.get("kind") in ("RecordDecl", "EnumDecl"):
                        nested.append(child)
            else:
                value = None
                for child in node.get("inner") or ():
                    if child.get("kind") != "EnumConstantDecl":
                        continue
                    explicit = next((c for c in child.get("inner") or () if c.get("kind") == "ConstantExpr"), None)
                    if explicit is not None:
                        value = int(explicit["value"])
                    else:
                        value = 0 if value is None else value + 1
                    cplace = at(_place(child.get("loc")))
                    members.append((child["name"], value, cplace[1], cplace[2]))
            row = (tag, name) + place + ("definition" if complete else "declaration", tuple(members))
            if name:
                found = tags.get((tag, name))
                if found is None:
                    tags[(tag, name)] = row
                    order.append((tag, name))
                elif complete and found[5] != "definition":
                    tags[(tag, name)] = row
            elif complete:
                order.append(row)
            for child in nested:
                record(child)

    err = b""
    try:
        for chunk in oracle.stream_top_level(proc.stdout):
            node = json.loads(b"".join(chunk).rstrip().rstrip(b","))
            state.walk(node)
            record(node)
            del node
    finally:
        err = proc.stderr.read()
        rc = proc.wait()
    for key in order:
        row = tags[key] if isinstance(key, tuple) and len(key) == 2 and key in tags else key
        out["enums" if row[0] == "enum" else "structs"].append(row)
    return out, rc, err.decode("utf-8", "replace")


# -- Clang: preprocessing -------------------------------------------------------------------------------------
def pp_tokens(text):
    return [m for m in re.findall(r"""\s*((?:u8|u|U|L)?"(?:[^"\\]|\\.)*"|(?:u8|u|U|L)?'(?:[^'\\]|\\.)*'|
        [A-Za-z_]\w*|\.?\d(?:[eEpP][+-]|[\w.])*|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\+=|-=|\*=|/=|%=|&=|
        \|=|\^=|\#\#|<:|:>|<%|%>|%:%:|%:|\S)""", text, re.X)]


MARKER = re.compile(r'^#\s*(\d+)\s+"((?:[^"\\]|\\.)*)"((?:\s+\d)*)\s*$')
DEFINE = re.compile(r"^#define\s+([A-Za-z_]\w*)(\(([^)]*)\))?(?:\s+(.*))?$")
UNDEF = re.compile(r"^#undef\s+([A-Za-z_]\w*)")


def clang_macros(c_path, flags, sysroot, predef):
    """The macros of ``clang -E -dD`` of the .c: [{name, file, line, params, body tokens, undef (file, line)}]
    in order (a macro of a real file; the profile's predefined / command-line ones are in the forced include)."""
    args = []
    skip = False
    for flag in flags:
        if skip:
            skip = False
            continue
        if flag == "-Xclang":
            skip = True
            continue
        if flag == "-fsyntax-only":
            continue
        args.append(flag)
    proc = subprocess.run(["clang", *args, "-E", "-dD", c_path], capture_output=True)
    text = proc.stdout.decode("utf-8", "replace")
    macros = []
    current = {}          # name -> index of its latest definition
    file, line = None, 0
    predef_n = os.path.normcase(os.path.abspath(predef)).replace("\\", "/")
    for raw in text.split("\n"):
        marker = MARKER.match(raw)
        if marker:
            name = re.sub(r"\\(.)", r"\1", marker[2])
            file = name if name.startswith("<") else norm_path(name, sysroot)
            line = int(marker[1])
            continue
        if raw.startswith("#"):
            m = DEFINE.match(raw)
            if m:
                if file is not None and not file.startswith("<") and \
                        os.path.normcase(os.path.abspath(file)).replace("\\", "/") != predef_n:
                    params = None
                    if m[2] is not None:
                        params = [p.strip() for p in m[3].split(",")] if m[3].strip() else []
                    macros.append({"name": m[1], "file": file, "line": line, "params": params,
                                   "body": pp_tokens(m[4] or ""), "undef": None})
                    current[m[1]] = len(macros) - 1
                line += 1
                continue
            m = UNDEF.match(raw)
            if m:
                index = current.get(m[1])
                if index is not None and macros[index]["undef"] is None and file is not None \
                        and not file.startswith("<"):
                    macros[index]["undef"] = (file, line)
                line += 1
                continue
        line += 1
    return macros, proc.returncode, proc.stderr.decode("utf-8", "replace")


def _wsl(path):
    p = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/mnt/" + m.group(1).lower() + "/" + m.group(2) if m else p


def gcc_entered(c_path, corpus, sysroot):
    """What GNU cpp (WSL ``cpp -E -dI``, the tool the corpus .i files and Orion's preprocessor model) did with
    #include: ({(includer, included, line of the directive)} it entered, from its line markers;
    {(includer, line, directive, operand as written)} of every directive it processed, from ``-dI``)."""
    cmd = ["wsl", "-e", "cpp", "-E", "-dI", "-std=c17", "-D__GNUC__=4", "-D__GNUC_MINOR__=2", "-D__GNUC_PATCHLEVEL__=1"]
    for d in corpus["include_dirs"]:
        cmd += ["-I", _wsl(d)]
    for d in corpus["defines"]:
        cmd += ["-D" + d]
    proc = subprocess.run(cmd + [_wsl(c_path)], capture_output=True)
    text = proc.stdout.decode("utf-8", "replace")

    def name_of(raw_name):
        name = re.sub(r"\\(.)", r"\1", raw_name)
        if name.startswith("<"):
            return name
        m = re.match(r"^/mnt/([a-z])/(.*)$", name)
        return norm_path(f"{m[1].upper()}:/{m[2]}" if m else name, sysroot)

    entered, stack, directives = [], [], set()
    file, line = None, 0
    for raw in text.split("\n"):
        marker = MARKER.match(raw)
        if not marker:
            m = re.match(r"^#(include_next|include|import)\s+(<[^>]*>|\"[^\"]*\")\s*$", raw)
            if m and file is not None and not file.startswith("<"):
                directives.add((file, line, m[1], m[2]))
            line += 1
            continue
        new_file = name_of(marker[2])
        flags_ = marker[3].split()
        if "1" in flags_:
            entered.append([file, new_file, None])
            stack.append(len(entered) - 1)
        elif "2" in flags_ and stack:
            entered[stack.pop()][2] = int(marker[1]) - 1
        file, line = new_file, int(marker[1])
    found = {tuple(e) for e in entered if e[0] and not e[0].startswith("<") and not e[1].startswith("<")}
    return found, directives, proc.returncode, proc.stderr.decode("utf-8", "replace")


def libclang_preprocessing(c_path, flags, sysroot, predef):
    """(macro definitions, inclusion directives) as libclang's preprocessing record has them."""
    import c_libclang_oracle as lco
    import check_c_macro_origin as mo
    cindex = lco.load()
    index = cindex.Index.create()
    tu = index.parse(c_path, args=mo._libclang_args(flags), options=cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD)
    errors = [str(d) for d in tu.diagnostics if d.severity >= cindex.Diagnostic.Error]
    predef_n = os.path.normcase(os.path.abspath(predef)).replace("\\", "/")
    macros, directives = [], []
    for cursor in tu.cursor.get_children():
        loc = cursor.location
        if loc.file is None:
            continue
        where = norm_path(loc.file.name, sysroot)
        if os.path.normcase(os.path.abspath(loc.file.name)).replace("\\", "/") == predef_n:
            continue
        if cursor.kind == cindex.CursorKind.MACRO_DEFINITION:
            macros.append((cursor.spelling, where, loc.line, loc.column))
        elif cursor.kind == cindex.CursorKind.INCLUSION_DIRECTIVE:
            included = cursor.get_included_file()
            tokens = [t.spelling for t in cursor.get_tokens()]
            directives.append((where, loc.line, loc.column, norm_path(included.name, sysroot) if included else None,
                               cursor.displayname, tokens))
    return macros, directives, errors


# -- Orion ----------------------------------------------------------------------------------------------------
def orion_rows(file, corpus):
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.graph.lists import build_rows
    from orionparser.languages.c.source_map import analyze_c_unit
    unit = analyze_c_unit(file, include_dirs=corpus["include_dirs"], defines=OVERRIDE + corpus["defines"],
                          undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"])
    g = build_c_graph(unit, root=corpus["root"])
    sysroot = unit.recorded.tool.profile.sysroot
    paths = {d["file"]: d.get("path") for _, d in g.nodes(data=True) if d["kind"] == "File"}
    rows = {k: build_rows(g, k, include_system=True)
            for k in ("functions", "globals", "typedefs", "structs", "enums", "macros", "includes")}
    return rows, sysroot, paths, unit


def orion_file(name, root, paths=None):
    """The comparable spelling of a file name of a row."""
    if paths and paths.get(name):
        return paths[name]
    return name if (name.startswith("/") or re.match(r"^[A-Za-z]:/", name)) else f"{root}/{name}"


# -- comparison -----------------------------------------------------------------------------------------------
def _sources(files):
    """Read the lines of a file once: {file: [bytes of each line]}."""
    cache = {}

    def get(path):
        if path not in cache:
            try:
                cache[path] = Path(path).read_bytes().split(b"\n")
            except OSError:
                cache[path] = None
        return cache[path]

    return get


def byte_col(lines, line, col):
    """The 1-based byte column of the character column ``col`` of a source line (Clang counts bytes)."""
    if not lines or not (1 <= line <= len(lines)) or col < 1:
        return col
    text = lines[line - 1].decode("utf-8", "replace").rstrip("\r")
    return len(text[:col - 1].encode("utf-8")) + 1


def _first_difference(x, y):
    """For a struct / enum row pair with the same head: the first member that differs (else None)."""
    if len(x) > 6 and isinstance(x[-1], tuple) and isinstance(y[-1], tuple) and x[:6] == y[:6]:
        for index, (m, n) in enumerate(zip(x[-1], y[-1])):
            if m != n:
                return {"head": x[:6], "member": index, "clang": m, "orion": n}
        return {"head": x[:6], "members": [len(x[-1]), len(y[-1])]}
    return None


def diff(kind, expected, actual, shown):
    """Mismatches of two multisets: [(kind, only in clang, only in orion)]."""
    a, b = Counter(expected), Counter(actual)
    only_clang = sorted((a - b).elements(), key=repr)
    only_orion = sorted((b - a).elements(), key=repr)
    if kind in ("structs", "enums"):        # a row pair whose members differ: show the member
        heads = {tuple(y[:6]): y for y in only_orion}
        only_clang = [(_first_difference(x, heads[tuple(x[:6])]) or x) if tuple(x[:6]) in heads else x
                      for x in only_clang]
    return [(kind, only_clang, only_orion)] if only_clang or only_orion else []


def check_one(job):
    name, file, opath, corpus = job
    import c_clang_oracle as oracle
    result = {"corpus": name, "file": file, "mismatches": [], "failed": None, "items": Counter(), "seconds": 0.0}
    started = time.time()
    stored = json.loads(Path(opath).read_text(encoding="utf-8"))
    extra = oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else ()
    options = [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in OVERRIDE] + \
        [("D", d) for d in corpus["defines"]]
    with tempfile.TemporaryDirectory() as work:
        try:
            flags, predef, sysroot = oracle.source_flags(str(TARGET), corpus["include_dirs"], options, extra, work)
            clang, rc, err = clang_decls(file, flags, sysroot)
            if rc != 0:
                result["failed"] = f"clang が .c を受理しない: {err.strip().splitlines()[:1]}"
                return result
            macros, rc2, err2 = clang_macros(file, flags, sysroot, predef)
            if rc2 != 0:
                result["failed"] = f"clang -E -dD が失敗: {err2.strip().splitlines()[:1]}"
                return result
            entered, gcc_directives, rc3, err3 = gcc_entered(file, corpus, sysroot)
            if rc3 != 0:
                result["failed"] = f"gcc -E が失敗: {err3.strip().splitlines()[:1]}"
                return result
            lc_macros, lc_directives, lc_errors = libclang_preprocessing(file, flags, sysroot, predef)
            if lc_errors:
                result["failed"] = f"libclang が .c を受理しない: {lc_errors[0]}"
                return result
        except Exception as error:
            result["failed"] = f"clang: {type(error).__name__}: {error}"[:300]
            return result
    try:
        rows, orion_sysroot, paths, unit = orion_rows(file, corpus)
    except Exception as error:
        result["mismatches"].append(("parse", [], [f"{type(error).__name__}: {error} | "
                                                   f"{traceback.format_exc(limit=3)}"[-600:]]))
        return result
    root = corpus["root"]
    source = _sources(None)
    predef_file = norm_path(predef, sysroot)

    def fix(name_):
        return norm_path(orion_file(name_, root, paths), orion_sysroot)

    def col_of(file_, line, col):
        lines = source(file_) if not file_.startswith("/") else None
        return byte_col(lines, line, col)

    mism = result["mismatches"]
    items = result["items"]

    # functions / globals
    scalar = {}
    for _ in range(4):          # chains: va_list -> __gnuc_va_list -> __builtin_va_list
        for r in rows["typedefs"]:
            words = norm_type(r["type"], scalar)
            if words and all(w in BUILTIN_WORDS for w in words.split()):
                scalar[r["name"]] = words
            elif words in ("__builtin_va_list", "struct __va_list_tag*"):
                scalar[r["name"]] = "struct __va_list_tag *"
    BOOL_MACRO[0] = any(r["name"] == "bool" and r["body"].strip() == "_Bool" and r["params"] is None
                        for r in rows["macros"])
    PARAM_TYPEDEFS.clear()
    for _ in range(3):
        for r in rows["typedefs"]:
            words = norm_type(r["type"])
            if words == "__builtin_va_list":
                PARAM_TYPEDEFS[r["name"]] = ["struct", "__va_list_tag", "*"]
            elif words in PARAM_TYPEDEFS:
                PARAM_TYPEDEFS[r["name"]] = PARAM_TYPEDEFS[words]
            elif words and words.endswith("]"):          # typedef struct S name[1];  (jmp_buf, sigjmp_buf)
                PARAM_TYPEDEFS[r["name"]] = _adjust_param(_TOKEN.findall(words))
    merged_at = {(n, f, ln, c) for n, f, ln, c, t, s_, d, merged in clang["functions"] if merged}
    items["functions merged with a built-in prototype (T7)"] += len(merged_at)
    for kind in ("functions", "globals"):
        mine = []
        for r in rows[kind]:
            f = fix(r["file"])
            c = col_of(f, r["line"], r["col"])
            table = scalar if (kind == "functions" and (r["name"], f, r["line"], c) in merged_at) else None
            mine.append((r["name"], f, r["line"], c, norm_type(r["type"], table), r["storage"], r["definition"]))
        if kind == "functions":
            theirs = [(n, f, ln, c, norm_type(t, scalar if merged else None), s_, d)
                      for n, f, ln, c, t, s_, d, merged in clang["functions"]]
        else:
            theirs = [(n, f, ln, c, norm_type(t), s_, d) for n, f, ln, c, t, s_, d in clang["globals"]]
        items[kind] += len(theirs)
        mism += diff(kind, theirs, mine, None)
    # typedefs
    mine = []
    for r in rows["typedefs"]:
        f = fix(r["file"])
        mine.append((r["name"], f, r["line"], col_of(f, r["line"], r["col"]), norm_type(r["type"])))
    theirs = [(n, f, ln, c, norm_type(t)) for n, f, ln, c, t in clang["typedefs"]]
    items["typedefs"] += len(theirs)
    mism += diff("typedefs", theirs, mine, None)
    # structs / enums
    for kind in ("structs", "enums"):
        mine = []
        for r in rows[kind]:
            f = fix(r["file"])
            if kind == "structs":
                members = tuple((m["name"], m["line"], col_of(f, m["line"], m["col"]) if True else m["col"],
                                 norm_type(m["type"]), m["bit_width"]) for m in r["members"])
            else:
                members = tuple((m["name"], m["value"], m["line"], col_of(f, m["line"], m["col"]))
                                for m in r["members"])
            mine.append((r["kind"], "" if r["name"] == "(anonymous)" else r["name"], f, r["line"],
                         col_of(f, r["line"], r["col"]), r["definition"], members))
        theirs = []
        for tag, tname, f, ln, c, d, members in clang[kind]:
            if kind == "structs":
                members = tuple((n, l, c_, norm_type(t), w) for n, l, c_, t, w in members)
            theirs.append((tag, tname, f, ln, c, d, members))
        items[kind] += len(theirs)
        items[kind + " members"] += sum(len(t[6]) for t in theirs)
        mism += diff(kind, theirs, mine, None)
    # macros: -E -dD (name, file, line, params, body, #undef) + libclang column
    lc_col = {}
    for n, f, ln, c in lc_macros:
        lc_col.setdefault((n, f, ln), []).append(c)
    theirs = []
    for m in macros:
        cols = lc_col.get((m["name"], m["file"], m["line"]))
        theirs.append((m["name"], m["file"], m["line"], cols.pop(0) if cols else None,
                       None if m["params"] is None else tuple(m["params"]), tuple(m["body"]),
                       m["undef"]))
    leftover = [(n, f, ln) for (n, f, ln), cols in lc_col.items() if cols]
    mine = []
    for r in rows["macros"]:
        f = fix(r["file"])
        undef = None
        if r["undefined"]:
            uf, ul = r["undef_at"].rsplit(":", 1)
            undef = (fix(uf), int(ul))
        mine.append((r["name"], f, r["line"], col_of(f, r["line"], r["col"]) if r["col"] else r["col"],
                     None if r["params"] is None else tuple(r["params"]), tuple(pp_tokens(r["body"] or "")), undef))
    items["macros"] += len(theirs)
    mism += diff("macros", theirs, mine, None)
    if leftover:
        mism.append(("macros (libclang only)", sorted(leftover), []))
    # includes: GNU cpp (entered: line markers; every directive: -dI) with the rows; libclang for the column,
    # the operand's form and the file found, wherever Clang sees the same directive
    mine_entered, mine_directives, by_place = set(), set(), {}
    for r in rows["includes"]:
        includer, included = fix(r["file"]), fix(r["included"])
        if r["entered"] is not False:
            mine_entered.add((includer, included, r["line"]))
        mine_directives.add((includer, r["line"], r["directive"], r["name"]))
        by_place[(includer, r["line"], r["directive"])] = (
            col_of(includer, r["line"], r["col"]) if r.get("col") else None, included, r["header"],
            bool(r["angled"]))
    items["includes entered (gcc -E markers)"] += len(entered)
    mism += diff("includes (entered)", sorted(entered), sorted(mine_entered), None)
    items["includes directives (gcc -E -dI)"] += len(gcc_directives)
    mism += diff("includes (directives)", sorted(gcc_directives), sorted(mine_directives), None)
    theirs_lc, mine_lc = [], []
    for where, ln, c, included, display, tokens in sorted(set((w, l, c_, i, d, tuple(t))
                                                              for w, l, c_, i, d, t in lc_directives)):
        angled = any(t.startswith("<") for t in tokens[2:]) if len(tokens) > 2 else None
        directive = tokens[1] if len(tokens) > 1 else "include"
        found = by_place.get((where, ln, directive))
        # I1: the file an #include_next finds is GNU cpp's (compared with its markers above), not Clang's
        theirs_lc.append((where, ln, directive, c, None if directive == "include_next" else included, display,
                          angled))
        mine_lc.append((where, ln, directive) + ((found[0], None if directive == "include_next" else found[1],
                                                  found[2], found[3]) if found else (None, None, None, None)))
    items["includes (libclang: column, file, operand)"] += len(theirs_lc)
    mism += diff("includes (libclang)", theirs_lc, mine_lc, None)
    result["seconds"] = round(time.time() - started, 2)
    return result


def short(value, limit=300):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append")
    parser.add_argument("--file", action="append", help="only this .c (substring)")
    parser.add_argument("--show", type=int, default=20)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    import check_c_graph as check
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    jobs, excluded = [], defaultdict(int)
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for file in corpus["files"]:
            if args.file and not any(f in file for f in args.file):
                continue
            if file not in pp["files"]:
                excluded[name] += 1
                continue
            opath = check.oracle_path(name, corpus, file)
            if not json.loads(opath.read_text(encoding="utf-8"))["accepted"]:
                excluded[name] += 1
                continue
            jobs.append((name, file, str(opath), corpus))
    if args.limit:
        jobs = jobs[:args.limit]
    started = time.time()
    results = []
    for job in jobs:
        results.append(check_one(job))
        row = results[-1]
        flag = "FAIL" if row["failed"] else ("MISMATCH" if row["mismatches"] else "ok")
        print(f"[{len(results)}/{len(jobs)}] {flag} {Path(row['file']).name} {row['seconds']}s", file=sys.stderr, flush=True)
    items = Counter()
    for r in results:
        items.update(r["items"])
    print(f"target profile: {TARGET}")
    print(f"{'corpus':<30} {'files':>5} {'match':>5} {'mism.':>5} {'fail':>4} {'excl.':>5}")
    total_bad = 0
    for name in manifest["corpora"]:
        rows_ = [r for r in results if r["corpus"] == name]
        if not rows_:
            continue
        bad = sum(1 for r in rows_ if r["mismatches"])
        nc = sum(1 for r in rows_ if r["failed"])
        total_bad += bad + nc
        print(f"{name:<30} {len(rows_):>5} {len(rows_) - bad - nc:>5} {bad:>5} {nc:>4} {excluded[name]:>5}")
    shown = 0
    kinds = Counter()
    for r in results:
        for kind, only_clang, only_orion in r["mismatches"]:
            kinds[kind] += len(only_clang) + len(only_orion)
            if shown < args.show:
                print(f"  MISMATCH {r['file']} :: {kind}\n      clang only ({len(only_clang)}): "
                      f"{short(only_clang[:3])}\n      orion only ({len(only_orion)}): {short(only_orion[:3])}")
            shown += 1
    for r in results:
        if r["failed"]:
            print(f"  NOT COMPARABLE {r['file']}: {r['failed']}")
    mismatch_items = sum(kinds.values())
    print(f"mismatching items by list: {dict(kinds)}")
    print(f"items compared (all must be equal): {sum(items.values())} {dict(sorted(items.items()))}")
    print(f"files checked: {len(results)}  out of scope: {sum(excluded.values())}  "
          f"mismatching files: {sum(1 for r in results if r['mismatches'])}  failed: "
          f"{sum(1 for r in results if r['failed'])}  items compared: {sum(items.values())}  "
          f"mismatching items: {mismatch_items}  seconds: {time.time() - started:.1f}")
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
