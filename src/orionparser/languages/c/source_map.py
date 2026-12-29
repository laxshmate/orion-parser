"""Map C AST nodes back to the original sources (spec §4).

``analyze_c_unit`` preprocesses (with ``-dD``) and parses one translation unit and
returns a :class:`CUnit` that answers, for any node of its AST, where the node
came from: file / line / column in the unpreprocessed ``.c``/``.h``, the macros
that produced it, and the ``#if`` conditions that enable it. The AST itself is
the plain parser output; all extra data is held outside it, keyed by ``id()``.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import threading

from orionparser.core.encoding import read_file
from orionparser.languages.c_family import CParseError, source_diagnostic
from .pipeline import CPipeline
from .preprocess import unescape_marker_path


_NEWLINE = re.compile(r"\r\n|[\r\n]")
_MARKER = re.compile(r'#[ \t]*(\d+)[ \t]+"((?:[^"\\\r\n]|\\.)*)"((?:[ \t]+\d+)*)[ \t]*$')
_DEFINE = re.compile(r"#define[ \t]+([A-Za-z_$][\w$]*)(\(([^)]*)\))?(?:[ \t]+(.*))?$")
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*([A-Za-z_]\w*)?(.*)$", re.S)
_TOKEN = re.compile(r"""
    (?:u8|[LuU])?"(?:[^"\\]|\\.)*"?
  | [LuU]?'(?:[^'\\]|\\.)*'?
  | \.?\d(?:[eEpP][+-]|[\w.])*
  | [^\W\d]\w*
  | \.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|\#\#|<:|:>|<%|%>|%:
  | \S
""", re.X)
_IDENTIFIER = re.compile(r"[^\W\d]\w*")
_DEFINED = re.compile(r"defined\s*\(?\s*([A-Za-z_$][\w$]*)\s*\)?")
_BARE = re.compile(r"[A-Za-z_$][\w$]*")
_SEPARATOR = re.compile(r"[-=*_/]{3,}")
TEXT_LIMIT = 120


@dataclass
class Loc:
    file: str
    line: int
    col: int
    end_line: int
    in_system_header: bool
    from_macro: list[str]
    variants: list[str]
    text: str


@dataclass
class MacroDef:
    name: str
    params: list[str] | None
    body: str
    function_like: bool
    file: str
    line: int


@dataclass
class FileInfo:
    path: str
    inactive_regions: list[dict] = field(default_factory=list)
    includes: list[tuple[int, str]] = field(default_factory=list)
    # (line, included file key) -> {header, angled, skipped, directive, col}: what the recorded preprocessor
    # knows about each #include (empty for inferred input)
    include_info: dict = field(default_factory=dict)
    system: bool = False   # announced with flag 3 (a system header), even if no line of it survives


# -- #if condition normalization (same as Tri-View's lexer.ts) ---------------------
def normalize_condition(text):
    return re.sub(r"\s+", " ", text).strip()


def _wrapped(text):
    """True if ``text`` is ``( … )`` with the outer parentheses matching each other."""
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth = 0
    for index, char in enumerate(text):
        depth += char == "("
        depth -= char == ")"
        if depth == 0 and index < len(text) - 1:
            return False
    return True


def negate(cond):
    if cond.startswith("!") and _wrapped(cond[1:]):
        return cond[2:-1]
    if _BARE.fullmatch(cond):
        return "!" + cond
    if cond.startswith("!") and _BARE.fullmatch(cond[1:]):
        return cond[1:]
    return f"!({cond})"


def _if_condition(rest):
    match = _DEFINED.fullmatch(rest)
    return match[1] if match else rest


# -- comments ---------------------------------------------------------------------
def _strip_comments(text):
    """Return (text with comment characters blanked, [(start_line, end_line, raw, standalone)])."""
    out = list(text)
    comments = []
    index, line, length = 0, 1, len(text)
    line_start = 0
    while index < length:
        char = text[index]
        if char == "\n" or (char == "\r" and text[index + 1:index + 2] != "\n"):
            line += 1
            line_start = index + 1
            index += 1
        elif char in "\"'":
            close = index + 1
            while close < length and text[close] not in (char, "\n", "\r"):
                close += 2 if text[close] == "\\" else 1
            index = close + 1
        elif text.startswith("//", index) or text.startswith("/*", index):
            standalone = not text[line_start:index].strip()
            if text[index + 1] == "/":
                end = _NEWLINE.search(text, index)
                end = end.start() if end else length
            else:
                end = text.find("*/", index + 2)
                end = length if end < 0 else end + 2
            raw = text[index:end]
            end_line = line + len(_NEWLINE.findall(raw))
            comments.append((line, end_line, raw, standalone))
            for position in range(index, end):
                if text[position] not in "\r\n":
                    out[position] = " "
            if end_line != line:
                last = max(raw.rfind("\n"), raw.rfind("\r"))
                line_start = index + last + 1
            line = end_line
            index = end
        else:
            index += 1
    return "".join(out), comments


def _comment_lines(raw):
    if raw.startswith("//"):
        lines = [raw.lstrip("/")]
    else:
        lines = _NEWLINE.split(raw[2:-2] if raw.endswith("*/") else raw[2:])
    cleaned = []
    for line in lines:
        line = re.sub(r"\s+", " ", re.sub(r"\*+\s*$", "", re.sub(r"^\s*\*+", "", line))).strip()
        if line and not _SEPARATOR.fullmatch(line):
            cleaned.append(line)
    return cleaned


class _Original:
    """One unpreprocessed source file: lines, comments and #if structure."""

    def __init__(self, text):
        code, comments = _strip_comments(text)
        self.lines = _NEWLINE.split(text)
        self.code = _NEWLINE.split(code)
        # Adjacent standalone `//` lines form one comment block.
        blocks = []
        for start, end, raw, standalone in comments:
            if not standalone:
                continue
            previous = blocks[-1] if blocks else None
            if previous and raw.startswith("//") and previous[2][-1].startswith("//") and previous[1] + 1 == start:
                previous[1] = end
                previous[2].append(raw)
            else:
                blocks.append([start, end, [raw]])
        self.comments = blocks
        self.variants = None
        self.groups = []
        self.directive_lines = set()   # lines of preprocessing directives, continuation lines included

    def line(self, number):
        return self.lines[number - 1] if 1 <= number <= len(self.lines) else None

    def scan_conditions(self):
        """Per-line condition lists and the closed #if groups (spec §4.4)."""
        variants = [()] * (len(self.code) + 2)
        stack = []  # frames: {"seen": [...], "branches": [[line, cond, direct_lines]]}
        current = ()
        number = 1
        total = len(self.code)
        while number <= total:
            text = self.code[number - 1]
            first = number
            while text.endswith("\\") and number < total:
                number += 1
                text = text[:-1] + self.code[number - 1]
            match = _DIRECTIVE.match(text) if text.lstrip().startswith("#") else None
            name = match[1] if match else None
            rest = normalize_condition(match[2]) if match else ""
            if match:
                self.directive_lines.update(range(first, number + 1))
            for line in range(first, number + 1):
                variants[line] = current
            if name in {"if", "ifdef", "ifndef"}:
                cond = rest if name == "ifdef" else negate(rest) if name == "ifndef" else _if_condition(rest)
                stack.append({"seen": [cond], "branches": [[number, cond, []]]})
                current = current + (cond,)
            elif name in {"elif", "else"} and stack:
                frame = stack[-1]
                prior = [negate(c) for c in frame["seen"]]
                if name == "elif":
                    new = _if_condition(rest)
                    frame["seen"].append(new)
                    cond = " && ".join([*prior, new])
                else:
                    cond = " && ".join(prior)
                frame["branches"].append([number, cond, []])
                current = current[:-1] + (cond,)
            elif name == "endif" and stack:
                frame = stack.pop()
                self.groups.append((frame["branches"], number))
                current = current[:-1]
            elif stack and (name in {"define", "undef", "include", "pragma"} or (not match and text.strip())):
                stack[-1]["branches"][-1][2].extend(range(first, number + 1))
            number += 1
        self.variants = variants


