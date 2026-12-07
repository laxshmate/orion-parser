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
        first = bisect_right(self._line_starts, start) - 1
        last = bisect_right(self._line_starts, max(start, end - 1)) - 1
        mapped = self._line_map[first]
        if mapped is None:
            return None
        file, line, system = mapped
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

    def _column(self, out_line, offset, file, line):
        spelling = self._tokens.get(offset)
        original = self.original(file)
        if spelling is None or original is None:
            return 0, []
        if self._line_tokens is None:
            grouped = {}
            for position in sorted(self._tokens):
                index = bisect_right(self._line_starts, position) - 1
                grouped.setdefault(index, []).append((position, self._tokens[position]))
            self._line_tokens = grouped
        rank = sum(1 for position, text in self._line_tokens.get(out_line, ())
                   if position < offset and text == spelling)
        text = original.line(line)
        if text is None:
            return 0, []
        code = original.code[line - 1]
        seen = 0
        names = []
        for match in _TOKEN.finditer(code):
            if match[0] == spelling:
                if seen == rank:
                    return match.start() + 1, []
                seen += 1
            if match[0] in self._macro_names and match[0] not in names:
                names.append(match[0])
        return 0, names


def _blank_directives(text):
    """Blank `-dD` directive lines so that the parser sees ordinary cpp output."""
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("#define") or line.startswith("#undef"):
            lines[index] = "\r" if line.endswith("\r") else ""
    return "\n".join(lines)


def analyze_c_unit(path, include_dirs=(), defines=(), root=None, gnu_extensions=True):
    """Preprocess (if ``.c``) and parse one C translation unit with its source map.

    ``gnu_extensions`` (default on, as GCC/Clang accept them) lets GNU spellings such as
    ``__attribute__`` and statement expressions appear in user code, not only in system headers.
    """
    path = Path(path)
    root = Path(root).absolute() if root is not None else path.absolute().parent
    pipeline = CPipeline()
    pipeline.include_dirs = tuple(include_dirs)
    pipeline.defines = tuple(defines)
    preprocessed = pipeline.preprocesses_path(path)
    raw, info = pipeline.preprocess_path(path, extra=("-dD",) if preprocessed else ())
    source = _blank_directives(raw) if preprocessed else raw
    tokens = []
    try:
        tree, positions, alive = pipeline.parse_with_positions(source, tokens, gnu_extensions=gnu_extensions)
    except CParseError as error:
        message = source_diagnostic(source, path, error) if preprocessed else str(error)
        raise ValueError(message) from error

    unit = CUnit(path=path, root=root, ast=tree, source=source, preprocessor=info, macros=[], files={},
                 positions=positions, _alive=alive, _tokens={t["offset"]: t["value"] for t in tokens})
    _build_line_map(unit, raw, base=path.absolute().parent)
    _complete_function_bodies(unit)
    _complete_from_children(unit)
    for file, info_ in unit.files.items():
        if unit._local_paths.get(file) is not None and not info_.path.startswith("<"):
            info_.inactive_regions = _inactive_regions(unit, file, preprocessed)
    if not preprocessed:
        _macros_from_originals(unit)
    return unit


_WSL_MOUNT = re.compile(r"/mnt/([A-Za-z])/(.*)$", re.S)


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
            if system and not key.startswith("<"):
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
    A name that still occurs as a token of the .i was not a macro there (it would have been
    expanded), so a definition of it lies in a branch that was not taken and is dropped too.
    """
    surviving = set(unit._tokens.values())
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
            if definition is None or definition[1] in surviving:
                continue
            params = definition[3]
            unit.macros.append(MacroDef(
                name=definition[1],
                params=[p.strip() for p in params.split(",") if p.strip()] if params is not None else None,
                body=(definition[4] or "").strip(), function_like=params is not None, file=key, line=first))
    unit._macro_names = {macro.name for macro in unit.macros}


def _complete_function_bodies(unit):
    """A function body dict is built inside the definition's action; give it the braces' span."""
    if not unit.ast:
        return
    braces = sorted((offset, value) for offset, value in unit._tokens.items() if value in {"{", "}", "<%", "%>"})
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
