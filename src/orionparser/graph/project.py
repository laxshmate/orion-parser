"""Project analysis: several C translation units merged into one graph (docs/specs/c-property-graph-spec.md §7).

    g = build_project("src/")                         # every .c below, or src/compile_commands.json if present
    g = build_project("build/compile_commands.json")  # per-file -I/-isystem/-D/-U/-include/-std
    g = build_project(["a.c", "b.c"], include_dirs=["inc"], jobs=4)
    g.graph["units"]          # [{file, preprocessor, cache_hit, error?}, …]
    g.graph["warnings"]       # e.g. two external definitions of one name (ODR)
    g.graph["ignored_flags"]  # compile_commands flags that were not used, by kind

Merging (``merge_graphs``):

* Func / Var with external linkage and the same name become one node, the definition being
  the representative; declarations, calls and refs of the other units are re-pointed to it, and
  an ``external`` Call becomes ``direct`` when another unit defines the callee.  A Var defined
  with an initializer wins over tentative definitions (``int x;``), which win over declarations.
* Two or more external definitions of one name (an ODR violation): every definition stays its
  own node, declarations and calls go to the first one, and ``warnings`` says so.
* ``static`` entities — also ``static inline`` functions defined in a shared header — stay one
  per unit (internal linkage: each unit calls its own copy); a clashing ID gets ``@<unit>``.
* File, Type, Macro and file-scope members / enumerators are merged on ``file`` + ``line`` +
  ``name``; Unresolved names (an undeclared callee or symbol) on their name.
* A function only declared in the project stays an ``external`` callee (its declaration Func).
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re

import networkx as nx

from . import model as M


_NUMBERED = re.compile(r"#\d+$")


def merge_key(node, data):
    """What identifies the node across units, or None if it stays per unit."""
    kind = data["kind"]
    local = _NUMBERED.search(node) is not None   # `path::symbol#n`: inside a function or initializer
    if kind == M.FILE:
        return (kind, data["file"])
    if kind == M.FUNC:
        return None if data.get("storage") == "static" else (kind, data["name"])
    if kind == M.VAR:
        role = data.get("role")
        if role == "global":
            return None if data.get("storage") == "static" else (kind, data["name"])
        if role in ("field", "enumerator") and not local:
            return (kind, role, data["file"], data["line"], data["name"], data.get("scope"))
        return None
    if kind in (M.TYPE, M.MACRO) and not local:
        return (kind, data["file"], data["line"], data["name"], data.get("category"))
    if kind == M.UNRESOLVED and not local:
        return (kind, data["what"], data["name"])
    return None


def _strength(data):
    """2 = definition (a Var with initializer), 1 = tentative definition, 0 = declaration."""
    if not data.get("is_definition"):
        return 0
    return 1 if data.get("tentative") else 2


def merge_graphs(graphs):
    """Merge unit graphs (from ``build_c_graph``) into one ``nx.MultiDiGraph``."""
    # External definitions per name: more than one strong definition is an ODR violation.
    strong = defaultdict(list)
    for position, g in enumerate(graphs):
        for node, data in g.nodes(data=True):
            if data["kind"] in (M.FUNC, M.VAR) and _strength(data) == 2:
                key = merge_key(node, data)
                if key is not None and key[0] in (M.FUNC, M.VAR) and len(key) == 2:
                    strong[key].append((position, node))
    warnings = []
    separate = {}
    for key, places in strong.items():
        if len(places) > 1:
            where = ", ".join(f"{graphs[p].nodes[n]['file']}:{graphs[p].nodes[n]['line']}" for p, n in places)
            warnings.append({"level": "warn", "message": f"{key[1]} が外部結合で複数回定義されている (ODR 違反): {where}"})
            for index, place in enumerate(places[1:], 1):
                separate[place] = key + ("odr", index)

    def key_of(position, node, data):
        return separate.get((position, node)) or merge_key(node, data)

    best = {}
    for position, g in enumerate(graphs):
        for node, data in g.nodes(data=True):
            key = key_of(position, node, data)
            if key is None:
                continue
            current = best.get(key)
            if current is None or _strength(data) > _strength(graphs[current[0]].nodes[current[1]]):
                best[key] = (position, node)
    merged = nx.MultiDiGraph()
    representative = {}
    for key, (position, node) in best.items():
        name = node if node not in merged else f"{node}@{graphs[position].graph.get('tu', position)}"
        merged.add_node(name, **graphs[position].nodes[node])
        representative[key] = name
    seen_edges = set()
    units = []
    for position, g in enumerate(graphs):
        tu = g.graph.get("tu", str(position))
        units.append({k: g.graph.get(k) for k in ("tu", "main_file", "source", "preprocessor")})
        mapping = {}
        for node, data in g.nodes(data=True):
            key = key_of(position, node, data)
            if key is not None:
                mapping[node] = representative[key]
                continue
            name = node if node not in merged else f"{node}@{tu}"
            merged.add_node(name, **data)
            mapping[node] = name
        for u, v, data in g.edges(data=True):
            attrs = dict(data)
            if "var" in attrs and attrs["var"] in mapping:
                attrs["var"] = mapping[attrs["var"]]
            signature = (mapping[u], mapping[v], tuple(sorted(attrs.items())))
            if signature in seen_edges:
                continue
            seen_edges.add(signature)
            merged.add_edge(mapping[u], mapping[v], **attrs)
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.CALL and data.get("resolved") == M.EXTERNAL:
            for _, target, edge in merged.out_edges(node, data=True):
                if edge["layer"] == M.CALL_LAYER and merged.nodes[target].get("is_definition"):
                    data["resolved"] = M.DIRECT
    _link_implicit_calls(merged)
    merged.graph.update({"language": "c", "units": units, "warnings": warnings,
                         "schema": M.GRAPH_SCHEMA_VERSION})
    roots = {g.graph.get("root") for g in graphs if g.graph.get("root")}
    if len(roots) == 1:
        merged.graph["root"] = roots.pop()
    return merged


def _link_implicit_calls(merged):
    """An implicit call (no declaration in its unit) reaches the external definition of that name in
    another unit, as the linker would: its call / ref edges move from the Unresolved callee to the Func
    (certainty direct; the Call keeps resolved=implicit and gets ``linked=True``)."""
    definitions = {}
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.FUNC and data.get("is_definition") and data.get("storage") != "static":
            definitions.setdefault(data["name"], node)
    for node, data in list(merged.nodes(data=True)):
        if data["kind"] != M.UNRESOLVED or data.get("what") != M.WHAT_CALLEE \
                or data.get("reason") != M.REASON_IMPLICIT or data["name"] not in definitions:
            continue
        target = definitions[data["name"]]
        for source, _, key, edge in list(merged.in_edges(node, keys=True, data=True)):
            attrs = dict(edge)
            if attrs["layer"] == M.CALL_LAYER:
                attrs["certainty"] = M.CERTAIN
                merged.nodes[source]["linked"] = True
            merged.remove_edge(source, node, key)
            merged.add_edge(source, target, **attrs)
        if merged.degree(node) == 0:
            merged.remove_node(node)


# -- compile_commands.json ---------------------------------------------------------
def split_command(command):
    """Split a compile command like a POSIX shell for quotes, but keep Windows backslashes:
    a backslash only escapes a following double quote or backslash inside quotes."""
    words, current, quoted, active, index = [], [], None, False, 0
    while index < len(command):
        char = command[index]
        if quoted:
            if char == "\\" and index + 1 < len(command) and command[index + 1] in (quoted, "\\") and quoted == '"':
                current.append(command[index + 1])
                index += 2
                continue
            if char == quoted:
                quoted = None
            else:
                current.append(char)
        elif char in "\"'":
            quoted, active = char, True
        elif char.isspace():
            if active or current:
                words.append("".join(current))
            current, active = [], False
        else:
            current.append(char)
            active = True
        index += 1
    if active or current:
        words.append("".join(current))
    return words


_WITH_VALUE = {"-I": "include_dirs", "-isystem": "system_include_dirs", "-iquote": "include_dirs",
               "-idirafter": "system_include_dirs", "-D": "defines", "-U": "undefines",
               "-include": "forced_includes"}
_SKIP_VALUE = {"-o", "-MF", "-MT", "-MQ", "-x", "-arch", "-target", "-Xclang", "-Xpreprocessor", "-Xlinker",
               "-imacros", "-isysroot", "--sysroot", "-B", "-L", "-l"}


def parse_arguments(arguments, directory, source):
    """Per-file options from one compile command's argument list (the compiler first)."""
    options = {"include_dirs": [], "system_include_dirs": [], "defines": [], "undefines": [],
               "forced_includes": [], "standard": None}
    ignored = Counter()
    base = Path(directory)

    def path(value):
        candidate = Path(value)
        return str(candidate if candidate.is_absolute() else (base / candidate))

    words = list(arguments[1:])
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        matched = next((flag for flag in sorted(_WITH_VALUE, key=len, reverse=True) if word.startswith(flag)), None)
        if matched is not None and (word == matched or matched in ("-I", "-D", "-U")):
            value = word[len(matched):]
            if not value:
                if index >= len(words):
                    break
                value = words[index]
                index += 1
            field = _WITH_VALUE[matched]
            if field == "undefines":     # a later -U cancels an earlier -D (the preprocessor puts -U first)
                options["defines"] = [d for d in options["defines"] if d.split("=", 1)[0] != value]
            options[field].append(path(value) if field in ("include_dirs", "system_include_dirs",
                                                           "forced_includes") else value)
        elif word.startswith("-std="):
            options["standard"] = word[len("-std="):]
        elif word in _SKIP_VALUE:
            ignored[word] += 1
            index += 1
        elif word.startswith("-"):
            ignored[re.sub(r"[=:].*$", "", word)] += 1
        elif os.path.normcase(path(word)) == os.path.normcase(str(source)):
            continue
        else:
            ignored["<operand>"] += 1
    return options, ignored