@dataclass
class CUnit:
    path: Path
    root: Path
    ast: dict | None
    source: str
    preprocessor: dict
    macros: list[MacroDef]
    files: dict[str, FileInfo]
    positions: dict[int, tuple[int, int]]
    _alive: list = field(repr=False, default_factory=list)
    _tokens: dict = field(repr=False, default_factory=dict)
    _line_starts: list = field(repr=False, default_factory=list)
    _line_map: list = field(repr=False, default_factory=list)   # (file key, line, system) or None
    _originals: dict = field(repr=False, default_factory=dict)
    _local_paths: dict = field(repr=False, default_factory=dict)
    _active: dict = field(repr=False, default_factory=dict)
    _macro_names: set = field(repr=False, default_factory=set)
    _line_tokens: dict | None = field(repr=False, default=None)
    recorded: object = field(repr=False, default=None)   # recorded.Recorded with the built-in preprocessor
    provenance: str = "inferred"                           # "recorded" | "inferred" (spec §4)
    errors: list = field(repr=False, default_factory=list)          # recovery.RangeError (tolerant mode, spec §13)
    assumed_types: list = field(repr=False, default_factory=list)   # [{"name", "offset"}]
    gnu_extensions: bool = True            # the mode it was analyzed in (spec §12.1; the strict mode is False)
    tolerant: bool = False                 # tolerant mode (spec §13): the graph builder rejects nothing
    lenient: bool = False                  # Clang's lenient tier (spec §12.8, analyze_c_unit(lenient=True))

    def diagnostic(self, offset, message):
        """``file:line:col: message`` of a place in the preprocessed text, placed as a parse error is (the
        recorded original position, Clang's rule for tokens from macro expansions; spec §12.1.3)."""
        error = CParseError(self.source, offset, message)
        following = getattr(self, "following", {}).get((offset, message))
        if following is not None:           # (at the end of the token before the one at ``following``)
            error.after_previous = following
        text = source_diagnostic(self.source, self.path, error)
        result = getattr(self, "preprocess_result", None)
        if result is not None:
            text = _recorded_error_message(result, error, text)
        mount = _WSL_MOUNT.match(text)
        if mount and os.name == "nt":
            text = f"{mount[1].upper()}:/{mount[2]}"
        return text

    # -- original sources --------------------------------------------------------
    def original(self, file):
        if file not in self._originals:
            local = self._local_paths.get(file)
            try:
                self._originals[file] = _Original(read_file(local, prefer_utf8=True)) if local is not None else None
            except OSError:
                self._originals[file] = None
        return self._originals[file]

    def _conditions(self, file):
        original = self.original(file)
        if original is not None and original.variants is None:
            original.scan_conditions()
        return original

    # -- public queries ----------------------------------------------------------
    def variants_at(self, file, line):
        if self.recorded is not None:
            info = self.files.get(file)
            return self.recorded.variants_at(file, line, system=bool(info is not None and info.system))
        original = self._conditions(file)
        if original is None or not 0 <= line < len(original.variants):
            return []
        return list(original.variants[line])

    def doc_before(self, file, line):
        original = self.original(file)
        if original is None:
            return ""
        best = None
        for start, end, raws in original.comments:
            if line - 2 <= end < line and all(not original.code[n - 1].strip() for n in range(end + 1, line)):
                best = raws
        if best is None:
            return ""
        return "\n".join(text for raw in best for text in _comment_lines(raw))

    def span(self, node):
        return self.positions.get(id(node))

    def loc(self, node):
        span = self.positions.get(id(node))
        if span is None:
            return None
        start, end = span
        if self.recorded is not None:
            # the preprocessor's records (provenance "recorded", spec §12.13)
            rec = self.recorded
            i0, i1 = rec.first_at(start), rec.last_before(end)
            if i0 >= len(rec.tokens) or i1 < i0:
                return None

            def code_of(key):
                original = self.original(key)
                return original.code if original is not None else None
            file, line, col, end_line, system, stack, _, _, _ = rec.describe(i0, i1, code_of)
            return Loc(file=file, line=line, col=col, end_line=end_line, in_system_header=system,
                       from_macro=stack, variants=self.variants_at(file, line), text=self._text(start, end))
        first = bisect_right(self._line_starts, start) - 1
        last = bisect_right(self._line_starts, max(start, end - 1)) - 1
        mapped = self._line_map[first]
        if mapped is None:
            return None
        file, line, system = mapped
        info = self.files.get(file)
        if info is not None:
            # in a system header = the place where the node is seen is in one (see c_builder.loc_at)
            system = bool(info.system)
        tail = self._line_map[last]
        end_line = tail[1] if tail is not None and tail[0] == file else line
        col, macros = self._column(first, start, file, line)
        return Loc(file=file, line=line, col=col, end_line=end_line, in_system_header=system,
                   from_macro=macros, variants=self.variants_at(file, line), text=self._text(start, end))

    # -- helpers -----------------------------------------------------------------
    def _text(self, start, end):
        text = self.source[start:end]
        text = "\n".join(line for line in _NEWLINE.split(text) if not _MARKER.match(line))
        text = re.sub(r"\s+", " ", text).strip()
        return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT - 1] + "…"

    def _line_scan(self, file, line, code):
        """(tokens of an original line, indices of the parentheses of function-like macro calls) — cached.

        The parentheses of a function-like macro call produce no output token: they are never matched."""
        key = (file, line)
        cache = self.__dict__.setdefault("_line_scans", {})
        found = cache.get(key)
        if found is not None:
            return found
        if "_function_like" not in self.__dict__:
            self.__dict__["_function_like"] = {macro.name for macro in self.macros if macro.function_like}
        function_like = self.__dict__["_function_like"]
        matches = list(_TOKEN.finditer(code))
        call_parens = set()
        for index, match in enumerate(matches):
            if match[0] in function_like and index + 1 < len(matches) and matches[index + 1][0] == "(":
                depth = 0
                for inner in range(index + 1, len(matches)):
                    depth += matches[inner][0] == "("
                    depth -= matches[inner][0] == ")"
                    if depth == 0:
                        call_parens.update((index + 1, inner))
                        break
                else:
                    call_parens.add(index + 1)
        cache[key] = (matches, call_parens)
        return matches, call_parens

    def _column(self, out_line, offset, file, line):
        spelling = self._tokens.get(offset)
        original = self.original(file)
        if spelling is None or original is None:
            return 0, []
        if self._line_tokens is None:
            # grouped by the source line the output line maps to: GNU cpp breaks one source line over several
            # output lines around tokens of a system header's macro (`whence != SEEK_SET && whence != …`)
            grouped = {}
            for position in sorted(self._tokens):
                index = bisect_right(self._line_starts, position) - 1
                mapped = self._line_map[index] if index < len(self._line_map) else None
                grouped.setdefault(mapped[:2] if mapped is not None else ("", index), []).append(
                    (position, self._tokens[position]))
            self._line_tokens = grouped
        same = [position for position, text in self._line_tokens.get((file, line), ()) if text == spelling]
        rank = sum(1 for position in same if position < offset)
        text = original.line(line)
        if text is None:
            return 0, []
        code = original.code[line - 1]
        seen = 0
        names = []
        matches, call_parens = self._line_scan(file, line, code)
        bodies = self.__dict__.get("_body_words")
        if bodies is None:
            bodies = self.__dict__["_body_words"] = {m.name: set(_TOKEN.findall(m.body or "")) for m in self.macros}
        for index, match in enumerate(matches):
            if index in call_parens:
                continue
            if match[0] == spelling:
                if seen == rank:
                    if any(spelling in bodies.get(name, ()) for name in names):
                        # a macro earlier on the line also produces this spelling (`Z_NULL` → `0` before `x[0]`):
                        # which written occurrence it is cannot be told from the text — no column, not a wrong one
                        return 0, names
                    return match.start() + 1, []
                seen += 1
            if match[0] in self._macro_names and match[0] not in names:
                names.append(match[0])
        return 0, names


_ORDERING = threading.local()


# (the errors of `vector_size` among the declaration specifiers: of the specified type, not of the attributes)
_VECTOR_TYPE_ERROR = re.compile(r":\d+:\d+: (?:error: )?(?:vector size|zero vector size|invalid vector element type"
                                 r"|(?:ext_)?vector_(?:size|type) attribute requires)")


