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
import shlex

import networkx as nx

from . import model as M
from .c_indirect import remap_facts, resolve_indirect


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
    """Which declaration represents a name: 2 = definition (a Var with initializer), 1.5 = weak definition,
    1 = tentative definition, 0.5 = inline definition (C17 6.7.4p7: not the external one), 0 = declaration."""
    if not data.get("is_definition"):
        return 0
    if data.get("inline_definition"):
        return 0.5
    if data.get("tentative"):
        return 1
    if data.get("weak"):
        return 1.5
    return 2


def _merge_decls(node, decls):
    """Add the file-scope declaration records of another unit's node to the merged node (each declaration once)."""
    have = node.setdefault("decls", [])
    seen = {(d["file"], d["line"], d["col"]) for d in have}
    for record in decls:
        place = (record["file"], record["line"], record["col"])
        if place not in seen:
            seen.add(place)
            have.append(dict(record))


def _frozen(value):
    """A hashable stand-in for an edge attribute value: equal contents (whatever the key order of the dicts)
    give equal results.  The block-scope declaration edges carry dicts and lists (decl_place, param_places,
    decl_children, spec §12.4)."""
    if isinstance(value, dict):
        return dict, frozenset((key, _frozen(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return type(value), tuple(map(_frozen, value))
    if isinstance(value, set):
        return set, frozenset(map(_frozen, value))
    return value


def merge_graphs(graphs):
    """Merge unit graphs (from ``build_c_graph``) into one ``nx.MultiDiGraph``.

    Call targets for a name with external linkage: the strong (not weak, not inline) definition; when
    several strong definitions exist (an ODR violation, reported in ``warnings``), a unit that defines the
    name itself keeps its own definition and every other unit gets the first one.  With only weak
    definitions, the first weak one (an ``info``).  An inline definition stands only for its own unit, and
    only when the project has no external definition of the name.
    """
    external_defined = {data["name"] for g in graphs for _, data in g.nodes(data=True)
                        if data["kind"] == M.FUNC and data.get("is_definition") and data.get("storage") != "static"
                        and not data.get("inline_definition")}

    def base_key(node, data):
        if data["kind"] == M.FUNC and data.get("inline_definition"):
            return None                                # an inline definition stays in its unit (own node)
        return merge_key(node, data)

    definitions = defaultdict(lambda: defaultdict(list))   # key -> strength -> [(position, node)]
    for position, g in enumerate(graphs):
        for node, data in g.nodes(data=True):
            if data["kind"] in (M.FUNC, M.VAR) and _strength(data) in (2, 1.5):
                key = base_key(node, data)
                if key is not None and len(key) == 2:
                    definitions[key][_strength(data)].append((position, node))
    warnings = []
    separate = {}
    overridden = {}                                    # separate key of a weak definition -> chosen key
    for key, by_strength in definitions.items():
        strong = by_strength.get(2, [])
        places = {}
        for position, node in strong:                # one definition = one file:line (a header included twice)
            data = graphs[position].nodes[node]
            places.setdefault((data["file"], data["line"]), []).append((position, node))
        if len(places) > 1:
            where = ", ".join(f"{file}:{line}" for file, line in places)
            warnings.append({"level": "warn",
                             "message": f"{key[1]} が外部結合で複数回定義されている (ODR 違反): {where}。"
                                        "その定義のある翻訳単位の呼び出しは自分の定義へ、それ以外は最初の定義へ結ぶ"})
            for index, ((file, line), found) in enumerate(list(places.items())[1:], 1):
                for place in found:
                    separate[place] = key + ("odr", file, line)
        weak = by_strength.get(1.5, [])
        weak_places = {(graphs[p].nodes[n]["file"], graphs[p].nodes[n]["line"]) for p, n in weak}
        if not strong and len(weak_places) > 1:
            where = ", ".join(f"{file}:{line}" for file, line in sorted(weak_places))
            warnings.append({"level": "info",
                             "message": f"{key[1]} は weak の定義だけが複数ある: {where}。最初の定義へ結ぶ"})
        # the weak definitions the linker does not pick keep their own node (their body stays theirs);
        # calls to them are moved to the chosen definition below
        first_weak = None if strong else (graphs[weak[0][0]].nodes[weak[0][1]]["file"],
                                          graphs[weak[0][0]].nodes[weak[0][1]]["line"]) if weak else None
        for position, node in weak:
            data = graphs[position].nodes[node]
            if (data["file"], data["line"]) != first_weak:
                separate[(position, node)] = key + ("weak", data["file"], data["line"])
                overridden[key + ("weak", data["file"], data["line"])] = key

    def key_of(position, node, data):
        return separate.get((position, node)) or base_key(node, data)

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
        if "decls" in merged.nodes[name]:
            merged.nodes[name]["decls"] = [dict(d) for d in merged.nodes[name]["decls"]]
        representative[key] = name
    seen_edges = set()
    include_edges = {}
    facts = {}
    units = []
    errors, seen_errors, assumed = [], set(), {}
    for position, g in enumerate(graphs):
        tu = g.graph.get("tu", str(position))
        units.append({k: g.graph.get(k) for k in ("tu", "main_file", "source", "preprocessor")})
        mapping = {}
        for node, data in g.nodes(data=True):
            key = key_of(position, node, data)
            if key is not None:
                mapping[node] = representative[key]
                if data.get("decls"):
                    _merge_decls(merged.nodes[representative[key]], data["decls"])
                continue
            name = node if node not in merged else f"{node}@{tu}"
            merged.add_node(name, **data)
            mapping[node] = name
        for u, v, data in g.edges(data=True):
            attrs = dict(data)
            if attrs["layer"] == M.INCLUDE:
                # one edge per (includer, included, line); `skipped` (a guard kept the file from being entered)
                # holds only if it held in every unit
                place = (mapping[u], mapping[v], attrs["line"])
                if place in include_edges:
                    edge = include_edges[place]
                    if "skipped" in edge and "skipped" in attrs:
                        edge["skipped"] = edge["skipped"] and attrs["skipped"]
                    continue
                key = merged.add_edge(mapping[u], mapping[v], **attrs)
                include_edges[place] = merged[mapping[u]][mapping[v]][key]
                continue
            if "var" in attrs and attrs["var"] in mapping:
                attrs["var"] = mapping[attrs["var"]]
            if "decl_children" in attrs:     # node IDs too; a new list: the unit graph keeps its own
                attrs["decl_children"] = [mapping.get(child, child) for child in attrs["decl_children"]]
            signature = (mapping[u], mapping[v],
                         tuple((name, _frozen(value)) for name, value in sorted(attrs.items())))
            if signature in seen_edges:
                continue
            seen_edges.add(signature)
            merged.add_edge(mapping[u], mapping[v], **attrs)
        facts.update(dict.fromkeys(remap_facts(g.graph.get(M.FP_IR_KEY, ()), mapping)))
        for error in g.graph.get("errors", ()):
            place = (error["file"], error["line"], error["col"], error["message"])
            if place not in seen_errors:
                seen_errors.add(place)
                errors.append({**error, "id": mapping.get(error["id"], error["id"]), "unit": tu})
        for item in g.graph.get("assumed_types", ()):
            assumed.setdefault(item["name"], item)
    # calls to an inline definition go to the external definition when the project has one (C17 6.7.4p7);
    # calls to a weak definition the linker does not pick go to the chosen one
    moves = [(node, representative.get((M.FUNC, data["name"]))) for node, data in merged.nodes(data=True)
             if data["kind"] == M.FUNC and data.get("inline_definition") and data["name"] in external_defined]
    moves += [(representative[weak_key], representative.get(chosen)) for weak_key, chosen in overridden.items()
              if weak_key in representative]
    for node, external in moves:
        if external is None or external == node:
            continue
        for source, _, key, edge in list(merged.in_edges(node, keys=True, data=True)):
            if edge["layer"] == M.CALL_LAYER or (edge["layer"] == M.REF and edge.get("access") == "call"):
                merged.remove_edge(source, node, key)
                merged.add_edge(source, external, **edge)
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.CALL and data.get("resolved") == M.EXTERNAL:
            for _, target, edge in merged.out_edges(node, data=True):
                if edge["layer"] == M.CALL_LAYER and merged.nodes[target].get("is_definition"):
                    data["resolved"] = M.DIRECT
    _link_implicit_calls(merged)
    header_macros = {}
    for g in graphs:
        for macro in g.graph.get("header_macros", ()):
            header_macros.setdefault((macro["file"], macro["line"], macro["name"]), macro)
    merged.graph[M.FP_IR_KEY] = list(facts)
    merged.graph.update({"language": "c", "units": units, "warnings": warnings,
                         "schema": M.GRAPH_SCHEMA_VERSION, "header_macros": list(header_macros.values()),
                         "errors": errors, "assumed_types": list(assumed.values())})
    roots = {g.graph.get("root") for g in graphs if g.graph.get("root")}
    if len(roots) == 1:
        merged.graph["root"] = roots.pop()
    resolve_indirect(merged)       # candidate callees of function-pointer calls, across the units
    return merged


def _link_implicit_calls(merged):
    """An implicit call (no declaration in its unit) reaches the external definition of that name in
    another unit, as the linker would: its call / ref edges move from the Unresolved callee to the Func
    (certainty direct; the Call keeps resolved=implicit and gets ``linked=True``)."""
    definitions = {}
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.FUNC and data.get("is_definition") and data.get("storage") != "static" \
                and not data.get("inline_definition"):
            definitions.setdefault(data["name"], node)
    # an implicit call refers to its unit's implicit Func (spec §6.1); merged by name with the definition of
    # another unit, the call is linked
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.CALL and data.get("resolved") == M.IMPLICIT and not data.get("declared_later"):
            for _, target, edge in merged.out_edges(node, data=True):
                if edge["layer"] == M.CALL_LAYER and merged.nodes[target]["kind"] == M.FUNC \
                        and merged.nodes[target].get("is_definition"):
                    data["linked"] = True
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
_WINDOWS_COMMAND = re.compile(r'(?:^|[\s"=])[A-Za-z]:\\|^\s*"?[^\s"]*?(?:\bcl|clang-cl)(?:\.exe)?"?(?:\s|$)',
                              re.IGNORECASE)


def split_command(command):
    """Split the ``command`` of a compile_commands.json entry into arguments.

    POSIX shell rules (``shlex``), as CMake's Makefile / Ninja generators write them — unless the command
    is a Windows one: a cl / clang-cl driver, or a path like ``C:\\…`` outside quotes.  Those follow the
    MSVC runtime rules (CommandLineToArgvW): a backslash is literal except before a double quote
    (2n backslashes + quote → n backslashes and a quote delimiter; 2n+1 → n backslashes and a quote).
    """
    if not _WINDOWS_COMMAND.search(command):
        return shlex.split(command, posix=True)
    words, current, quoted, active, index = [], [], False, False, 0
    while index < len(command):
        char = command[index]
        if char == "\\":
            run = 0
            while index < len(command) and command[index] == "\\":
                run += 1
                index += 1
            if index < len(command) and command[index] == '"':
                current.append("\\" * (run // 2))
                if run % 2:
                    current.append('"')
                    index += 1
                active = True
                continue
            current.append("\\" * run)
            active = True
            continue
        if char == '"':
            quoted, active = not quoted, True
        elif char.isspace() and not quoted:
            if active:
                words.append("".join(current))
            current, active = [], False
        else:
            current.append(char)
            active = True
        index += 1
    if active:
        words.append("".join(current))
    return words


_WITH_VALUE = {"-I": "include_dirs", "-isystem": "system_include_dirs", "-iquote": "quote_dirs",
               "-idirafter": "after_dirs", "-D": "defines", "-U": "undefines",
               "-include": "forced_includes", "-imacros": "imacros"}
# cl / clang-cl spell them with a slash
_CL_FLAGS = {"/I": "-I", "/D": "-D", "/U": "-U", "/FI": "-include", "-FI": "-include"}
_SKIP_VALUE = {"-o", "-MF", "-MT", "-MQ", "-x", "-arch", "-target", "-Xclang", "-Xpreprocessor", "-Xlinker",
               "-isysroot", "--sysroot", "-B", "-L", "-l"}


def parse_arguments(arguments, directory, source):
    """Per-file options from one compile command's argument list (the compiler first)."""
    options = {"include_dirs": [], "system_include_dirs": [], "defines": [], "undefines": [],
               "forced_includes": [], "standard": None, "quote_dirs": [], "after_dirs": [], "imacros": []}
    ignored = Counter()
    base = Path(directory)
    driver = Path(str(arguments[0]).replace("\\", "/")).name.lower() if arguments else ""
    cl_style = driver in ("cl", "cl.exe", "clang-cl", "clang-cl.exe")

    def path(value):
        candidate = Path(value)
        return str(candidate if candidate.is_absolute() else (base / candidate))

    words = list(arguments[1:])
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if cl_style:
            prefix = next((f for f in sorted(_CL_FLAGS, key=len, reverse=True) if word.startswith(f)), None)
            if prefix is not None:
                word = _CL_FLAGS[prefix] + word[len(prefix):]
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
            options[field].append(path(value) if field in ("include_dirs", "system_include_dirs", "quote_dirs",
                                                           "after_dirs", "forced_includes", "imacros") else value)
        elif word.startswith("-std=") or (cl_style and word.lower().startswith("/std:")):
            options["standard"] = word.split("=", 1)[1] if word.startswith("-std=") else word.split(":", 1)[1]
        elif word in _SKIP_VALUE:
            ignored[word] += 1
            index += 1
        elif word.startswith("-") or (cl_style and word.startswith("/") and not Path(word).suffix):
            ignored[re.sub(r"[=:].*$", "", word)] += 1
        elif os.path.normcase(path(word)) == os.path.normcase(str(source)):
            continue
        else:
            ignored["<operand>"] += 1
    return options, ignored


def read_compile_commands(path):
    """[(source path, options)] of the C files of a compile_commands.json, the ignored flags and warnings.

    A relative ``directory`` is taken from the folder of the compile_commands.json.  A file listed again
    with other flags (another configuration) is analyzed once, with its first entry; the others are
    counted in a warning.
    """
    path = Path(path)
    entries = json.loads(path.read_text(encoding="utf-8"))
    units, ignored, seen, warnings = [], Counter(), {}, []
    for entry in entries:
        directory = Path(entry.get("directory") or path.parent)
        if not directory.is_absolute():
            directory = path.parent / directory
        source = Path(entry["file"])
        if not source.is_absolute():
            source = directory / source
        source = Path(os.path.normpath(source))
        if source.suffix not in (".c", ".i"):
            ignored["<non-C file>"] += 1
            continue
        key = os.path.normcase(str(source))
        if key in seen:
            seen[key] += 1
            continue
        seen[key] = 0
        arguments = entry.get("arguments") or split_command(entry.get("command", ""))
        options, skipped = parse_arguments(arguments, directory, source)
        ignored.update(skipped)
        units.append((source, options))
    for key, extra in seen.items():
        if extra:
            source = next(s for s, _ in units if os.path.normcase(str(s)) == key)
            warnings.append({"level": "warn", "message": f"{source} は compile_commands.json に別の構成でも {extra} 行"
                                                         "あるが、最初の行だけを解析した (同じファイルの別構成を省いた)"})
    return units, dict(ignored), warnings


def collect_units(target, include_dirs=(), defines=(), compile_commands=None, **common):
    """[(path, options)] for a folder / compile_commands.json / list of files, ignored flags, warnings.

    A folder gives every ``*.c`` below it (lower-case ``.c`` only: ``.C`` is C++), unless it holds a
    compile_commands.json.  Options given here (include_dirs, defines and ``common``: system_include_dirs,
    undefines, forced_includes, standard) are added to those of compile_commands.
    """
    database = Path(compile_commands) if compile_commands else None
    files = None
    if database is None:
        if target is None:
            raise ValueError("build_project needs a folder, a compile_commands.json or files")
        if isinstance(target, (list, tuple)):
            files = [Path(p) for p in target]
        else:
            target = Path(target)
            if target.is_file() and target.name == "compile_commands.json":
                database = target
            elif target.is_dir():
                if (target / "compile_commands.json").is_file():
                    database = target / "compile_commands.json"
                else:
                    files = sorted(p for p in target.rglob("*") if p.suffix == ".c" and p.is_file())
            else:
                files = [target]
    warnings = []
    if database is not None:
        units, ignored, warnings = read_compile_commands(database)
    else:
        units, ignored = [(Path(p), {}) for p in files], {}
    unknown = sorted(set(common) - _LIST_OPTIONS - _FLAG_OPTIONS - {"standard"})
    if unknown:
        raise TypeError(f"build_project: unknown option {unknown[0]!r}")
    out = []
    for path, options in units:
        options = dict(options)
        options["include_dirs"] = list(options.get("include_dirs", [])) + list(include_dirs)
        options["defines"] = list(options.get("defines", [])) + list(defines)
        for name, value in common.items():
            if name == "standard":
                options[name] = options.get(name) or value
            elif name in _FLAG_OPTIONS:
                options[name] = bool(value)      # (True or False: both reach every unit, audit6 R33)
            elif value:
                options[name] = list(options.get(name) or []) + list(value)
        out.append((Path(path), options))
    return out, ignored, warnings


# analyze_c_unit's options a project passes on: lists (added to each unit's own compile_commands flags) and flags
_LIST_OPTIONS = frozenset({"system_include_dirs", "undefines", "forced_includes", "quote_dirs", "after_dirs",
                           "imacros"})
_FLAG_OPTIONS = frozenset({"tolerant", "lenient", "gnu_extensions"})


def _build_one(job):
    path, options, root, use_cache, cache_dir = job
    from .cache import load_or_build
    # (an empty list or None is the default; a flag is kept as it is - gnu_extensions=False is the strict mode)
    options = {k: v for k, v in options.items() if v or isinstance(v, bool)}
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
    the others are merged.  ``options`` (system_include_dirs, undefines, forced_includes, quote_dirs, after_dirs,
    imacros, standard, and the flags tolerant, lenient, gnu_extensions) apply to every unit, in addition to its own
    compile_commands flags; another name is a TypeError.  A target profile of another architecture than
    ``ORION_CLANG_TARGET`` is a TargetMismatch here, before any unit (not a failure of every unit).
    """
    from orionparser.languages.c.targets import find_target
    find_target()
    units, ignored, unit_warnings = collect_units(target, include_dirs, defines, compile_commands, **options)
    if root is None:
        if target is not None and not isinstance(target, (list, tuple)) and Path(target).is_dir():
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
    merged.graph["warnings"] = unit_warnings + merged.graph.get("warnings", [])
    if root is not None:
        merged.graph["root"] = str(root)
    return merged


def failed_units(graph):
    return [unit for unit in graph.graph.get("units", ()) if unit.get("error")]