def read_compile_commands(path):
    """[(source path, options)] of the C files of a compile_commands.json, and the ignored flags."""
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    units, ignored, seen = [], Counter(), set()
    for entry in entries:
        directory = entry.get("directory") or str(Path(path).parent)
        source = Path(entry["file"])
        if not source.is_absolute():
            source = Path(directory) / source
        source = Path(os.path.normpath(source))
        if source.suffix.lower() not in (".c", ".i"):
            ignored["<non-C file>"] += 1
            continue
        if os.path.normcase(str(source)) in seen:
            ignored["<duplicate entry>"] += 1
            continue
        seen.add(os.path.normcase(str(source)))
        arguments = entry.get("arguments") or split_command(entry.get("command", ""))
        options, skipped = parse_arguments(arguments, directory, source)
        ignored.update(skipped)
        units.append((source, options))
    return units, dict(ignored)


def collect_units(target, include_dirs=(), defines=(), compile_commands=None, **common):
    """[(path, options)] for a folder / compile_commands.json / list of files, and ignored flags.

    Options given here (include_dirs, defines and ``common``: system_include_dirs, undefines,
    forced_includes, standard) are added to those of compile_commands.
    """
    database = Path(compile_commands) if compile_commands else None
    files = None
    if database is None and not isinstance(target, (list, tuple)):
        target = Path(target)
        if target.is_file() and target.name == "compile_commands.json":
            database = target
        elif target.is_dir():
            if (target / "compile_commands.json").is_file():
                database = target / "compile_commands.json"
            else:
                files = sorted(p for p in target.rglob("*.c") if p.is_file())
        else:
            files = [target]
    elif files is None and database is None:
        files = [Path(p) for p in target]
    if database is not None:
        units, ignored = read_compile_commands(database)
    else:
        units, ignored = [(Path(p), {}) for p in files], {}
    out = []
    for path, options in units:
        options = dict(options)
        options["include_dirs"] = list(options.get("include_dirs", [])) + list(include_dirs)
        options["defines"] = list(options.get("defines", [])) + list(defines)
        for name, value in common.items():
            if name == "standard":
                options[name] = options.get(name) or value
            elif value:
                options[name] = list(options.get(name) or []) + list(value)
        out.append((Path(path), options))
    return out, ignored