def _semantic_error_before(error, path, include_dirs, defines, root, gnu_extensions, options):
    """The message of the first constraint error the graph builder finds that Clang reports before the syntax
    error ``error`` (a CParseError on the preprocessed text), or None.

    Two analyses are built with the checks on, every error collected with the end of the construct it is about
    (graph.c_checks.SemanticChecks.reject): the text before the syntax error completed by the parser's tables
    (pipeline.completion: `int a[-1] = ;` → `int a[-1] = 0 ;`), so that a constraint error earlier in the same
    declaration or statement is seen, and the tolerant analysis (§13), which cuts the broken declaration or
    statement out, for when the completed text does not build.  An error counts if the construct it is about
    ends before the syntax error, as Clang's Sema acts on a construct once it is parsed."""
    from orionparser.graph.c_builder import build_c_graph
    if getattr(_ORDERING, "active", False):     # (not again inside its own analyses)
        return None
    found, literal = [], None           # (``literal``: the place of the literal the error is about)
    cut, completed = getattr(error, "cut", None), getattr(error, "completion", None)
    passes = [dict(tolerant=True)]
    if getattr(error, "pedantic", False):
        # (an extension Clang reports with -pedantic-errors and parses on: the whole text is read on past it,
        # extensions only collected, and a constraint error of a construct that ends before it comes first —
        # `enum { A = sizeof((char[]){ { "x" } }), B = sizeof((int[]){ }) };`: A's conversion error)
        passes.insert(0, dict(tolerant=False, _collect_pedantic=True, keep_undeclared=True))
        # (a syntax error later in the file stops that analysis: again on the text up to the end of the declaration
        # that holds the extension, the rest blank — audit8 R20)
        def through_declaration(source, at=error.offset):
            end = _declaration_end_after(source, at)
            return source[:end] + "".join(c if c in "\r\n" else " " for c in source[end:])
        passes.insert(1, dict(tolerant=False, _collect_pedantic=True, keep_undeclared=True,
                              edit_preprocessed=through_declaration))
    if cut is not None and completed is not None:
        def edit(source, cut=cut, completed=completed):
            tail = f" int {completed.removeprefix('0 ').removeprefix('int ')} " if _attributes_alone(source, cut) else f" {completed} "
            rest = source[cut:]
            for at, length in getattr(error, "refused", ()):        # (a specifier that is no other's error)
                source = source[:at] + " " * length + source[at + length:]
            if len(rest) > len(tail):       # (the same length: the line map stays as it is)
                tail += "".join(c if c in "\r\n" else " " for c in rest[len(tail):])
            return source[:cut] + tail
        edit.unchanged_before = cut         # (the places before it are the file's)
        passes.insert(0, dict(tolerant=False, edit_preprocessed=edit, _collect_pedantic=True, keep_undeclared=True))
    elif cut is None:
        as_zero = _zero_literal_edit(error)
        if as_zero is not None:
            literal = as_zero.literal
            passes.insert(0, dict(tolerant=False, edit_preprocessed=as_zero, _collect_pedantic=True,
                                  keep_undeclared=True))
    if getattr(error, "pending_flush", False) or getattr(error, "message", "").startswith("call to undeclared function"):
        # (an undeclared identifier: the text parses, the identifier kept — a syntax error may come later, then
        # through the end of its declaration; audit9 Zc)
        def typo_declaration(source, at=error.offset):
            end = _declaration_end_after(source, at)
            return source[:end] + "".join(c if c in "\r\n" else " " for c in source[end:])
        passes[:0] = [dict(tolerant=False, _collect_pedantic=True, keep_undeclared=True),
                      dict(tolerant=False, _collect_pedantic=True, keep_undeclared=True,
                           edit_preprocessed=typo_declaration)]
    if getattr(error, "knr", False):
        # (a parameter declaration of a K&R definition: the declarations through this one, then an empty body — the
        # definition may have none, or an error of its own; audit9 Zc)
        def closed_definition(source, at=getattr(error, "process_at", error.offset)):
            if source.startswith("{", at):
                return source               # (the body is reached: complete)
            # (reported between two declarations: those before it)
            end = at if source[:at].rstrip().endswith(";") else _declaration_end_after(source, at)
            body = " { } " if end < len(source) or source.endswith(";") else " ; { } "
            rest = "".join(c if c in "\r\n" else " " for c in source[end:])
            return source[:end] + body + rest[len(body):]
        passes.insert(0, dict(tolerant=False, _collect_pedantic=True, keep_undeclared=True,
                              edit_preprocessed=closed_definition))
    # (-Wstrict-prototypes is reported while the declarator is parsed, at its `(`: the redeclaration checks of Sema
    # — a builtin's definition, a redefinition, conflicting types, a different kind of symbol — come after it,
    # though they stand at the name just before the `(`; audit9 P)
    proto = getattr(error, "pedantic", False) and "without a prototype" in str(error)
    # (implicit int is reported as Sema converts the declaration specifiers, before it builds the function type
    # of the declarator: the __fp16 parameter / return value errors come after it — `f(__fp16 x) {`; audit9 Y)
    implicit = getattr(error, "implicit_int", False)
    later_errors = 0
    for extra in passes:
        _ORDERING.active = True
        try:
            unit = _analyze_c_unit(path, include_dirs, defines, root, gnu_extensions, **{**options, **extra})
            unit.force_checks = True
            unit.collected_semantic = []
            complete = False
            try:
                build_c_graph(unit, root=root)
                complete = True
            except Exception:
                pass
        except Exception as stop:   # (the analysis may still stop, at the preprocessor or the completion: nothing)
            earlier = getattr(stop, "__cause__", None)
            if getattr(error, "acts_first", False) and hasattr(extra.get("edit_preprocessed"), "unchanged_before") \
                    and isinstance(earlier, CParseError) and earlier.offset < cut \
                    and getattr(earlier, "raised_at", 0) <= cut + 1 \
                    and not getattr(earlier, "pending_flush", False):
                # (what stands before the syntax error is complete, and the parser finds an error of its Sema:
                # `static int x(void) 5` in a block; audit9 Zc)
                return str(stop)
            zero = extra.get("edit_preprocessed") if literal is not None else None
            if hasattr(zero, "literal") and isinstance(earlier, CParseError) \
                    and getattr(earlier, "completion", None) is not None:
                # (the literal read as `0`, a syntax error follows: `sizeof(__attribute__((aligned(y.m))) T 08)`)
                def completed_zero(source, zero=zero, at=earlier.cut, completed=earlier.completion):
                    text = zero(source)
                    tail = (f" int {completed.removeprefix('0 ').removeprefix('int ')} " if _attributes_alone(text, at)
                            else f" {completed} ").ljust(len(source) - at)
                    return text[:at] + tail + "".join(c if c in "\r\n" else " " for c in source[at + len(tail):])
                completed_zero.unchanged_before = literal
                passes.insert(passes.index(extra) + 1, {**extra, "edit_preprocessed": completed_zero})
            elif (literal is not None or getattr(error, "pending_flush", False) or getattr(error, "pedantic", False)
                  or getattr(error, "message", "").startswith("call to undeclared function")) \
                    and isinstance(earlier, CParseError) and later_errors < 4 \
                    and (earlier.offset > error.offset or getattr(earlier, "refused", None)
                         or getattr(earlier, "raised_at", -1) >= getattr(error, "raised_at", earlier.offset + 1)):
                # (the parser stops again after the undeclared identifier, in the same declaration: `struct { int a[-1];
                # int b[u]; int c : 08; };` — that error is read past too; spec 12.22.25 M8)
                later_errors += 1
                past = _past_error(earlier, extra.get("edit_preprocessed"))
                if past is not None:
                    passes.insert(passes.index(extra) + 1, {**extra, "edit_preprocessed": past})
            continue
        finally:
            _ORDERING.active = False
        # (an error Clang reports at the end of a declarator — implicit int — is processed there: ``process_at``;
        # an undeclared identifier inside an expression is a delayed typo, reported when its full expression — an
        # initializer's element — is complete: the Sema of the constructs that end before then comes first, such
        # as a designated initializer's designators — audit8 R18)
        # (an undeclared identifier is reported at the end of its own full expression, wherever the error stands that
        # made the parser notice it — `int b = u; int c[-1]; int g();`: `u`; audit9 Zg)
        limit = error.offset if getattr(error, "pending_flush", False) else \
            max(error.offset, getattr(error, "process_at", error.offset))
        typo_limit = limit
        if getattr(error, "pending_flush", False) and getattr(error, "source_text", None) is not None:
            typo_limit = getattr(error, "typo_end", None) or _full_expression_end(error.source_text, error.offset)
            typo_limit = max(limit, _attribute_after(error.source_text, error.offset, typo_limit))
        # (the declarator Clang's Sema has not acted on when it reports the error — implicit int comes as it converts
        # the declarator's specifiers, a K&R function's declarator waits for its parameter declarations: the errors
        # of that declarator's own Sema come later, though they stand before; audit9 Z)
        unacted, begins = getattr(error, "unacted", ()), getattr(error, "begins", None)
        acted_from, later = getattr(error, "acted_from", None), getattr(error, "later", None)
        type_name = getattr(error, "type_name", None)
        # (what stands before the syntax error is complete, and the parser finds an error of its Sema: `static int
        # x(void) 5` in a block; audit9 Zc)
        first = next(iter(getattr(unit, "collected_checks", ())), None) if getattr(error, "acts_first", False) \
            and hasattr(extra.get("edit_preprocessed"), "unchanged_before") else None
        if first is not None and first[0].offset < cut and getattr(first[0], "raised_at", 0) <= cut + 1:
            unacted = set(unacted) | set(getattr(first[0], "unacted", ()))
            acted_from = getattr(first[0], "acted_from", None)
        else:
            first = None
        for at, until, message, early, start, acting, whole in unit.collected_semantic:
            specified = isinstance(acting, tuple) and acting[0] == "specifiers"
            if at is not None and at > error.offset and re.search(r"'(?:regparm|vector_size|ext_vector_type)' ", message) \
                    and getattr(error, "message", "").startswith("'void' must be the first") and not (
                        specified and isinstance(acting[1], int) and (acting[1] > error.offset or acting[1] > getattr(
                            error, "acted_from", acting[1]))):
                continue                # (written after the parameter list: made with it, once its parameters are read)
            if specified and acted_from is None and at is not None and isinstance(acting[1], int) and at > acting[1] \
                    and getattr(error, "after_specified", False) and "'regparm'" in message:
                continue                # (written after the name: it goes to the specified type once that is made)
            if specified and (acted_from is not None or getattr(error, "after_specified", False)) or isinstance(acting, tuple) and acting[0] == "later" \
                    and acting[1] not in unacted and at is not None and acting[1] is not None and at < acting[1] \
                    and _VECTOR_TYPE_ERROR.search(message):
                pass                    # (the specified type is made before the declarator's chunks)
            elif acting is not None and (acting in unacted or isinstance(acting, tuple) and acting[1] in unacted) \
                    and not (acted_from is not None and not isinstance(acting, tuple) and at >= acted_from) \
                    and not (getattr(error, "type_made", False)
                             and ("'regparm'" in message or _VECTOR_TYPE_ERROR.search(message))):
                continue            # (`regparm` is of the type, which is made before a function specifier is looked at)
            if begins is not None and at is not None and at >= begins and not (
                    acting is None and start is not None and until is not None and until <= error.offset):
                continue                # (but for an expression that is complete: `_Alignas(sizeof(struct q)) u x;`)
            if (acted_from is not None or ("later", None) in unacted or type_name is not None) and start is not None and until is not None \
                    and acting is None and not _TYPE_NAME_ERROR.search(message) \
                    and start <= error.offset < until:
                continue                # (what holds the declarator is acted on after it: `_Alignas(int (void, int))`)
            if (acted_from is not None or getattr(error, "message", "").startswith((
                    "'void' must be the first", "argument may not have 'void'"))) and start is not None and until is not None \
                    and start <= error.offset < until and "'regparm'" in message and not specified:
                continue                # (made with the function chunk: `(int __attribute__((regparm())) (int, void))1`)
            if acting is None and start is not None and until is not None and start <= error.offset < until \
                    and _TYPE_NAME_ERROR.search(message) and re.match(
                        r"GNU extension \((?:complex integer|plain '_Complex|duplicate)", getattr(error, "message", "")):
                continue                # (the specifiers of a type name are finished before its type is made)
            if type_name is not None and at is not None and at >= type_name[0] and not (
                    acted_from is not None and at >= acted_from) \
                    and _TYPE_NAME_ERROR.search(message) and (at < type_name[1] or not _opened(
                        error.source_text or "", type_name[1], at)):
                continue                # (the type of a type name whose `)` is missing; spec 12.22.23 K5)
            if at is not None and at > error.offset and "variable has incomplete type" in message \
                    and getattr(error, "message", "").startswith("illegal storage class on function"):
                continue                # (CheckParmsForFunctionDef: once the function is declared)
            if message.split(": ", 1)[-1].startswith("static assertion failed") and at is not None and error.source_text \
                    and _in_parentheses_after(error.source_text, at, error.offset):
                continue                # (the error is in the `_Static_assert( )` itself)
            if at is not None and at < error.offset and "with tag type that does not match" in message \
                    and (error.source_text or "")[at:error.offset].strip() in ("struct", "union", "enum"):
                continue                # (`enum [[]] s x;`: the tag is not read)
            if at is not None and at == getattr(error, "declared_tag", None) and "with tag type that does not match" in message:
                continue                # (`void h(enum s;)`: a `;` ends it, not the text it is completed with)
            if later is not None and at is not None and later[0] <= at < later[1] and acting is not None:
                continue
            if "duplicate case value" in message and getattr(error, "message", "").startswith("multiple default labels"):
                continue                # (ActOnFinishSwitchStmt: the labels are walked first, then the values sorted)
            name_at = acting[1] if isinstance(acting, tuple) else acting
            if isinstance(name_at, int) and name_at > typo_limit - bool(getattr(error, "pending_flush", False)) and (start is None or isinstance(acting, tuple)):
                # (a declarator whose name is not read yet — not an expression in its specifiers: audit9 Zc)
                continue
            if name_at is not None and name_at == getattr(error, "process_at", None) != error.offset and start is None:
                continue                # (the name is the token read next: `int f(a) _Alignas(8) typedef a;`)
            # (a construct that holds the undeclared identifier is acted on after the typo is reported, unless
            # Clang checks it first: ``early``)
            at_once = "call to undeclared function" in message      # (as its `(` is read, not once the call is)
            if literal is not None and whole is not None and until is not None and whole <= literal < until \
                    and not at_once:
                continue                        # (it holds the literal: `if ((I4)5.xx)`)
            if literal is not None and until is not None and until <= literal and _TYPE_NAME_ERROR.search(message) \
                    and _in_attributes_after(error.source_text, until, literal):
                continue                        # (the attributes after a type name are read before its type is made)
            if literal is not None and at is not None and not at_once \
                    and not hasattr(extra.get("edit_preprocessed"), "literal") \
                    and _argument_begin(error.source_text, literal) <= at < literal:
                continue                        # (the text of the attribute's argument with the literal in it: not read)
            if literal is not None and at is not None and "with tag type that does not match" in message \
                    and _in_tag_attribute(error.source_text, at, literal):
                continue                        # (`enum __attribute__((aligned(08))) s x;`: the tag is not read)
            if literal is not None and at is not None and _TYPE_NAME_ERROR.search(message) \
                    and _attribute_begin(error.source_text, literal) <= at < literal:
                continue                        # (the type is made once all of the attribute is read)
            if literal is not None and isinstance(name_at, int) and name_at < literal \
                    and _in_declarator_attribute(error.source_text, name_at, literal):
                continue                        # (`int a[-1] __attribute__((aligned(08)))`: read with the declarator)
            if literal is not None and not getattr(error, "pedantic", False) and isinstance(name_at, int) \
                    and name_at < literal and _declarator_open(error.source_text, name_at, literal):
                continue                        # (`int a[1.5.2]`: the lexer is one token ahead of the parser)
            if getattr(error, "pending_flush", False) and isinstance(name_at, int) and name_at < error.offset \
                    and _declarator_open(error.source_text or "", name_at, error.offset):
                continue                        # (a typo in a bound is corrected as its `]` is read)
            if until is not None and getattr(error, "message", "").startswith("GNU extension (zero size array)") \
                    and "size of array has non-integer type" in message and _next_bound(
                        error.source_text or "", until, error.offset):
                continue                        # (`int a[1.5][0]`: the array nearer to the name is made later)
            operand = getattr(error, "operand", None)
            if operand is not None and start is not None and until is not None and start < operand < until:
                continue                        # (an operator whose last operand is read)
            holds = start is not None and until is not None and start <= error.offset < until
            chunked = getattr(error, "message", "").startswith(
                ("'void' must be the first", "array qualifiers and static require"))
            if holds and chunked and at is not None and _in_first_parentheses(error.source_text or "", start, error.offset) \
                    and (at < error.offset and (specified or _VECTOR_TYPE_ERROR.search(message)
                                                or "'regparm' parameter must" in message)
                         or at > error.offset and _TYPE_NAME_ERROR.search(message)):
                until = holds = False           # (both of the type of a cast: what is farther from the name is made first)
            bound = typo_limit if early or not holds else limit
            if at is not None and at < bound and until is not None and until <= bound:
                if proto and re.fullmatch(r"[A-Za-z_$][\w$]*\s*", unit.source[at:error.offset]):
                    continue            # (an error about the name `f` of `f(`: Sema acts on it after the declarator)
                if implicit and "cannot have __fp16 type" in message and at >= error.offset:
                    continue
                found.append((at, message, start, until, specified, acting))
        if not found and first is not None:
            return first[1]
        if found or (complete and (unacted or literal is not None or getattr(error, "pedantic", False)) and not extra.get("tolerant")):
            break               # (complete: the declarator was read as a whole, the tolerant analysis cuts it)
    return _first_found(found, error.source_text or "")


