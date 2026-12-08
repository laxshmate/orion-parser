"""The equivalence the tolerant mode of the C analysis must keep (docs/specs/c-property-graph-spec.md §13.4).

Whatever the tolerant analysis cuts out of a broken file, it says where (the Error ranges).  Rewrite exactly those
ranges in the broken file the way the analysis replaced them and the file is one the strict analysis accepts; its
strict graph must be the tolerant graph, node for node, edge for edge, attribute for attribute — except for what
is *about* the errors.  So everything the tolerant analysis kept is shown to be what a strict analysis of the
kept text gives, inside the broken function too.

The rewriting (``rewrite``; the text keeps its line count and the columns of every other token):

  statement, block   the first character of the range becomes ``;``, the rest of the range blanks
  body               the same, the closing ``}`` the analysis made when the body was never closed is put back
                     on the last character of the range
  declaration, lex   the range blanks (a lexical error is one character or one malformed token)
  preprocess         the line(s) of the error blank (an unterminated ``#if`` gets its ``#endif`` after the last line)
  assumed type       the name is declared as ``typedef int NAME;`` in a file that is forced into the unit
                     (``-include``), so no line of the broken file changes

Blanking keeps every newline and every preprocessor line (a ``#if`` / ``#define`` inside a cut range was
processed by the tolerant analysis too).

What the comparison leaves out (``IGNORED``), and nothing else:

  * the Error nodes and the edges they have (their cfg edges are contracted: ``a -> Error -> b`` is ``a -> b`` with
    the attributes of the first edge, or of the second if the first is a plain ``flow``, as the strict graph has no node for an empty statement ``;``; the Error's
    ``item`` edges in a Block are dropped and the Block's remaining items are numbered again from 0);
  * the attribute ``partial`` of a Func (it says that the function has an Error);
  * the graph attributes ``errors`` and ``assumed_types``;
  * ``inactive_regions`` of a File node when the file has an unterminated ``#if`` (the rewritten file closes it with
    an ``#endif`` on a line of its own after the last line);
  * the nodes of the file that declares the assumed names (and the edges that start or end at them), and that file
    in the graph's ``files``.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
import json
import re

import networkx as nx

IGNORED = {
    "nodes": "kind Error (all of them), and the nodes of the forced file of the assumed type names",
    "node attributes": "Func.partial; text, src_text, src_text_exact, name, callee_name of the nodes whose source holds the start of an "
                       "Error range (their text is the broken source); File.inactive_regions if a #if is unterminated",
    "edges": "every edge of an Error node (cfg edges contracted, Block item indexes renumbered); "
             "every edge of a node of the forced file",
    "graph attributes": "errors, assumed_types (and the forced file in files)",
}
GRAPH_IGNORED = ("errors", "assumed_types")
NODE_IGNORED = ("partial",)


class Unconstructible(Exception):
    """The Error ranges cannot be written back as text (the reason is the message)."""


# -- the rewritten text -----------------------------------------------------------------------------------------
_ASSUMED = re.compile(r"assumed type name '([^']+)'")


def _line_starts(text):
    return [0] + [m.end() for m in re.finditer(r"\n", text)]


def _offset(starts, text, line, col):
    if line < 1 or line > len(starts):
        raise Unconstructible(f"line {line} is not in the file")
    return min(starts[line - 1] + col - 1, len(text))


def _is_directive(text, starts, line):
    begin = starts[line - 1]
    end = starts[line] if line < len(starts) else len(text)
    return text[begin:end].lstrip(" \t").startswith("#")


def _blank_range(chars, text, starts, a, b):
    """Blank [a, b) except the newlines and the lines that are preprocessor directives."""
    first = bisect_right(starts, a)
    last = bisect_right(starts, max(b - 1, a))
    for line in range(first, last + 1):
        if first < line <= last and _is_directive(text, starts, line):
            continue
        lo = max(a, starts[line - 1])
        hi = min(b, starts[line] if line < len(starts) else len(text))
        for i in range(lo, hi):
            if chars[i] not in "\r\n":
                chars[i] = " "


def _macro_call(text, starts, line, name):
    """(start, end) of the call ``name(...)`` that begins on ``line``: up to its closing parenthesis, or the end of the
    text if it is never closed (the preprocessor reads on to the end of the file then)."""
    begin = starts[line - 1]
    end = starts[line] if line < len(starts) else len(text)
    found = re.compile(r"\b" + re.escape(name) + r"\s*\(").search(text, begin, end)
    if found is None:
        return None
    depth = 0
    i = found.end() - 1
    while i < len(text):
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < len(text) and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            i = j
        elif text.startswith("/*", i):
            i = text.find("*/", i + 2)
            i = len(text) if i < 0 else i + 1
        elif text.startswith("//", i):
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return found.start(), i + 1
        i += 1
    return found.start(), len(text)


def rewrite(text, errors, main):
    """-> (text with every Error range rewritten as the tolerant analysis replaced it, assumed names).

    ``errors`` is ``graph.graph["errors"]``; raises :class:`Unconstructible` if a range cannot be written back."""
    starts = _line_starts(text)
    chars = list(text)
    assumed = []
    endifs = 0
    # the preprocessing errors first: a call that swallows the rest of the file also takes the `}` a body was closed by
    for error in sorted(errors, key=lambda e: e["stage"] != "preprocess"):
        if error.get("assumed_type"):
            found = _ASSUMED.search(error["message"])
            assumed.append(found[1] if found else None)
            continue
        if error["file"] != main:
            raise Unconstructible(f"an error in {error['file']}")
        stage, granularity = error["stage"], error["granularity"]
        if stage == "preprocess" and error["message"].startswith("unterminated #"):
            endifs += 1                                     # the conditional is closed at the end of the file
            continue
        call = re.search(r'macro "(\w+)"', error["message"]) if stage == "preprocess" else None
        if call:                                            # a macro call that cannot be expanded goes whole
            span = _macro_call(text, starts, error["line"], call[1])
            if span is not None:
                _blank_range(chars, text, starts, *span)       # (the directives inside the arguments are processed)
                continue
        if stage == "preprocess":                           # the line(s) of the directive / comment / string
            a = starts[error["line"] - 1]
            b = starts[error["end_line"]] if error["end_line"] < len(starts) else len(text)
            for i in range(a, b):
                if chars[i] not in "\r\n":
                    chars[i] = " "
            continue
        a = _offset(starts, text, error["line"], error["col"])
        b = _offset(starts, text, error["end_line"], error["end_col"])
        if b <= a:
            b = a + 1
        if granularity in ("statement", "block"):
            _blank_range(chars, text, starts, a, b)
            chars[a] = ";"
        elif granularity == "body":
            # (the end column of a body that was closed by the analysis can fall inside its last word)
            while 0 < b < len(text) and (text[b - 1].isalnum() or text[b - 1] == "_") and (text[b].isalnum() or text[b] == "_"):
                b += 1
            rest = "".join(chars[b:])
            after = re.compile(r"(?:\s|/\*.*?\*/|//[^\n]*\n)*(.)", re.S).match(rest)
            if text[a:b] == "{":                         # an empty body, never closed: the range is placed on the `{`
                chars[b:b] = ["}"]
                continue
            if not "".join(chars[a:]).strip() and not (after and after[1] == "}"):
                # nothing but blanks after the opening brace: the analysis closed it there; so does the text
                chars[a:a] = ["}"]
                continue
            _blank_range(chars, text, starts, a, b)
            chars[a] = ";"
            if not (after and after[1] == "}"):          # the body was never closed: the analysis closed it
                if b - a < 2:
                    if "".join(chars[b:]).strip():
                        raise Unconstructible("an unclosed body of one character")
                    chars[b:b] = ["}"]                   # the end of the file: the brace goes after the character
                else:
                    chars[b - 1] = "}"
        else:                                    # declaration, token (lexical error)
            _blank_range(chars, text, starts, a, b)
    return "".join(chars) + "\n#endif" * endifs, [name for name in assumed if name]


_MARKER_LINES = re.compile(r"(?:\s|^#[^\n]*\n)*", re.M)


def rewrite_preprocessed(source, errors):
    """The same rewriting on the preprocessed text, for the Error ranges that lie in a macro expansion (they cannot be
    written back into the file's own text).  ``errors`` are ``unit.errors`` (offsets into ``source``); the text keeps
    its length, so the origins the preprocessor recorded stay valid.  -> (text, assumed names)."""
    chars = list(source)
    assumed = []

    def blank(a, b):
        for i in range(a, b):
            if chars[i] in "\r\n":
                continue
            if source[source.rfind("\n", 0, i) + 1:][:1] == "#":          # a line marker inside the range
                continue
            chars[i] = " "

    for error in errors:
        if error.assumed_type:
            found = _ASSUMED.search(error.message)
            if found:
                assumed.append(found[1])
            continue
        if error.stage == "preprocess":
            continue                             # (the preprocessing is the same in both analyses: nothing to write)
        a, b = error.start, max(error.end, error.start + 1)
        if error.granularity in ("statement", "block"):
            blank(a, b)
            chars[a] = ";"
        elif error.granularity == "body":
            after = _MARKER_LINES.match(source, b).end()
            blank(a, b)
            if chars[a] not in "\r\n":
                chars[a] = ";"
            if source[after:after + 1] != "}":
                if b - a < 2:
                    if _MARKER_LINES.fullmatch(source, b):       # the end of the unit: the brace goes after its last text
                        chars.append("}")
                        continue
                    raise Unconstructible("an unclosed body of one character")
                chars[b - 1] = "}"
        else:
            blank(a, b)
    return "".join(chars), assumed


# -- the graphs ------------------------------------------------------------------------------------------------
SOURCE_ATTRS = ("text", "src_text", "src_text_exact", "name", "callee_name")   # (name: of an expression written as its text)


def strip_errors(g, forced=None, assumed=()):
    """The graph without what ``IGNORED`` lists.

    Of a tolerant graph: the Error nodes go (cfg edges contracted).  Of a strict graph of the rewritten file:
    the nodes of the ``forced`` file go, except the typedefs of the assumed names, which stand for the Unresolved
    types the tolerant graph has for them (both are the node ``ASSUMED:name``; only its edges are compared)."""
    errors = {n for n, d in g.nodes(data=True) if d["kind"] == "Error"}
    rename = {}
    dropped = set(errors)
    for n, d in g.nodes(data=True):
        if forced is not None and d.get("file") == forced:
            if d["kind"] == "Type" and d.get("name") in assumed:
                rename[n] = f"ASSUMED:{d['name']}"
            else:
                dropped.add(n)
        elif d["kind"] == "Unresolved" and d.get("what") == "type" and d.get("name") in assumed:
            rename[n] = f"ASSUMED:{d['name']}"
    h = nx.MultiDiGraph()
    for key, value in g.graph.items():
        if key not in GRAPH_IGNORED:
            h.graph[key] = value
    if forced is not None and "files" in h.graph:
        h.graph["files"] = [f for f in h.graph["files"] if f != forced]
    for n, d in g.nodes(data=True):
        if n in rename:
            h.add_node(rename[n], kind="Assumed")
        elif n not in dropped:
            h.add_node(n, **{k: v for k, v in d.items() if k not in NODE_IGNORED})

    def targets(node, seen):
        """[(target, the out-edge's attributes)] after the Errors on the way."""
        out = []
        for _, v, d in g.out_edges(node, data=True):
            if d["layer"] != "cfg":
                continue
            if v in errors:
                if v not in seen:
                    out += targets(v, seen | {v})
            else:
                out.append((v, d))
        return out

    gaps = {}                      # parent -> the indexes of its children that went (Error, forced typedef)

    def gap(u, index):
        if g.nodes[u]["kind"] in ("Block", "File"):
            gaps.setdefault(u, []).append(index)

    for u, v, d in g.edges(data=True):
        if u in errors:
            continue                                     # an Error's own edges: contracted below
        if v in errors:
            if d["layer"] == "cfg":
                for w, out in targets(v, {v}):
                    if w not in dropped:
                        # a -> Error -> b is a -> b with a's attributes; a plain flow into the Error takes the
                        # label of the edge out of it (``loop-back`` from the last statement of a loop to its head)
                        h.add_edge(rename.get(u, u), rename.get(w, w), **(out if d.get("branch") == "flow" else d))
            elif d["layer"] == "ast" and g.nodes[u]["kind"] == "Block":
                gap(u, d["index"])                       # (the File's Errors come last: they shift no index)
            continue
        if u in dropped or u in rename:
            continue                                     # (what the forced typedef is made of)
        if v in dropped or (v in rename and d["layer"] == "ast"):
            if d["layer"] == "ast":
                gap(u, d["index"])                       # the forced file's typedef is a child of the file node
            continue
        h.add_edge(rename.get(u, u), rename.get(v, v), **d)
    for parent, indexes in gaps.items():
        for _, child, d in h.out_edges(parent, data=True):
            if d["layer"] == "ast" and h.nodes[child].get("kind") != "Macro":     # (macros are counted on their own)
                d["index"] -= sum(1 for i in indexes if i < d["index"])
    # an assumed type name that nothing kept uses (its only use was in a cut range) is no node of the tolerant graph
    h.remove_nodes_from([n for n, d in list(h.nodes(data=True)) if d.get("kind") == "Assumed" and h.degree(n) == 0])
    return h


def containing(g, errors):
    """The nodes whose source text holds the start of an Error range: their ``text`` is the broken source."""
    found = set()
    spans = [((e["line"], e["col"]), e["line"]) for e in errors]      # (where the error starts, its first line)
    for n, d in g.nodes(data=True):
        if d["kind"] == "Error" or d.get("end_line") is None:
            continue
        for start, end_line in spans:
            if (d["line"], d["col"]) <= start and end_line <= d["end_line"] and d["file"] == g.graph["main_file"]:  # holds its start
                found.add(n)
                break
    return found


def _same(a, b):
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def graph_diff(a, b, skip=lambda node, data: False, skip_edge=lambda u, v, d: False, fast=False,
               normalize=lambda data: data):
    """Differences of two graphs (node attributes, edges as a multiset), after dropping what ``skip`` says."""
    problems = []
    na = {n: d for n, d in a.nodes(data=True) if not skip(n, d)}
    nb = {n: d for n, d in b.nodes(data=True) if not skip(n, d)}
    # edges between two nodes of system headers (most of a graph) are compared by their number only
    system_a = {n for n, d in na.items() if d.get("in_system_header")} if fast else set()
    system_b = {n for n, d in nb.items() if d.get("in_system_header")} if fast else set()

    def clean(d):
        return normalize({k: v for k, v in d.items() if k not in ("path",)})
    for n, d in na.items():
        other = nb.get(n)
        if other is None:
            problems.append(("missing node", n))
            continue
        if clean(d) != clean(other):
            left, right = clean(d), clean(other)
            keys = sorted(k for k in set(left) | set(right) if left.get(k) != right.get(k))
            problems.append(("attributes differ", n, keys) + ((str(left.get(keys[0]))[:80], str(right.get(keys[0]))[:80])
                                                              if len(keys) == 1 else ()))
    for n in nb:
        if n not in na:
            problems.append(("extra node", n))

    def edge_key(u, v, d):
        return (u, v, json.dumps(d, sort_keys=True, default=str))
    system_edges_a = sum(1 for u, v, d in a.edges(data=True) if u in system_a and v in system_a)
    system_edges_b = sum(1 for u, v, d in b.edges(data=True) if u in system_b and v in system_b)
    if system_edges_a != system_edges_b:
        problems.append(("system header edges differ", str(system_edges_a), str(system_edges_b)))
    ea = Counter(edge_key(u, v, d) for u, v, d in a.edges(data=True)
                 if u in na and v in na and not (u in system_a and v in system_a) and not skip_edge(u, v, d))
    eb = Counter(edge_key(u, v, d) for u, v, d in b.edges(data=True)
                 if u in nb and v in nb and not (u in system_b and v in system_b) and not skip_edge(u, v, d))
    for key, count in (ea - eb).items():
        problems.append(("missing edge", key[0], key[1], key[2][:80]))
    for key, count in (eb - ea).items():
        problems.append(("extra edge", key[0], key[1], key[2][:80]))
    return problems


def equivalence_diff(strict, tolerant, forced=None, assumed=()):
    """Differences between the strict graph of the rewritten file and the tolerant graph of the broken one."""
    broken = containing(tolerant, tolerant.graph["errors"])
    stripped = strip_errors(tolerant, None, assumed)
    other = strip_errors(strict, forced, assumed)
    for graph in (stripped, other):
        for n in broken:
            if n in graph:
                for key in SOURCE_ATTRS:
                    graph.nodes[n].pop(key, None)
    if any(e["message"].startswith("unterminated #") for e in tolerant.graph["errors"]):
        for graph in (stripped, other):                  # (the #endif of the rewritten file is a line the other lacks)
            for n, d in graph.nodes(data=True):
                if d["kind"] == "File":
                    d.pop("inactive_regions", None)
    if assumed:
        # the type class of a function pointer's parameter that has an assumed type name: '?' (unknown) in the tolerant
        # graph, 'I' (the forced ``typedef int``) in the strict one
        for graph in (stripped, other):
            if "fp_ir" in graph.graph:
                graph.graph["fp_ir"] = str(graph.graph["fp_ir"]).replace("'I')", "'?')")
    problems = graph_diff(other, stripped, fast=True)
    for key in sorted(set(other.graph) | set(stripped.graph)):
        if not _same(other.graph.get(key), stripped.graph.get(key)):
            x, y = str(other.graph.get(key)), str(stripped.graph.get(key))
            i = next((k for k in range(min(len(x), len(y))) if x[k] != y[k]), 0)
            problems.append(("graph attribute differs", key, x[max(i - 40, 0):i + 60], y[max(i - 40, 0):i + 60]))
    return problems