def _build_one(job):
    path, options, root, use_cache, cache_dir = job
    from .cache import load_or_build
    options = {k: v for k, v in options.items() if v}
    include_dirs = options.pop("include_dirs", ())
    defines = options.pop("defines", ())
    try:
        graph = load_or_build(path, include_dirs=include_dirs, defines=defines, root=root,
                              use_cache=use_cache, cache_dir=cache_dir, **options)
        return str(path), graph, None
    except (ValueError, OSError) as error:
        return str(path), None, str(error)


def build_project(target, include_dirs=(), defines=(), root=None, compile_commands=None, jobs=1,
                  use_cache=True, cache_dir=None, **options):
    """Analyze every translation unit of ``target`` and merge them (§7).

    ``target``: a folder (every .c below it, or its compile_commands.json), a compile_commands.json,
    or a list of files.  Files that fail are listed in ``g.graph["units"]`` with their ``error``;
    the others are merged.  ``options`` (system_include_dirs, undefines, forced_includes, standard)
    apply to every unit, in addition to its own compile_commands flags.
    """
    units, ignored = collect_units(target, include_dirs, defines, compile_commands, **options)
    if root is None:
        if not isinstance(target, (list, tuple)) and Path(target).is_dir():
            root = Path(target)
        elif units:
            root = Path(os.path.commonpath([str(p.absolute().parent) for p, _ in units]))
    jobs_list = [(path, options, root, use_cache, cache_dir) for path, options in units]
    if jobs > 1 and len(jobs_list) > 1:
        import multiprocessing
        with multiprocessing.Pool(min(jobs, len(jobs_list))) as pool:
            results = pool.map(_build_one, jobs_list, chunksize=1)
    else:
        results = [_build_one(job) for job in jobs_list]
    graphs = [graph for _, graph, _ in results if graph is not None]
    merged = merge_graphs(graphs)
    listing = []
    for path, graph, error in results:
        entry = {"file": path}
        if graph is not None:
            entry["preprocessor"] = graph.graph.get("preprocessor")
            entry["cache_hit"] = graph.graph.get("cache", {}).get("hit", False)
            entry["tu"] = graph.graph.get("tu")
        else:
            entry["error"] = error
        listing.append(entry)
    merged.graph["units"] = listing
    merged.graph["ignored_flags"] = ignored
    if root is not None:
        merged.graph["root"] = str(root)
    return merged


def failed_units(graph):
    return [unit for unit in graph.graph.get("units", ()) if unit.get("error")]