# (the errors of GetFullTypeForDeclarator, for a type name)
_TYPE_NAME_ERROR = re.compile(r": (?:'void' must be the first|'type name' declared as|array size|size of array|zero size|array is too large|array has|function cannot return|"
                              r"_Atomic cannot|__\w+ is not supported on this target|invalid vector|vector.size|'\w*vector\w*' attribute|'regparm'|zero vector)")


def _in_attributes_after(source, at, offset):
    """``offset`` is in the GNU attributes written right after ``at`` (not after a `[ ]`: none belong to the type name
    there, which is made before what follows it is read)."""
    end = len(source[:at].rstrip())
    if source[end - 1:end] == "]":
        return False
    if source[end - 1:end] == ")":
        depth, begin = 0, end - 1               # (nor after a parameter list or `(*)`: only after `__typeof__( )` …)
        while begin > 0:
            depth += {")": 1, "(": -1}.get(source[begin], 0)
            if not depth:
                break
            begin -= 1
        word = len(source[:begin].rstrip())
        start = word
        while start > 0 and (source[start - 1].isalnum() or source[start - 1] == "_"):
            start -= 1
        if source[start:word].strip("_") not in ("typeof", "Atomic", "Alignas", "attribute"):
            return False
    while True:
        while source[at:at + 1].isspace():
            at += 1
        if at > offset or not source.startswith("__attribute", at):
            return False
        if _in_parentheses_after(source, at, offset):
            return True
        depth = 0
        while at < offset:
            depth += {"(": 1, ")": -1}.get(source[at], 0)
            at += 1
            if source[at - 1] == ")" and not depth:
                break


def _in_parentheses_after(source, at, offset):
    """``offset`` is inside the parentheses ``at`` stands in, or the first opened after it."""
    depth = 0
    for i in range(at, offset):
        if source[i] in "([{":
            depth += 1
        elif source[i] in ")]}":
            depth -= 1
            if depth <= 0:
                return False
        elif source[i] == ";" and not depth:
            return False
    return offset > at


def _opened(source, start, end):
    """A parameter list or the body of a tag opened in [start, end) is open at ``end`` (not a parenthesized declarator, not
    the attribute that holds ``end``)."""
    end, opened = _attribute_begin(source, end), []
    for i in range(start, end):
        if source[i] in "({":
            opened.append(source[i] == "{" or not source[i + 1:].lstrip().startswith(("*", "(")))
        elif source[i] in ")}" and opened:
            opened.pop()
    return any(opened)


def _made_later(source, acting, at):
    """What is wrong with the declarator ``acting`` (the place of its name, or with it) is found after the expression at
    ``at``: that is written before the name, or in the declarator (not after its end: `(struct { int a[-1]; } *)y.m`)."""
    name_at = acting[1] if isinstance(acting, tuple) else acting
    return acting is not None and (not isinstance(name_at, int) or name_at > at or _declarator_open(source, name_at, at))


_BOUND_ERROR = re.compile(r": (?:size of array has non-integer type|'[^']*' declared as an array with a negative size|array "
                          r"size is negative|zero size arrays|array is too large)")


def _in_first_parentheses(source, start, offset):
    """``offset`` is in the parentheses that begin at ``start`` (the type name of a cast, not its operand); also when
    there are none there."""
    if not source.startswith("(", start):
        return True
    depth = 0
    for at in range(start, offset):
        depth += {"(": 1, ")": -1}.get(source[at], 0)
        if not depth:
            return False
    return True


def _next_bound(source, until, offset):
    """``offset`` is the size of an array declarator in one of the `[ ]` right after the one whose size ends at ``until``."""
    at, depth = until, 1
    while at < offset:
        c = source[at]
        depth += {"[": 1, "(": 1, "]": -1, ")": -1}.get(c, 0)
        if depth < 0 or not depth and c != "]" and not c.isspace():
            return False
        at += 1
    return depth == 1


def _first_found(found, source=""):
    """The first error found: the builder checks in Clang's order — `int a[1][] = 0;` has the element type's error
    (GetTypeForDeclarator) before the initializer's, though the initializer's is at the name, earlier (audit8 R20)."""
    if not found:
        return None
    first = found[0]
    for item in found[1:]:
        # (two expressions: the one that ends before the other starts was acted on first, whatever the order the
        # builder makes their nodes in — a `typeof` operand comes after the initializer there; audit9 Zc)
        if item[2] is not None and first[2] is not None and item[3] <= first[2] and not item[4] \
                and "_Atomic cannot be applied" not in item[1] and not _VECTOR_TYPE_ERROR.search(item[1]) \
                and not (first[5] is None and _made_later(source, item[5], first[2])) \
                and not (item[5] is not None and item[5] == first[5] and _BOUND_ERROR.search(item[1])
                         and _BOUND_ERROR.search(first[1])):        # (the bounds of one declarator: the last first)
            # (but for what is made with the declarator, after its bounds and the width of a bit-field are read)
            first = item
    return _Found(first[1], first[0])


class _Found(str):
    """A message with the offset (``at``) of what it is about in the preprocessed text."""

    def __new__(cls, message, at):
        made = super().__new__(cls, message)
        made.at = at
        return made


def _zero_literal_edit(error):
    """For an error at a literal Clang's lexer or literal parser rejects (`0x`, a character constant too large —
    Clang reports at the suffix, the literal starts before it): an edit of the text that reads the literal as `0`,
    so that the rest of its declaration, which Clang acted on first, is built (audit8 R12); else None."""
    source_text = getattr(error, "source_text", None)
    if source_text is None:
        return None
    begin = error.offset
    while begin > 0 and (source_text[begin - 1].isalnum() or source_text[begin - 1] in "_."):
        begin -= 1
    literal = re.compile(r"""(?:u8|[uUL])?'(?:[^'\\\n]|\\.)*'?|\.?[0-9](?:[eEpP][+-]|[0-9A-Za-z_.])*""").match(
        source_text, begin if source_text[begin:begin + 1].isdigit() else error.offset)
    if literal is None or not literal.start() <= error.offset < literal.end():
        return None

    def as_zero(source, at=literal.start(), end=literal.end()):
        return source[:at] + "0" + " " * (end - at - 1) + source[end:]
    as_zero.literal = literal.start()
    return as_zero


def _past_error(error, before=None):
    """An edit of the text (after the edit ``before``) that reads on past the parser's ``error``: the literal it refuses is
    `0`, or the text is cut there and completed; None when neither is known."""
    at, completed, refused = (getattr(error, name, None) for name in ("cut", "completion", "refused"))
    as_zero = _zero_literal_edit(error) if at is None or completed is None else None
    if as_zero is None and (at is None or completed is None):
        return None

    def past(source):
        text = before(source) if before is not None else source
        if as_zero is not None:
            return as_zero(text)
        for start, length in refused or ():             # (a specifier that is no other's error)
            text = text[:start] + " " * length + text[start + length:]
        rest = text[at:]
        tail = f" {completed} "
        return text[:at] + tail + "".join(c if c in "\r\n" else " " for c in rest[len(tail):])
    if hasattr(before, "literal"):
        past.literal = before.literal
    return past


def _attribute_after(source, offset, end):
    """The offset of the first `__attribute__` in [offset, end) outside the brackets opened after ``offset``, or
    ``end``: the expression at ``offset`` ends before it (`int x : u __attribute__((…))`, `int x[u] __attribute__((…))`;
    spec 12.22.22)."""
    at = source.find("__attribute", offset, end)
    while at >= 0:
        between = source[offset:at]
        if between.count("(") == between.count(")") and "," in between:
            return end                      # (of another argument: `__builtin_va_arg(u, int __attribute__((…)))`)
        if between.count("(") <= between.count(")") and between.count("[") <= between.count("]") \
                and between.count("{") <= between.count("}"):
            return at
        at = source.find("__attribute", at + 1, end)
    return end


def _attributes_alone(source, end):
    """What stands before ``end`` is a `(` and attributes only: a type name that lacks its type (`sizeof(__attribute__((
    aligned(y.m))) 1)`)."""
    at, found = len(source[:end].rstrip()), False
    while source[at - 1:at] == ")":
        depth, i = 0, at
        while i > 0:
            i -= 1
            depth += {")": 1, "(": -1}.get(source[i], 0)
            if not depth:
                break
        before = re.search(r"__attribute(?:__)?\s*\Z", source[:i])
        if before is None:
            return False
        at, found = len(source[:before.start()].rstrip()), True
    return found and source[at - 1:at] == "("


def _attribute_begin(source, offset):
    """The offset of the `__attribute__` whose parentheses hold ``offset``, or ``offset``."""
    begin = source.rfind("__attribute", 0, offset)
    if begin < 0:
        return offset
    depth, opened = 0, False
    for c in source[begin:offset]:
        if c == "(":
            depth, opened = depth + 1, True
        elif c == ")":
            depth -= 1
            if not depth:
                return offset               # (it is closed before)
    return begin if opened and depth > 0 else offset


def _argument_begin(source, offset):
    """Where the argument of a GNU attribute that holds ``offset`` begins (`aligned(*x), aligned(08)`: the ones before
    it are read), or ``offset`` outside an attribute; spec 12.22.23 K9."""
    begin = at = _attribute_begin(source, offset)
    if begin == offset:
        return offset
    depth = 0
    for i in range(begin, offset):
        c = source[i]
        if c in "([{":
            depth += 1
            at = i + 1 if depth <= 3 else at
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth <= 3:
            at = i + 1
    return at


def _declarator_open(source, name_at, offset):
    """A bracket opened after the declarator's name at ``name_at`` is open at ``offset``, before its initializer, the next
    declarator or a body; or the width of a bit-field is read there."""
    depth, width = 0, False
    for c in source[name_at:offset]:
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
            if depth < 0:
                # (the parenthesis around the name, `(*a)[u]`; that of the parameter list it stands in: it is acted on)
                opening = source.rfind("(", 0, name_at)
                if opening < 0 or not re.fullmatch(r"[*\s]*", source[opening + 1:name_at]):
                    return False
                name_at, depth = opening, 0
        elif depth == 0 and c in ",;={}":
            return False
        elif depth == 0 and c == ":":
            width = True
    return depth > 0 or width


def _in_declarator_attribute(source, name_at, offset):
    """Is ``offset`` in the arguments of a GNU attribute written after the declarator whose name is at ``name_at``
    (before its initializer, the next declarator, a body)?  Clang reads them before Sema acts on the declarator."""
    begin = _attribute_begin(source, offset)
    if not name_at <= begin < offset:
        return False
    depth = 0
    for c in source[name_at:begin]:
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif depth == 0 and c in ",;={}":
            return False
        if depth < 0:
            # (`(*a)[-1]`: the parenthesis of the declarator itself, not that of a parameter list)
            opening = source.rfind("(", 0, name_at)
            if c != ")" or opening < 0 or not re.fullmatch(r"[*\s]*", source[opening + 1:name_at]):
                return False
            name_at, depth = opening, 0
    return depth == 0


def _in_tag_attribute(source, at, offset):
    """Is ``offset`` in the attributes between the `struct` / `union` / `enum` at ``at`` and its tag?"""
    begin = _attribute_begin(source, offset)
    head = re.match(r"(?:struct|union|enum)\b", source[at:])
    if head is None or not at < begin < offset:
        return False
    depth, between = 0, []
    for c in source[at + head.end():begin]:
        depth -= c == ")"
        between.append(" " if depth or c == ")" else c)
        depth += c == "("
    return depth == 0 and re.fullmatch(r"(?:\s|\(|__attribute(?:__)?\b)*", "".join(between)) is not None


def _declaration_end_after(source, offset):
    """The offset just after the top-level `;` or `}` that ends the declaration holding ``offset`` (strings,
    character constants and line markers skipped), or the end of the text."""
    depth, at, n = 0, 0, len(source)
    body = False                # (the outermost `{` opens a function body: after a `)` or a K&R `;`)
    last = ""                   # (the last significant character)
    while at < n:
        c = source[at]
        if c == "#" and (at == 0 or source[at - 1] in "\r\n"):
            newline = source.find("\n", at)
            at = n if newline < 0 else newline + 1
            continue
        if c in "\"'":
            close = at + 1
            while close < n and source[close] != c and source[close] not in "\r\n":
                close += 2 if source[close] == "\\" else 1
            at = close + 1
            last = c
            continue
        if c in "([{":
            if c == "{" and depth == 0:
                body = last in (")", ";")
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
            if c == "}" and depth == 0 and body and at >= offset:
                return at + 1
        elif c == ";" and depth == 0 and at >= offset:
            return at + 1
        if not c.isspace():
            last = c
        at += 1
    return n


def _full_expression_end(source, offset):
    """The offset where the expression holding the token at ``offset`` ends: the first `,` / `;` outside the
    brackets opened after it, or a closing bracket opened before it."""
    depth, at, n = 0, offset, len(source)
    while at < n:
        c = source[at]
        if c in "\"'":
            end = at + 1
            while end < n and source[end] != c:
                end += 2 if source[end] == "\\" else 1
            at = end + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return at
            depth -= 1
        elif c in ",;" and depth == 0:
            return at
        at += 1
    return n


def _place_of(message):
    """(normalized file, line, col) of a ``file:line:col: …`` message, or None."""
    m = re.match(r"(.*?):(\d+):(\d+): ", message)
    if m is None:
        return None
    return os.path.normcase(os.path.abspath(m[1])), int(m[2]), int(m[3])


def _error_before_preprocessing_error(pp_message, path, include_dirs, defines, root, gnu_extensions, options):
    """The message of an error Clang reports before the preprocessing error ``pp_message``, or None.  Clang
    preprocesses as it parses (one pass): a syntax error, or a constraint error of a construct that ends, earlier
    in the text comes first (a macro called with too many arguments after a broken declaration: the declaration).
    The text is preprocessed again going on after errors (the built-in preprocessor's tolerant mode) and parsed
    and built as usual; an error counts if the token that raised it stands before the preprocessing error."""
    from orionparser.graph.c_builder import build_c_graph
    if getattr(_ORDERING, "preprocessing", False) or getattr(_ORDERING, "active", False):
        return None
    pp_place = _place_of(pp_message)
    if pp_place is None:
        return None
    _ORDERING.preprocessing, unit = True, None
    try:
        try:
            unit = _analyze_c_unit(path, include_dirs, defines, root, gnu_extensions, _tolerant_preprocessing=True,
                                   **options)
            build_c_graph(unit, root=root)
            return None
        except ValueError as error:
            message = str(error)
            place = getattr(error, "trigger", None) or _place_of(message)
            index, pp_index = getattr(error, "trigger_index", None), getattr(error, "pp_index", None)
            result = getattr(unit, "preprocess_result", None)
            if index is None and result is not None and isinstance(getattr(error, "offset", None), int):
                # (the graph builder's: at a token of the expansion of the macro the preprocessing error is about)
                from bisect import bisect_right
                failing = ("error",) if gnu_extensions else ("error", "pedwarn")
                first = next((d.out_index for d in result.diagnostics if d.severity in failing), None)
                # (a literal that is not closed is found as its line is read here, at its own place by Clang)
                if first is not None and "missing terminating" not in pp_message \
                        and bisect_right(result.offsets, error.offset) - 1 >= first:
                    return None
            result = result or getattr(error, "preprocessed", None)
            if result is not None and "no previous prototype for function" in message \
                    and isinstance(getattr(error, "offset", None), int):
                # (-Wmissing-prototypes: ActOnFinishFunctionBody, once the `}` of the body is read)
                from bisect import bisect_right
                after = _after_body(result.tokens, bisect_right(result.offsets, error.offset) - 1)
                if after is not None and (after.line, after.col) >= tuple(pp_place[1:]):
                    return None
            if result is not None and "with tag type that does not match" in message \
                    and isinstance(getattr(error, "offset", None), int):
                # (a tag is acted on once the token after it is read: `enum s 'ab;`)
                from bisect import bisect_right
                after = _after_tag(result.tokens, bisect_right(result.offsets, error.offset) - 1)
                token = result.tokens[after] if after < len(result.tokens) else None
                if token is not None and (token.line, token.col) >= tuple(pp_place[1:]):
                    return None
        except Exception:
            return None
    finally:
        _ORDERING.preprocessing = False
    if index is not None and pp_index is not None:
        # a syntax error: Clang's order is the order of processing - the parser's error comes first when the token
        # it stopped at was output before the preprocessor raised its error (a preprocessing error raised while
        # a macro invocation is read comes before an error at a token of that expansion: audit6 R27)
        return message if index < pp_index else None
    if place is None or place[0] != pp_place[0] or place[1:] >= pp_place[1:]:
        return None
    return message


def _after_body(tokens, at):
    """The `}` of the first `{ }` after ``tokens[at]``, or None."""
    depth = 0
    for token in tokens[max(at, 0):]:
        depth += {"{": 1, "}": -1}.get(token.text, 0)
        if token.text == "}" and depth <= 0:
            return token
    return None


def _after_tag(tokens, at):
    """The index of the last token Clang has read when it acts on the tag whose `struct` / `union` / `enum` is ``tokens[at]``:
    the one after the name, and after the `:` of an enumeration (`enum s : int`)."""
    i, depth = at + 1, 0
    while i < len(tokens) and (depth or tokens[i].text.startswith("__attribute") or tokens[i].text == "("):
        depth += {"(": 1, ")": -1}.get(tokens[i].text, 0)
        i += 1
    i += 1
    return i + (tokens[at].text == "enum" and i < len(tokens) and tokens[i].text == ":")


def _trigger_place(result, error):
    """(normalized file, line, col) of the token at which the parser stopped (``error.offset``): where Clang's
    single pass would be when it reports the error (for a token from a macro's replacement list, the
    invocation)."""
    from bisect import bisect_right
    offsets, tokens = result.offsets, result.tokens
    # (an error Clang places at the end of the previous token is raised at the token that follows: ``after_previous``)
    stopped = getattr(error, "after_previous", None)
    stopped = error.offset if stopped is None else stopped
    if not offsets or stopped >= len(result.text):
        return None
    i = bisect_right(offsets, stopped) - 1
    if i < 0 or i >= len(tokens):
        return None
    token = tokens[i]
    ref, line, col = token.ref, token.line, token.col
    for expansion in reversed(token.expansion or ()):
        if not expansion.from_arg:
            ref, line, col = expansion.call_ref, expansion.call_line, expansion.call_col
    if ref is None or not getattr(ref, "path", None):
        return None
    return os.path.normcase(os.path.abspath(str(ref.path))), line, col


def _trigger_index(result, error):
    """The index in the output token stream of the token at which the parser stopped (``_trigger_place``)."""
    from bisect import bisect_right
    stopped = getattr(error, "after_previous", None)
    stopped = error.offset if stopped is None else stopped
    if not result.offsets or stopped >= len(result.text):
        return None
    i = bisect_right(result.offsets, stopped) - 1
    return i if 0 <= i < len(result.tokens) else None


def _blank_directives(text):
    """Blank `-dD` directive lines so that the parser sees ordinary cpp output."""
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("#define") or line.startswith("#undef"):
            lines[index] = "\r" if line.endswith("\r") else ""
    return "\n".join(lines)


def analyze_c_unit(path, include_dirs=(), defines=(), root=None, gnu_extensions=True, *,
                   system_include_dirs=(), undefines=(), forced_includes=(), standard=None, force=None,
                   quote_dirs=(), after_dirs=(), imacros=(), tolerant=False, edit_preprocessed=None,
                   keep_undeclared=False, lenient=False):
    """Preprocess (if ``.c``) and parse one C translation unit with its source map.

    ``gnu_extensions`` (default on, as GCC/Clang accept them) lets GNU spellings such as
    ``__attribute__`` and statement expressions appear in user code, not only in system headers.
    The keyword-only options are the per-file flags of a compile_commands.json entry
    (-isystem, -U, -include, -std); the grammar stays C17 whatever ``standard`` says.

    ``tolerant`` (spec §13): what cannot be preprocessed or parsed is cut out and listed in ``unit.errors``
    (and an identifier taken for a type name in ``unit.assumed_types``) instead of failing the file; a unit
    without errors is the same as the strict one.  Only the built-in preprocessor goes on after a preprocessing
    error; an external one still stops there.

    ``edit_preprocessed`` (for ``tools/conformance/check_c_recovery.py`` only) is a function from the preprocessed
    text to a text of the same length that is parsed instead: the strict analysis of what the tolerant analysis kept.

    ``lenient`` (spec §12.8): Clang's lenient tier, ``-ffreestanding -Wno-error=implicit-int
    -Wno-error=implicit-function-declaration -Wno-error=return-type -Wno-error=int-conversion
    -Wno-error=incompatible-pointer-types`` (tools/conformance/c_clang_oracle.LENIENT_FLAGS): C89 code is accepted
    as Clang accepts it so — implicit int, implicit function declarations (GNU mode), a `return` that does not
    match the function's type (GNU mode), and no hosted checks on `main` (both modes).  The default follows Clang
    18's defaults, which reject them.

    ``keep_undeclared`` (the all-branch graph of §12.12 only): an identifier no declaration names is kept as an
    Unresolved symbol instead of rejected (a configuration may leave a macro undefined).

    Deep inputs (a sum of thousands of terms, an `else if` chain of thousands of links — Clang 18 takes them) are
    analyzed with a large stack (``graph.py_deep.call_deep``, as for Python: spec §12.1), never a RecursionError.
    """
    from orionparser.graph.py_deep import call_deep
    return call_deep(_analyze_c_unit, path, include_dirs, defines, root, gnu_extensions,
                     system_include_dirs=system_include_dirs, undefines=undefines, forced_includes=forced_includes,
                     standard=standard, force=force, quote_dirs=quote_dirs, after_dirs=after_dirs, imacros=imacros,
                     tolerant=tolerant, edit_preprocessed=edit_preprocessed, keep_undeclared=keep_undeclared,
                     lenient=lenient)


def _analyze_c_unit(path, include_dirs=(), defines=(), root=None, gnu_extensions=True, *,
                    system_include_dirs=(), undefines=(), forced_includes=(), standard=None, force=None,
                    quote_dirs=(), after_dirs=(), imacros=(), tolerant=False, edit_preprocessed=None,
                    keep_undeclared=False, lenient=False, _tolerant_preprocessing=False, _collect_pedantic=False):
    path = Path(path)
    root = Path(root).absolute() if root is not None else path.absolute().parent
    pipeline = CPipeline()
    pipeline.include_dirs = tuple(include_dirs)
    pipeline.defines = tuple(defines)
    pipeline.system_include_dirs = tuple(system_include_dirs)
    pipeline.undefines = tuple(undefines)
    pipeline.forced_includes = tuple(forced_includes)
    pipeline.quote_dirs = tuple(quote_dirs)        # -iquote
    pipeline.after_dirs = tuple(after_dirs)        # -idirafter
    pipeline.imacros = tuple(imacros)              # -imacros
    if standard:
        pipeline.standard = standard
    preprocessed = pipeline.preprocesses_path(path)
    from .preprocess import OrionCpp
    result = tool = None
    if preprocessed:
        tool = pipeline.select_preprocessor()
    if isinstance(tool, OrionCpp):
        # the built-in preprocessor records where every token comes from: nothing is inferred
        try:
            result = tool.preprocess(path, standard=pipeline.standard, include_dirs=include_dirs, defines=defines,
                                     system_include_dirs=system_include_dirs, undefines=undefines,
                                     forced_includes=forced_includes, force=force, quote_dirs=quote_dirs,
                                     after_dirs=after_dirs, imacros=imacros,
                                     tolerant=tolerant or _tolerant_preprocessing,
                                     pedantic=False if gnu_extensions else "clang")
        except ValueError as error:
            if tolerant or edit_preprocessed is not None:
                raise
            # Clang reports in the order of the text, preprocessing and parsing as one pass (spec §12.18)
            earlier = _error_before_preprocessing_error(
                str(error), path, include_dirs, defines, root, gnu_extensions,
                dict(system_include_dirs=system_include_dirs, undefines=undefines, forced_includes=forced_includes,
                     standard=standard, force=force, quote_dirs=quote_dirs, after_dirs=after_dirs, imacros=imacros,
                     keep_undeclared=keep_undeclared, lenient=lenient))
            if earlier is not None:
                raise ValueError(earlier) from error
            raise
        raw, info = result.text, tool.info()
    else:
        raw, info = pipeline.preprocess_path(path, extra=("-dD",) if preprocessed else ())
    # a .i made with -dD carries its #define / #undef lines: like a .c, they are the macro source
    with_defines = result is None and (preprocessed or _DEFINE_LINE.search(raw) is not None)
    source = _blank_directives(raw) if with_defines else raw
    # an edit that changes the text: the errors are placed on the edited text (check_c_recovery compares them
    # with clang on it); an edit that only looks at the text (check_c_variants) changes nothing
    edited = False
    if edit_preprocessed is not None:
        unedited, source = source, edit_preprocessed(source)
        edited = source != unedited
    tokens = []
    errors, assumed = [], []
    raw_ucn = _raw_ucn_offsets(result) if result is not None and not edited else frozenset()
    try:
        if tolerant:
            tree, positions, alive, errors, assumed = pipeline.parse_tolerant(source, tokens,
                                                                               gnu_extensions=gnu_extensions,
                                                                               lenient=lenient,
                                                                               strict_prototypes=True,
                                                                               raw_ucn=raw_ucn,
                                                                               defer_asm=getattr(_ORDERING, "active",
                                                                                                 False))
        else:
            tree, positions, alive = pipeline.parse_with_positions(source, tokens, gnu_extensions=gnu_extensions,
                                                                   keep_undeclared=keep_undeclared,
                                                                   lenient=lenient, strict_prototypes=True,
                                                                   collect_pedantic=[] if _collect_pedantic else None,
                                                                   raw_ucn=raw_ucn, defer_asm=True)
    except CParseError as error:
        # A .i is reported at the original file:line:col of its line markers, like a .c
        message = source_diagnostic(source, path, error) if preprocessed or _MARKER_ANYWHERE.search(source) \
            else str(error)
        if result is not None and (not edited or error.offset < getattr(edit_preprocessed, "unchanged_before", 0)):
            message = _recorded_error_message(result, error, message)
        if preprocessed and not edited and error.offset >= len(source):
            message = _at_end_of_file(path, message)
        mount = _WSL_MOUNT.match(message)
        if mount and os.name == "nt":
            message = f"{mount[1].upper()}:/{mount[2]}"
        if not tolerant and not edited:
            # Clang reports in the order of the text: a constraint the graph builder checks (§12.17) that is
            # violated before the syntax error comes first.  The parts that parse (the tolerant analysis, §13,
            # which cuts the broken declaration or statement out) are built with the checks on.
            earlier = _semantic_error_before(error, path, include_dirs, defines, root, gnu_extensions,
                                             dict(system_include_dirs=system_include_dirs, undefines=undefines,
                                                  forced_includes=forced_includes, standard=standard, force=force,
                                                  quote_dirs=quote_dirs, after_dirs=after_dirs, imacros=imacros,
                                                  keep_undeclared=keep_undeclared, lenient=lenient))
            if earlier is not None:
                failure = ValueError(earlier)
                if _tolerant_preprocessing and result is not None:
                    failure.offset, failure.preprocessed = getattr(earlier, "at", None), result
                raise failure from error
        failure = ValueError(message)
        if result is not None and _tolerant_preprocessing:
            failure.trigger = _trigger_place(result, error)
            failure.trigger_index = _trigger_index(result, error)
            failing = ("error",) if gnu_extensions else ("error", "pedwarn")
            first = next((d for d in result.diagnostics if d.severity in failing), None)
            failure.pp_index = getattr(first, "out_index", None)
        raise failure from error

    if not gnu_extensions and not tolerant and preprocessed:
        from .pipeline import strict_file_problem
        problem = strict_file_problem(path, tree)
        if problem is not None:         # Clang -pedantic-errors on the file itself (spec §12.1)
            raise ValueError(f"{path}:{problem[0]}:{problem[1]}: {problem[2]}")
    unit = CUnit(path=path, root=root, ast=tree, source=source, preprocessor=info, macros=[], files={},
                 positions=positions, _alive=alive, _tokens={t["offset"]: t["value"] for t in tokens})
    base = path.absolute().parent
    unit.errors, unit.assumed_types = errors, assumed
    unit.collected_checks = []
    for error in getattr(pipeline, "collected_checks", None) or ():
        message = source_diagnostic(source, path, error)
        if result is not None and (not edited or error.offset < getattr(edit_preprocessed, "unchanged_before", 0)):
            message = _recorded_error_message(result, error, message)
        unit.collected_checks.append((error, message))
    unit.gnu_extensions, unit.tolerant, unit.lenient = gnu_extensions, bool(tolerant), bool(lenient)
    _build_line_map(unit, raw, base=base)
    if tolerant and result is not None:
        _preprocess_errors(unit, result, base, tool, pedantic=not gnu_extensions)
    _complete_function_bodies(unit)
    _complete_from_children(unit)
    if result is not None:
        _attach_records(unit, result, tool, base)
        return unit
    for file, info_ in unit.files.items():
        if unit._local_paths.get(file) is not None and not info_.path.startswith("<"):
            info_.inactive_regions = _inactive_regions(unit, file, with_defines)
    if not with_defines:
        _macros_from_originals(unit)
    return unit


def _at_end_of_file(path, message):
    """An error at the end of the file, placed as Clang places its end-of-file token: before the file's last newline
    (Preprocessor::HandleEndOfFile), in characters; audit9 Zc."""
    try:
        text = Path(path).read_bytes().decode("utf-8", "replace")
    except OSError:
        return message
    for newline in ("\r\n", "\n\r", "\n", "\r"):
        if text.endswith(newline):
            text = text[:-len(newline)]
            break
    lines = re.split(r"\r\n|\n|\r", text)
    return re.sub(r":\d+:\d+: ", lambda m: f":{len(lines)}:{len(lines[-1]) + 1}: ", message, count=1)


def _raw_ucn_offsets(result):
    """Offsets in the preprocessed text of the identifiers made by ## whose UCNs Clang keeps (RAW_UCN, the strict
    analysis; audit7 R10)."""
    from .cpp.tokens import RAW_UCN
    offsets, tokens = getattr(result, "offsets", None) or [], getattr(result, "tokens", None) or []
    return frozenset(offset for offset, token in zip(offsets, tokens) if token.flags & RAW_UCN)


def _stringized_inside(token, inside):
    """A place inside the string a `#` made (an escape, a byte that is not UTF-8): Clang spells that string in its
    scratch space, so the place is the macro's invocation, as for a token made by `##` (spec §12.21.3)."""
    from .cpp.tokens import SYNTH
    return bool(getattr(token, "flags", 0) & SYNTH and inside and token.text.endswith('"'))


def _recorded_error_message(result, error, message):
    """The parse error ``message`` (``file:line:col: text``, placed on the preprocessed text) placed where Clang
    reports it, from the built-in preprocessor's record of the token (spec §12.3): its column in the source in
    characters (an identifier with UTF-8 letters is printed as a UCN in the preprocessed text), and for a
    token produced by macro expansion Clang's ``SourceManager::getFileLoc``: from the innermost expansion
    outwards, a token from the replacement list moves to the place of that invocation (the macro name), a token
    from an argument stays where it is written in the argument.  An error at the end of the text keeps its place."""
    from bisect import bisect_right
    m = re.match(r"(.*):(\d+):(\d+): ", message)
    offsets, tokens = result.offsets, result.tokens
    if m is None or not offsets or error.offset >= len(result.text):
        return message
    i = bisect_right(offsets, error.offset) - 1
    if i < 0 or i >= len(tokens):
        return message
    token = tokens[i]
    if token.ref is None or getattr(token.ref, "sysp", 0) < 0:
        return message
    ref, line, col = token.ref, token.line, token.col
    inside = error.offset - offsets[i]
    fallback = getattr(error, "after_previous", None)
    if fallback is not None and inside and token.expansion:
        # Clang's getLocForEndOfToken of a token from a macro expansion: the end of the (outermost) invocation
        # when the token is the last of its expansion, else no place — the error is at the current token
        outer = token.expansion[0]
        following = tokens[i + 1] if i + 1 < len(tokens) else None
        if following is not None and following.expansion and following.expansion[0].inv is outer.inv:
            class _At:
                offset = fallback
            return _recorded_error_message(result, _At, message)
        end_ref, end_line, end_col = outer.end
        if end_ref is None or getattr(end_ref, "sysp", 0) < 0:
            return message
        old_file = m[1]
        same = os.path.normcase(os.path.abspath(old_file)) in {
            os.path.normcase(os.path.abspath(str(name))) for name in (end_ref.path, end_ref.spelled,
                                                                     end_ref.presumed) if name}
        name = old_file if same else str(end_ref.presumed or end_ref.spelled or end_ref.path)
        return f"{name}:{end_line}:{end_col + 1}: {message[m.end():]}"
    if fallback is not None and inside and not token.expansion and inside >= len(token.text):
        spelled = getattr(token, "sp", None)        # (the end of a token spelled otherwise in the source: an
        col += len(spelled) if isinstance(spelled, str) else len(token.text)       # identifier with UTF-8 letters)
    elif inside and not token.expansion and getattr(token, "sp", None) is None and inside <= len(token.text):
        from .cpp.preprocessor import token_char_place
        moved = token_char_place(token, inside) if inside < len(token.text) else None
        if moved is not None:
            line, col = moved           # (a splice or a trigraph inside the token moves it, spec §12.21.3)
        else:
            col += inside               # a place inside the token (`$` of an identifier …) or its end (Clang's
                                        # "expected ';' after …" at the end of the previous token)
    from .cpp.tokens import PASTED
    chain = token.expansion
    made = getattr(token, "flags", 0) & PASTED or _stringized_inside(token, inside)
    if made and chain and chain[-1].from_arg and getattr(chain[-1].inv, "outer", None) is not None:
        # a token made by ## from an argument: Clang spells it in its scratch space, expanded from the replacement
        # list of the macro whose ## made it (`CAT(un, def)` is at `CAT`; inside `W(x) CAT(x, def)`, at `W`).  So is
        # the string a # made, for a place inside it (an escape or a byte that is not UTF-8: `S(a \q)` is at `S`)
        chain = chain[-1].inv.outer + (chain[-1].inv,)
    for expansion in reversed(chain):
        if not expansion.from_arg:      # from the replacement list: to the invocation
            ref, line, col = expansion.call_ref, expansion.call_line, expansion.call_col
    if ref is None:
        return message
    if token.expansion and ref is not token.ref and getattr(ref, "sysp", 0) < 0:
        return message
    old_file, old_line = m[1], int(m[2])
    same = os.path.normcase(os.path.abspath(old_file)) in {
        os.path.normcase(os.path.abspath(str(name))) for name in (ref.path, ref.spelled, ref.presumed) if name}
    if same and not token.expansion and ref is token.ref:
        line = old_line + (line - token.line)       # (the line as the markers give it: #line included)
    name = old_file if same else str(ref.presumed or ref.spelled or ref.path)
    # (a presumed line is an unsigned 32-bit number in Clang: past `#line 4294967295` it wraps to 0 — audit8 R20)
    return f"{name}:{line & 0xFFFFFFFF if isinstance(line, int) else line}:{col}: {message[m.end():]}"


def _preprocess_errors(unit, result, base, tool=None, pedantic=True):
    """Errors the preprocessor recorded (tolerant mode) become ``unit.errors`` of stage "preprocess" (GCC's
    pedwarns only with ``pedantic``: GNU mode is GNU cpp without -pedantic-errors)."""
    from .recovery import RangeError
    for diagnostic in result.diagnostics:
        if diagnostic.severity not in (("error", "pedwarn") if pedantic else ("error",)):
            continue
        name = diagnostic.path or diagnostic.file
        if not name or name.startswith("<"):
            continue
        key, _ = _file_key(unit, name, base)
        line = diagnostic.physical_line or diagnostic.line
        original = unit.original(key)
        text = original.line(line) if original is not None else None
        macro = re.search(r'macro "(\w+)"', diagnostic.message)
        call_at = getattr(diagnostic, "call_at", None)
        if macro and call_at is not None and call_at[0] <= line:
            line, text = call_at[0], (original.line(call_at[0]) if original is not None else None) or ""
        elif macro and original is not None:
            # a bad macro call is reported where it ends: the range starts at the line where its name stands
            for earlier in range(line, max(line - 30, 0), -1):
                line_text = original.line(earlier) or ""
                if re.search(r"\b" + macro[1] + r"\b", line_text):
                    line, text = earlier, line_text
                    break
        col = (len(text) - len(text.lstrip()) + 1) if text else (diagnostic.col or 1)     # the whole line
        message = diagnostic.message
        if tool is not None:
            # the preprocessor's own hint (a missing system header without a target profile: how to make one)
            full = tool._message(diagnostic.file, diagnostic.line, diagnostic.col, "error", message)
            message += full[full.index(message) + len(message):] if message in full else ""
        end_line = diagnostic.physical_line or diagnostic.line
        error = RangeError(0, 0, message, "preprocess", "statement", None, None,
                           file=key, line=line, col=col, end_line=max(end_line, line))
        error.index = len(unit.errors)
        unit.errors.append(error)


def _attach_records(unit, result, tool, base):
    """Macros, includes, inactive regions and node origins from the preprocessor's records."""
    from .recorded import Recorded
    names = {}

    def key_of_name(name):
        if name not in names:
            names[name] = _file_key(unit, name, base)[0]
        return names[name]
    recorded = Recorded(result, tool, key_of_name)
    unit.recorded = recorded
    unit.provenance = "recorded"
    unit.macros = recorded.macros(MacroDef)
    unit._macro_names = {macro.name for macro in unit.macros}
    includes = recorded.includes()
    details = recorded.include_details()
    for file, info_ in unit.files.items():
        if info_.path.startswith("<"):
            continue
        info_.includes = sorted(set(includes.get(file, ())))
        info_.include_info = details.get(file, {})
        if unit._local_paths.get(file) is not None and not info_.system:
            info_.inactive_regions = recorded.inactive_regions(file)
    unit.preprocess_result = result


_WSL_MOUNT = re.compile(r"/mnt/([A-Za-z])/(.*)$", re.S)
_DEFINE_LINE = re.compile(r"^#(?:define|undef)[ \t]", re.M)
_MARKER_ANYWHERE = re.compile(r'^# \d+ "', re.M)


def _file_key(unit, name, base):
    if name.startswith("<"):
        return name, None
    if name.startswith("/") and os.name == "nt":
        # A .i made by WSL cpp names Windows files /mnt/<drive>/…; read them as <drive>:/… when
        # that file exists here, so that .i and .c inputs give the same file / col / macros.
        mount = _WSL_MOUNT.match(name)
        if mount is None or not Path(f"{mount[1].upper()}:/{mount[2]}").is_file():
            return name, None  # a path inside WSL (system headers)
        name = f"{mount[1].upper()}:/{mount[2]}"
    local = Path(name)
    if not local.is_absolute():
        local = base / local
    local = Path(os.path.normpath(local))
    try:
        return local.relative_to(unit.root).as_posix(), local
    except ValueError:
        return local.as_posix(), local


def _build_line_map(unit, raw, base):
    starts = [0] + [m.end() for m in _NEWLINE.finditer(unit.source)]
    raw_lines = _NEWLINE.split(raw)
    keys = {}
    line_map = []
    file = line = None
    system = False
    stack = []
    for index, text in enumerate(raw_lines):
        marker = _MARKER.match(text) if text.startswith("#") else None
        if marker:
            name = unescape_marker_path(marker[2])
            flags = marker[3].split()
            if name not in keys:
                keys[name] = _file_key(unit, name, base)
            key, local = keys[name]
            if "1" in flags:
                if file is not None and not file.startswith("<") and not key.startswith("<"):
                    unit.files[file].includes.append((line, key))
                    unit._active.setdefault(file, set()).add(line)
                stack.append(file)
            elif "2" in flags and stack:
                stack.pop()
            file, line, system = key, int(marker[1]), "3" in flags
            if not key.startswith("<") and key not in unit.files:
                unit.files[key] = FileInfo(path=str(local) if local is not None else name)
                unit._local_paths[key] = local if local is not None and local.exists() else None
            if "1" in flags and system and not key.startswith("<"):
                # entered as a system header (GCC also flags lines of a user file with 3 when they
                # come from a system header's macro expansion; that does not make the file one)
                unit.files[key].system = True
            line_map.append(None)
            continue
        line_map.append((file, line, system) if file is not None else None)
        if file is not None:
            if text.strip():
                unit._active.setdefault(file, set()).add(line)
            definition = _DEFINE.match(text)
            if definition:
                params = definition[3]
                unit.macros.append(MacroDef(
                    name=definition[1],
                    params=[p.strip() for p in params.split(",") if p.strip()] if params is not None else None,
                    body=(definition[4] or "").strip(), function_like=params is not None,
                    file=file, line=line))
            line += 1
    unit._line_starts = starts
    unit._line_map = line_map + [None] * (len(starts) - len(line_map))
    unit._macro_names = {macro.name for macro in unit.macros}


def _macros_from_originals(unit):
    """A .i has no `#define` lines: take them from the readable original files (spec §4.3).

    Only definitions outside the file's inactive regions are kept; system headers are skipped.
    A name that still occurs as a token of the .i *after* the definition was not a macro there (it
    would have been expanded), so that definition lies in a branch that was not taken and is
    dropped too.  Occurrences before the definition (a function declared, then defined as a macro)
    say nothing.
    """
    offsets = {}
    ordered = sorted(unit._tokens)
    for offset in ordered:
        offsets.setdefault(unit._tokens[offset], []).append(offset)
    output_lines = {}
    for index, entry in enumerate(unit._line_map):
        if entry is not None:
            output_lines.setdefault(entry[0], []).append((entry[1], index))

    def used_after(name, file, line, function_like):
        """True if ``name`` survives as a token in the output after the definition at file:line (for a
        function-like macro: followed by ``(``, the only use that would have been expanded)."""
        found = offsets.get(name)
        if not found:
            return False
        point = next((index for original, index in output_lines.get(file, ()) if original > line), None)
        if point is None:
            return False
        start = unit._line_starts[point] if point < len(unit._line_starts) else len(unit.source)
        for offset in found[bisect_right(found, start - 1):]:
            if not function_like:
                return True
            following = bisect_right(ordered, offset)
            if following < len(ordered) and unit._tokens[ordered[following]] == "(":
                return True
        return False
    for key, info in unit.files.items():
        if info.system or key.startswith("<"):
            continue
        original = unit.original(key)
        if original is None:
            continue
        inactive = info.inactive_regions
        number, total = 1, len(original.code)
        while number <= total:
            first = number
            text = original.code[number - 1]
            while text.endswith("\\") and number < total:
                number += 1
                text = text[:-1] + original.code[number - 1]
            number += 1
            directive = _DIRECTIVE.match(text) if text.lstrip().startswith("#") else None
            if directive is None or directive[1] != "define":
                continue
            if any(r["start_line"] <= first <= r["end_line"] for r in inactive):
                continue
            definition = _DEFINE.match("#define" + directive[2].rstrip())
            if definition is None or used_after(definition[1], key, first, definition[3] is not None):
                continue
            params = definition[3]
            unit.macros.append(MacroDef(
                name=definition[1],
                params=[p.strip() for p in params.split(",") if p.strip()] if params is not None else None,
                body=re.sub(r"\s+", " ", definition[4] or "").strip(), function_like=params is not None,
                file=key, line=first))
    unit._macro_names = {macro.name for macro in unit.macros}


def _complete_function_bodies(unit):
    """A function body dict is built inside the definition's action; give it the braces' span."""
    if not unit.ast:
        return
    # (the braces of the tokens that were cut out do not count; the closing brace the analysis made does)
    cuts = [(e.start, e.end, e.closer) for e in unit.errors
            if e.stage == "parse" and (e.token is not None or e.granularity in ("declaration", "body"))]
    braces = sorted((offset, value) for offset, value in unit._tokens.items() if value in {"{", "}", "<%", "%>"}
                    and not any(a <= offset < b and offset != c for a, b, c in cuts))
    offsets = [offset for offset, _ in braces]
    for node in unit.ast["declarations"]:
        if node.get("type") != "FunctionDefinition" or id(node["body"]) in unit.positions:
            continue
        span = unit.positions.get(id(node))
        if span is None:
            continue
        index = bisect_right(offsets, span[1] - 1) - 1
        depth = 0
        while index >= 0 and offsets[index] >= span[0]:
            depth += 1 if braces[index][1] in {"}", "%>"} else -1
            if depth == 0:
                unit.positions[id(node["body"])] = (offsets[index], span[1])
                unit._alive.append(node["body"])
                break
            index -= 1


def _complete_from_children(unit):
    """Nodes built inside a parent's action (e.g. InitDeclarator) span their positioned children."""
    positions = unit.positions

    def visit(node):
        if isinstance(node, list):
            spans = [span for item in node if (span := visit(item)) is not None]
            return (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None
        if not isinstance(node, dict):
            return None
        own = positions.get(id(node)) if "type" in node else None
        spans = [span for value in node.values() if (span := visit(value)) is not None]
        if own is None and "type" in node and spans:
            own = (min(s[0] for s in spans), max(s[1] for s in spans))
            positions[id(node)] = own
            unit._alive.append(node)
        return own if own is not None else (
            (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None)

    if unit.ast is not None:
        visit(unit.ast)


_COND_TOKEN = re.compile(r"defined\s*\(\s*([A-Za-z_]\w*)\s*\)|defined\s+([A-Za-z_]\w*)|(0[xX][0-9a-fA-F]+|\d+)[uUlL]*"
                         r"|([A-Za-z_]\w*)|(&&|\|\||==|!=|<=|>=|<<|>>|[!<>()+\-*/%&|^~])|(\S)")


def _user_definitions(unit):
    """{name: (status, body)} from the #define lines of the readable user files (not system headers).

    status "defined": a definition outside any #if (or only under its file's include guard);
    "maybe": every definition is conditional.  Names absent here are never defined by user files.
    """
    found = getattr(unit, "_user_defines", None)
    if found is not None:
        return found
    found = {}
    for key, info in unit.files.items():
        if info.system or key.startswith("<"):
            continue
        original = unit._conditions(key)
        if original is None:
            continue
        for number, text in enumerate(original.code, 1):
            directive = _DIRECTIVE.match(text) if text.lstrip().startswith("#") else None
            if directive is None or directive[1] != "define":
                continue
            definition = _DEFINE.match("#define" + directive[2].rstrip())
            if definition is None:
                continue
            conditions = original.variants[number] if number < len(original.variants) else ()
            guard = len(conditions) == 1 and conditions[0].startswith("!") and _BARE.fullmatch(conditions[0][1:])
            # `#ifndef X / #define X …` defines X only if it was not defined before: that says nothing
            # about X itself (an include guard says something about the other names of its file).
            own = any(re.search(r"(?<!\w)" + re.escape(definition[1]) + r"(?!\w)", c) for c in conditions)
            status = "defined" if (not conditions or guard) and not own else "maybe"
            previous = found.get(definition[1])
            if previous is None or (previous[0] == "maybe" and status == "defined"):
                found[definition[1]] = (status, (definition[4] or "").strip())
    unit._user_defines = found
    return found


def _evaluate(unit, condition):
    """Value (True/False) of a normalized #if condition, or None when it depends on something unknown:
    a reserved name (``_X``, ``__X``: compiler / system) or a macro defined only conditionally."""
    definitions = _user_definitions(unit)

    def value(name, as_number):
        if name.startswith("_"):
            raise LookupError(name)
        status = definitions.get(name)
        if status is None:
            if as_number:
                raise LookupError(name)   # e.g. UINT_MAX: a system header's macro is not visible here
            return 0
        if status[0] != "defined":
            raise LookupError(name)
        if not as_number:
            return 1
        body = status[1]
        if re.fullmatch(r"\d+[uUlL]*", body):
            return int(re.sub(r"[uUlL]+$", "", body))
        raise LookupError(name)

    tokens = []
    for match in _COND_TOKEN.finditer(condition):
        if match[6]:
            return None
        tokens.append(match)
    logical = all(t[1] or t[2] or t[4] or t[5] in ("!", "&&", "||", "(", ")") for t in tokens)
    position = 0
    binary = [("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", ">", "<=", ">="),
              ("<<", ">>"), ("+", "-"), ("*", "/", "%")]

    def peek():
        return tokens[position][5] if position < len(tokens) else None

    def primary():
        nonlocal position
        if position >= len(tokens):
            raise SyntaxError("end")
        match = tokens[position]
        position += 1
        name = match[1] or match[2]
        if name:
            return value(name, False)
        if match[3]:
            return int(match[3], 0)
        if match[4]:
            # `#ifdef X` is normalized to `X`: in a purely logical condition a name is a definedness test
            return value(match[4], not logical)
        op = match[5]
        if op == "(":
            result = conditional()
            if peek() != ")":
                raise SyntaxError(")")
            position += 1
            return result
        if op in ("!", "-", "+", "~"):
            operand = primary()
            return {"!": int(not operand), "-": -operand, "+": operand, "~": ~operand}[op]
        raise SyntaxError(op)

    def level(depth):
        nonlocal position
        if depth == len(binary):
            return primary()
        left = level(depth + 1)
        while peek() in binary[depth]:
            op = tokens[position][5]
            position += 1
            right = level(depth + 1)
            left = {"||": lambda: int(bool(left) or bool(right)), "&&": lambda: int(bool(left) and bool(right)),
                    "|": lambda: left | right, "^": lambda: left ^ right, "&": lambda: left & right,
                    "==": lambda: int(left == right), "!=": lambda: int(left != right),
                    "<": lambda: int(left < right), ">": lambda: int(left > right),
                    "<=": lambda: int(left <= right), ">=": lambda: int(left >= right),
                    "<<": lambda: left << right, ">>": lambda: left >> right,
                    "+": lambda: left + right, "-": lambda: left - right, "*": lambda: left * right,
                    "/": lambda: int(left / right), "%": lambda: left % right}[op]()
        return left

    def conditional():
        return level(0)

    try:
        result = conditional()
        if position != len(tokens):
            return None
        return bool(result)
    except (LookupError, SyntaxError, ZeroDivisionError, ValueError):
        return None


def _inactive_regions(unit, file, defines_visible):
    original = unit._conditions(file)
    if original is None:
        return []
    active = unit._active.get(file, set())
    regions = []
    for branches, endif in original.groups:
        state = []
        for index, (line, cond, direct) in enumerate(branches):
            stop = branches[index + 1][0] if index + 1 < len(branches) else endif
            body = range(line + 1, stop)
            if any(n in active for n in body):
                state.append(True)
            elif any(defines_visible or n not in original.directive_lines for n in direct):
                state.append(False)
            else:
                state.append(None)
        if True not in state and None in state and not defines_visible:
            # A .i shows no line of any branch: decide by the conditions, if the user files tell enough.
            for index, (line, cond, _) in enumerate(branches):
                value = _evaluate(unit, cond)
                if value is None:
                    break
                if value:
                    state = [i == index for i in range(len(branches))]
                    break
            else:
                state = [False] * len(branches)      # every condition is false: no branch was taken
        if True in state:
            state = [s is True for s in state]
        for (line, cond, _), taken, index in zip(branches, state, range(len(branches))):
            stop = branches[index + 1][0] if index + 1 < len(branches) else endif
            if taken is False and line + 1 <= stop - 1:
                regions.append({"start_line": line + 1, "end_line": stop - 1, "condition": cond})
    regions.sort(key=lambda r: (r["start_line"], -r["end_line"]))
    outermost = []
    for region in regions:
        if outermost and region["end_line"] <= outermost[-1]["end_line"]:
            continue
        outermost.append(region)
    return outermost
