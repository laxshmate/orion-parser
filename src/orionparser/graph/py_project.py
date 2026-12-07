"""Several Python modules → one property graph (python-property-graph-spec.md §14.2).

    g = build_py_project("path/to/project")          # a folder (recursively) or a list of .py files
    g.graph["units"]     # [{"file", "module", "package", "error"?, "skipped"?}]
    g.graph["modules"]   # {module name: file}

Each module is built on its own (``py_builder``, through ``py_cache``); the graphs are merged (node IDs
are already unique: they start with the file's path relative to the project root) and the imports are
resolved across modules:

* module names: from the import root (``root``, else ``<target>/src`` when the target has a ``src/``
  layout, else the target folder); ``pkg/__init__.py`` is ``pkg``; folders without ``__init__.py``
  are namespace packages;
* ``import a.b`` / ``import a.b as c`` / ``from a import b`` (an attribute of ``a`` first, then the
  submodule ``a.b``, as the import system does) / relative imports / ``from a import *`` (``__all__``
  when it is a literal list, otherwise the public names) / re-exports followed through ``__init__.py``
  chains (a cycle stops with an Unresolved reason) / imports under ``try`` or inside functions (each
  binding is a candidate) / ``importlib.import_module("lit")`` and ``__import__("lit")`` (include edges
  marked ``candidate``);
* calls through an imported name become call edges to the definition (``direct`` when it is the one
  undecorated def, else ``candidate``); calls of methods whose receiver's class is known (``self``,
  ``cls``, ``C.m``, ``C(...).m()``, ``x: C``, ``x = C()``) are looked up in the class and its bases in
  C3 order across modules (``candidate``; ``direct`` only for a new object whose method no subclass of
  the project overrides);
* what stays outside the project keeps its Unresolved node, with ``external_module`` and ``stdlib``
  (``sys.stdlib_module_names``).
"""
from __future__ import annotations

from collections import defaultdict
import os
from pathlib import Path
import sys
import time

import networkx as nx

from . import model as M
from . import py_model as P

SKIP_DIRS = {"__pycache__", "node_modules", "site-packages", "venv", ".venv", "env", ".env", ".tox", ".nox",
             "build", "dist", ".git", ".hg", ".mypy_cache", ".pytest_cache"}
STDLIB = frozenset(getattr(sys, "stdlib_module_names", ()))
# Raise when the merge / resolution changes what it produces: cached project graphs of another version
# are rebuilt (the per-module graphs follow py_model.PY_GRAPH_SCHEMA_VERSION).
PY_PROJECT_VERSION = 4


class PyProjectError(ValueError):
    pass


# =============================================================================================
# files and module names
# =============================================================================================
def collect_files(target):
    """(files, skipped): every ``.py`` under ``target`` (a folder) or the given files."""
    skipped = []
    if isinstance(target, (list, tuple)):
        return [Path(f) for f in target if str(f).endswith((".py", ".pyi"))], skipped
    target = Path(target)
    if target.is_file():
        return [target], skipped
    files = []
    for directory, subdirs, names in os.walk(target):
        here = Path(directory)
        keep = []
        for sub in sorted(subdirs):
            folder = here / sub
            if sub.startswith("."):
                skipped.append({"file": str(folder), "skipped": "隠しフォルダ"})
            elif sub in SKIP_DIRS:
                skipped.append({"file": str(folder), "skipped": f"{sub} は解析しない (キャッシュ・仮想環境・配布物)"})
            elif (folder / "pyvenv.cfg").exists():
                skipped.append({"file": str(folder), "skipped": "仮想環境 (pyvenv.cfg)"})
            else:
                keep.append(sub)
        subdirs[:] = keep
        files.extend(here / name for name in sorted(names) if name.endswith(".py"))
    return files, skipped


def import_root(target, root=None):
    if root is not None:
        return Path(root)
    target = Path(target).absolute()
    if target.is_file():
        target = target.parent
    if (target / "__init__.py").exists():
        # the target is a package itself: the import root is the folder above its top package
        while (target / "__init__.py").exists() and target.parent != target:
            target = target.parent
        return target
    src = target / "src"
    if src.is_dir() and any(p.is_dir() and (p / "__init__.py").exists() for p in src.iterdir()):
        return src
    return target


def module_name(path, roots):
    """(dotted name, is package) of ``path`` under the first root that contains it."""
    path = Path(path).absolute()
    for root in roots:
        try:
            rel = path.relative_to(Path(root).absolute())
        except ValueError:
            continue
        parts = list(rel.with_suffix("").parts)
        package = parts and parts[-1] == "__init__"
        if package:
            parts = parts[:-1]
        if parts and all(part.isidentifier() for part in parts):
            return ".".join(parts), package
        return None, package
    return None, False


# =============================================================================================
# building
# =============================================================================================
def _build_one(job):
    path, root, module, cache_dir, use_cache = job
    from .py_cache import load_or_build
    try:
        graph = load_or_build(path, root=root, module=module, cache_dir=cache_dir, use_cache=use_cache)
        return path, graph, None
    except Exception as error:  # noqa: BLE001 - the unit is reported with its error
        return path, None, f"{type(error).__name__}: {error}"[:300]


def build_py_project(target, root=None, jobs=1, use_cache=True, cache_dir=None):
    """The merged graph of every module of ``target`` (folder or list of files), imports resolved."""
    from .py_cache import load_project, project_key, store_project

    started = time.perf_counter()
    files, skipped = collect_files(target)
    if not files:
        raise PyProjectError(f"{target} に Python ファイル (.py) が無い")
    base = Path(target) if not isinstance(target, (list, tuple)) else Path(os.path.commonpath(
        [str(Path(f).absolute().parent) for f in files]))
    if base.is_file():
        base = base.parent
    sys_root = import_root(base, root)
    roots = [sys_root] + ([base] if Path(base).absolute() != Path(sys_root).absolute() else [])
    named = []
    for path in files:
        name, package = module_name(path, roots)
        named.append((path, name, package))
    key = material = None
    if use_cache:
        key, material = project_key([(p, n) for p, n, _ in named], roots, {"resolver": PY_PROJECT_VERSION})
        cached = load_project(key, cache_dir)
        if cached is not None:
            cached.graph["cache"] = {"hit": True, "key": key, "seconds": round(time.perf_counter() - started, 3)}
            return cached
    jobs_list = [(str(p), str(base), n, cache_dir, use_cache) for p, n, _ in named]
    results = []
    if jobs > 1 and len(jobs_list) > 1:
        import multiprocessing
        with multiprocessing.Pool(jobs) as pool:
            results = pool.map(_build_one, jobs_list, chunksize=1)
    else:
        results = [_build_one(job) for job in jobs_list]
    units = list(skipped)
    graphs = []
    package_of = {n: pkg for _, n, pkg in named}
    for (path, graph, error), (_, name, package) in zip(results, named):
        unit = {"file": str(path), "module": name, "package": package}
        if error:
            unit["error"] = error
        elif graph.graph.get("parse_errors"):
            unit["error"] = "構文エラー: " + "; ".join(str(e) for e in graph.graph["parse_errors"][:3])
        units.append(unit)
        if graph is not None:
            graphs.append((name, package, graph))
    merged = merge_py_graphs(graphs, package_of)
    merged.graph["units"] = units
    merged.graph["root"] = str(base)
    merged.graph["import_roots"] = [str(r) for r in roots]
    merged.graph["seconds"] = round(time.perf_counter() - started, 3)
    if use_cache:
        error = store_project(key, merged, material, cache_dir)
        merged.graph["cache"] = {"hit": False, "key": key, **({"write_error": error} if error else {})}
    return merged


def merge_py_graphs(graphs, package_of=None):
    """[(module name, is package, graph)] → one graph with the imports resolved."""
    merged = nx.MultiDiGraph()
    merged.graph.update({"language": "python", "schema": P.PY_GRAPH_SCHEMA_VERSION, "warnings": []})
    modules = {}
    for name, package, graph in graphs:
        for node, data in graph.nodes(data=True):
            merged.add_node(node, **data)
        for u, v, data in graph.edges(data=True):
            merged.add_edge(u, v, **data)
        file_node = next(n for n, d in graph.nodes(data=True) if d["kind"] == M.FILE)
        if name:
            merged.nodes[file_node]["module"] = name
            merged.nodes[file_node]["is_package"] = package
            modules[name] = file_node
    merged.graph["modules"] = {name: merged.nodes[f]["file"] for name, f in modules.items()}
    Resolver(merged, modules).run()
    return merged


# =============================================================================================
# resolution
# =============================================================================================
class Resolver:
    def __init__(self, g, modules):
        self.g = g
        self.modules = modules                       # name -> File node
        self.module_of_file = {g.nodes[f]["file"]: name for name, f in modules.items()}
        self.names = defaultdict(dict)               # module -> {name: [binding]}
        self.stars = defaultdict(list)               # module -> [(raw module, line)]
        self.members = defaultdict(dict)             # Type -> {name: [binding]}
        self.types_by_key = {}
        self.calls = []
        self.subclasses = defaultdict(set)
        self.bases = {}
        self.mro_cache = {}
        self.stats = defaultdict(int)
        self.file_dynamic = {}                       # file -> ({names or "*"}, [reasons])  (py_dynamic)
        self.external_stores = {}                    # (module, name) -> reason: `import m; m.f = g` elsewhere
        self._scan()
        self._scan_stores()

    # -- indexes -----------------------------------------------------------------------------
    def _scan(self):
        g = self.g
        scope_owner = {}
        for node, data in g.nodes(data=True):
            kind = data["kind"]
            if kind == M.TYPE and data.get("category") == "class":
                scope_owner[(data["file"], data["scope_key"])] = node
                self.types_by_key[(data["file"], data["scope_key"])] = node
            elif kind == M.CALL:
                if data.get("origin") or data.get("receiver_origin") or data.get("receiver") or \
                        data.get("callee_name") in ("importlib.import_module", "__import__", "import_module"):
                    self.calls.append(node)
                elif data.get("resolved") == P.R_IMPORTED and data.get("callee") and "." not in data["callee"]:
                    self.calls.append(node)   # a name from a star import
            elif kind == P.IMPORT:
                module = self.module_of_file.get(data["file"])
                if module and data.get("module") is not None and any(n == "*" for n, _ in data["names"]):
                    self.stars[module].append(("." * data.get("level", 0) + data["module"], data["line"]))
        for node, data in g.nodes(data=True):
            if data["kind"] != M.VAR or data.get("bindings") is None:
                continue
            module = self.module_of_file.get(data["file"])
            if data.get("scope") == "<module>#1" and module:
                self.names[module][data["name"]] = data["bindings"]
            owner = scope_owner.get((data["file"], data.get("scope")))
            if owner is not None:
                self.members[owner][data["name"]] = data["bindings"]

    def _scan_stores(self):
        """python-property-graph-spec §14.7 (d): ``m.f = g`` / ``del m.f`` / ``setattr(m, "f", g)`` in any
        module, ``m`` bound to a project module by an import."""
        g = self.g
        for node, data in g.nodes(data=True):
            if data["kind"] == M.FILE and data.get("dynamic_names"):
                self.file_dynamic[data["file"]] = (set(data["dynamic_names"]), list(data.get("dynamic_namespace") or ()))
        for node, data in g.nodes(data=True):
            if data["kind"] != M.OPE or data.get("type") != "Attribute" or data.get("access") not in ("write", "del"):
                continue
            base = next((v for _, v, e in g.out_edges(node, data=True)
                         if e["layer"] == M.AST and e.get("role") == "base"), None)
            if base is None:
                continue
            for module in self.modules_of_expr(base):
                where = f"{data['file']}:{data['line']}"
                self.external_stores.setdefault((module, data["name"]), f"モジュールの外からの属性の書き換え ({where})")
                self.stats["module attributes rebound from outside"] += 1

    def modules_of_expr(self, expr):
        """Project modules an expression (``m`` / ``pkg.m``) may be, through the imports of its module."""
        g = self.g
        attrs = []
        node = expr
        while g.nodes[node]["kind"] == M.OPE and g.nodes[node].get("type") == "Attribute":
            attrs.insert(0, g.nodes[node]["name"])
            node = next((v for _, v, e in g.out_edges(node, data=True)
                         if e["layer"] == M.AST and e.get("role") == "base"), None)
            if node is None:
                return []
        if g.nodes[node]["kind"] != M.USE:
            return []
        var = next((v for _, v, e in g.out_edges(node, data=True) if e["layer"] == M.REF), None)
        if var is None:
            return []
        module = self.module_of_file.get(g.nodes[var]["file"])
        bindings = g.nodes[var].get("bindings") or ()
        if module is None or not bindings or any(b["kind"] != "import" for b in bindings):
            return []
        targets = []
        for b in bindings:
            if b.get("import"):
                targets.extend(self.resolve_import(module, b["import"]))
        return [t[1] for t in self.follow(_dedup(targets), attrs) if t[0] == "module"]

    def module_node(self, name):
        return self.modules.get(name)

    def is_namespace(self, name):
        """A folder of the project without ``__init__.py`` that holds modules (PEP 420)."""
        if not name:
            return False
        prefix = name + "."
        return name not in self.modules and any(m.startswith(prefix) for m in self.modules)

    def is_package(self, module):
        node = self.modules.get(module)
        return bool(node is not None and self.g.nodes[node].get("is_package"))

    def absolute(self, module, raw):
        level = len(raw) - len(raw.lstrip("."))
        rest = raw[level:]
        if level == 0:
            return rest
        package = module if self.is_package(module) else module.rpartition(".")[0]
        parts = package.split(".") if package else []
        if level - 1 > len(parts):
            return None
        parts = parts[:len(parts) - (level - 1)] if level > 1 else parts
        return ".".join(parts + ([rest] if rest else []))

    # -- names ---------------------------------------------------------------------------------
    def public_names(self, module, seen=None):
        seen = seen if seen is not None else set()
        if module in seen or module not in self.modules:
            return set()
        seen.add(module)
        declared = self.g.nodes[self.modules[module]].get("all_names")
        if declared is not None:
            return set(declared)
        names = {n for n in self.names.get(module, {}) if not n.startswith("_")}
        for raw, _ in self.stars.get(module, ()):
            full = self.absolute(module, raw)
            if full:
                names |= {n for n in self.public_names(full, seen) if not n.startswith("_")}
        return names

    def resolve_name(self, module, name, seen=None):
        """What ``module.name`` is: [("module", m) / ("func", id, decorated) / ("class", id, decorated) /
        ("value", module, name) / ("external", dotted) / ("unresolved", reason)]."""
        seen = seen if seen is not None else set()
        key = (module, name)
        if key in seen:
            return [("unresolved", f"import の循環 ({module}.{name})")]
        seen = seen | {key}
        if module not in self.modules:
            if self.is_namespace(module):
                if f"{module}.{name}" in self.modules or self.is_namespace(f"{module}.{name}"):
                    return [("module", f"{module}.{name}")]
                return [("unresolved", f"名前空間パッケージ {module} に {name} が無い")]
            return [("external", f"{module}.{name}")]
        out = []
        for binding in self.names.get(module, {}).get(name, ()):
            kind = binding["kind"]
            if kind == "def":
                out.append(("func", binding["target"], binding.get("decorated", False)))
            elif kind == "class":
                out.append(("class", binding["target"], binding.get("decorated", False)))
            elif kind == "import" and binding.get("import"):
                out.extend(self.resolve_import(module, binding["import"], seen))
            else:
                out.append(("value", module, name))
        if not out and f"{module}.{name}" in self.modules:
            out.append(("module", f"{module}.{name}"))
        if not out:
            for raw, _ in self.stars.get(module, ()):
                full = self.absolute(module, raw)
                if full is None:
                    continue
                if full not in self.modules:
                    out.append(("external", f"{full}.{name}"))
                elif name in self.public_names(full):
                    out.extend(self.resolve_name(full, name, seen))
        if not out:
            out.append(("unresolved", f"{module} に {name} が無い"))
        return _dedup(out)

    def resolve_import(self, module, info, seen=None):
        """The object an import binding binds: info = ("import", dotted, alias) / ("from", raw, name)."""
        seen = seen if seen is not None else set()
        if info[0] == "import":
            dotted, alias = info[1], info[2]
            target = dotted if alias else dotted.split(".")[0]
            if target in self.modules or self.is_namespace(target):
                return [("module", target)]
            return [("external", target)]
        raw, name = info[1], info[2]
        full = self.absolute(module, raw)
        if full is None:
            return [("unresolved", f"相対 import {raw} がパッケージの外に出る")]
        if full not in self.modules:
            if f"{full}.{name}" in self.modules:
                return [("module", f"{full}.{name}")]
            if any(m.startswith(full + ".") for m in self.modules) or not full:
                # a namespace package of the project
                return [("unresolved", f"{full}.{name} がプロジェクトに無い")] if full else \
                    [("unresolved", f"{name} がプロジェクトに無い")]
            return [("external", f"{full}.{name}")]
        if name in self.names.get(full, {}):
            return self.resolve_name(full, name, seen)
        if f"{full}.{name}" in self.modules:
            return [("module", f"{full}.{name}")]
        return self.resolve_name(full, name, seen)

    def follow(self, targets, attrs):
        for attr in attrs:
            nxt = []
            for target in targets:
                kind = target[0]
                if kind == "module":
                    nxt.extend(self.resolve_name(target[1], attr))
                elif kind == "class":
                    nxt.extend(self.class_attr(target[1], attr))
                elif kind == "external":
                    nxt.append(("external", f"{target[1]}.{attr}"))
                elif kind == "unresolved":
                    nxt.append(target)
                else:
                    nxt.append(("unresolved", f"{attr} の持ち主を辿れない"))
            targets = _dedup(nxt)
        return targets

    # -- classes ----------------------------------------------------------------------------------
    def base_targets(self, type_node):
        """Resolved bases of a class: [Type node or None (outside / unknown)]."""
        if type_node in self.bases:
            return self.bases[type_node]
        g = self.g
        data = g.nodes[type_node]
        module = self.module_of_file.get(data["file"])
        local = {}
        for _, v, e in g.out_edges(type_node, data=True):
            if e["layer"] == M.TYPE_LAYER and e.get("relation") == P.INHERITS:
                local[e.get("index", 0)] = v
        out = []
        self.bases[type_node] = out      # cycle guard
        for index, text in enumerate(data.get("bases") or ()):
            target = local.get(index)
            if target is not None and g.nodes[target]["kind"] == M.TYPE:
                out.append(target)
                continue
            dotted = text.split("[", 1)[0].strip()
            parts = dotted.split(".")
            if not all(p.isidentifier() for p in parts) or module is None:
                out.append(None)
                continue
            if parts[0] == "object" and len(parts) == 1:
                continue
            found = [t for t in self.follow(self.resolve_name(module, parts[0]), parts[1:]) if t[0] == "class"]
            out.append(found[0][1] if len(found) == 1 else None)
        return out

    def mro(self, type_node):
        """(C3 linearization over the classes of the project, complete?)."""
        if type_node in self.mro_cache:
            return self.mro_cache[type_node]
        self.mro_cache[type_node] = ([type_node], False)      # cycle guard
        bases = self.base_targets(type_node)
        complete = all(b is not None for b in bases)
        sequences = []
        for base in bases:
            if base is None:
                continue
            seq, sub_complete = self.mro(base)
            complete = complete and sub_complete
            sequences.append(list(seq))
        sequences.append([b for b in bases if b is not None])
        result = [type_node]
        while True:
            sequences = [s for s in sequences if s]
            if not sequences:
                break
            for seq in sequences:
                head = seq[0]
                if not any(head in s[1:] for s in sequences):
                    break
            else:                       # inconsistent hierarchy: CPython raises; keep depth-first order
                complete = False
                for seq in sequences:
                    result.extend(x for x in seq if x not in result)
                break
            result.append(head)
            for s in sequences:
                if s and s[0] == head:
                    del s[0]
        self.mro_cache[type_node] = (result, complete)
        return result, complete

    def class_attr(self, type_node, name):
        seq, complete = self.mro(type_node)
        for cls in seq:
            bindings = self.members.get(cls, {}).get(name)
            if bindings:
                out = []
                for b in bindings:
                    if b["kind"] == "def":
                        out.append(("func", b["target"], b.get("decorated", False)))
                    elif b["kind"] == "class":
                        out.append(("class", b["target"], b.get("decorated", False)))
                    else:
                        out.append(("value", self.g.nodes[cls]["qualname"], name))
                return out
        if not complete:
            return [("unresolved", f"{name} は基底クラス (プロジェクト外を含む) にあるかもしれない")]
        return [("unresolved", f"{self.g.nodes[type_node]['qualname']} に {name} が無い")]

    def overrides(self, type_node, name):
        out = []
        for sub in sorted(self.subclasses.get(type_node, ())):
            for b in self.members.get(sub, {}).get(name, ()):
                if b["kind"] == "def":
                    out.append(b["target"])
            out.extend(self.overrides(sub, name))
        return out

    # -- the run ------------------------------------------------------------------------------------
    def run(self):
        g = self.g
        types = [n for n, d in g.nodes(data=True) if d["kind"] == M.TYPE and d.get("category") == "class"]
        for t in types:
            for base in self.base_targets(t):
                if base is not None:
                    self.subclasses[base].add(t)
        self.link_bases(types)
        self.link_decorators()
        for call in self.calls:
            self.resolve_call(call)
        self.resolve_supers()
        self.link_imports()
        self.mark_external()
        g.graph["resolution"] = dict(self.stats)

    def resolve_supers(self):
        """``super().m()`` across modules (M9 with the project): for the class and every subclass of it in
        the project, the first class after it in that subclass's C3 MRO that has ``m``; candidate edges
        (``via="super"``) to those defs, added to the module's own."""
        g = self.g
        for call, data in list(g.nodes(data=True)):
            info = data.get("super_of") if data["kind"] == M.CALL else None
            if not info or info["class"] not in g:
                continue
            cls, method = info["class"], info["method"]
            family, stack = [cls], [cls]
            while stack:
                for sub in self.subclasses.get(stack.pop(), ()):
                    if sub not in family:
                        family.append(sub)
                        stack.append(sub)
            targets, complete = [], True
            for member in family:
                seq, ok = self.mro(member)
                complete = complete and ok
                if cls not in seq:
                    continue
                for after in seq[seq.index(cls) + 1:]:
                    found = [t for t in self.class_attr(after, method) if t[0] == "func"]
                    if found:
                        targets.extend(t[1] for t in found)
                        break
            existing = {v for _, v, e in g.out_edges(call, data=True) if e["layer"] == M.CALL_LAYER}
            new = [t for t in dict.fromkeys(targets) if t not in existing]
            if not new:
                continue
            self.drop_unresolved(call)
            for target in new:
                g.add_edge(call, target, layer=M.CALL_LAYER, certainty=M.CANDIDATE, via="super")
            data["resolved"] = P.R_METHOD
            data["reason"] = P.REASON_SUPER_MRO if complete else f"{P.REASON_SUPER_MRO}; {P.REASON_BASE_UNKNOWN}"
            self.stats["super() calls widened across modules"] += 1

    def link_bases(self, types):
        g = self.g
        for t in types:
            resolved = self.base_targets(t)
            for u, v, key, e in list(g.out_edges(t, keys=True, data=True)):
                if e["layer"] != M.TYPE_LAYER or e.get("relation") != P.INHERITS:
                    continue
                index = e.get("index", 0)
                if g.nodes[v]["kind"] == M.UNRESOLVED and index < len(resolved) and resolved[index] is not None:
                    g.remove_edge(u, v, key)
                    g.add_edge(t, resolved[index], layer=M.TYPE_LAYER, relation=P.INHERITS, index=index)
                    self.stats["bases resolved"] += 1

    def link_decorators(self):
        """decorated-by edges to decorators defined in another module (``@logged`` with ``from deco import
        logged``)."""
        g = self.g
        for node, data in list(g.nodes(data=True)):
            if data["kind"] not in (M.FUNC, M.TYPE) or not data.get("decorators"):
                continue
            known = {v for _, v, e in g.out_edges(node, data=True)
                     if e["layer"] == M.TYPE_LAYER and e.get("relation") == P.DECORATED_BY}
            for _, child, e in list(g.out_edges(node, data=True)):
                if e["layer"] != M.AST or e.get("role") != "decorator":
                    continue
                target = self.decorator_of(child)
                if target is not None and target not in known:
                    g.add_edge(node, target, layer=M.TYPE_LAYER, relation=P.DECORATED_BY, index=e.get("index", 0))
                    self.stats["decorators resolved across modules"] += 1

    def decorator_of(self, expr):
        """The project def / class a decorator expression names (``name`` or ``mod.name``), or None."""
        g = self.g
        attrs = []
        node = expr
        while g.nodes[node]["kind"] == M.OPE and g.nodes[node].get("type") == "Attribute":
            attrs.insert(0, g.nodes[node]["name"])
            node = next((v for _, v, e in g.out_edges(node, data=True)
                         if e["layer"] == M.AST and e.get("role") == "base"), None)
            if node is None:
                return None
        if g.nodes[node]["kind"] != M.USE:
            return None
        var = next((v for _, v, e in g.out_edges(node, data=True) if e["layer"] == M.REF), None)
        if var is None:
            return None
        vdata = g.nodes[var]
        for _, outer, e in g.out_edges(var, data=True):      # a global seen from a function: the module's Var
            if e["layer"] == M.REF and e.get("access") == "global":
                var, vdata = outer, g.nodes[outer]
        module = self.module_of_file.get(vdata["file"])
        if module is None or vdata.get("scope") != "<module>#1":
            return None
        found = [t for t in self.follow(self.resolve_name(module, vdata["name"]), attrs) if t[0] in ("func", "class")]
        return found[0][1] if len(found) == 1 else None

    def wrappers(self, func):
        """Defs the decorators of ``func`` return in its place (``return wrapper``)."""
        g = self.g
        out = []
        for _, deco, e in g.out_edges(func, data=True):
            if e["layer"] == M.TYPE_LAYER and e.get("relation") == P.DECORATED_BY and g.nodes[deco]["kind"] == M.FUNC:
                out.extend(r for r in g.nodes[deco].get("returned_defs") or () if r in g)
        return out

    def call_targets(self, call):
        data = self.g.nodes[call]
        module = self.module_of_file.get(data["file"])
        if module is None:
            return None
        origin = data.get("origin")
        if origin:
            targets = []
            for info in origin["imports"]:
                targets.extend(self.resolve_import(module, info))
            return self.follow(_dedup(targets), origin.get("attrs") or ())
        if data.get("resolved") == P.R_IMPORTED and data.get("callee") and "." not in data["callee"]:
            return self.resolve_name(module, data["callee"])
        return None

    def resolve_call(self, call):
        g = self.g
        data = g.nodes[call]
        callee = data.get("callee_name")
        if callee in ("importlib.import_module", "__import__", "import_module"):
            self.dynamic_import(call)
        if data.get("receiver_origin") or data.get("receiver"):
            self.resolve_receiver(call)
            return
        targets = self.call_targets(call)
        if targets is None:
            return
        funcs = [t for t in targets if t[0] == "func"]
        classes = [t for t in targets if t[0] == "class"]
        externals = [t for t in targets if t[0] == "external"]
        others = [t for t in targets if t[0] not in ("func", "class", "external")]
        if not funcs and not classes:
            if externals:
                self.mark_call_external(call, externals)
            else:
                data["reason"] = "; ".join(t[1] if t[0] == "unresolved" else str(t) for t in others)[:200] or \
                    data.get("reason", "")
                self.stats["calls left unresolved"] += 1
            return
        self.drop_unresolved(call)
        single = len(targets) == 1
        dynamic = self.dynamic_reason(funcs[0][1] if funcs else classes[0][1]) if single else None
        if dynamic:
            target = (funcs or classes)[0]
            g.add_edge(call, target[1], layer=M.CALL_LAYER, certainty=M.CANDIDATE, via="import")
            if target[0] == "class":
                self.constructor_edges(call, target[1])
            data["resolved"], data["reason"] = P.R_CANDIDATE, f"{P.REASON_DYNAMIC_NAMESPACE}: {dynamic}"
            self.stats["imported calls: candidate (dynamic namespace)"] += 1
            return
        if funcs and single and not funcs[0][2]:
            g.add_edge(call, funcs[0][1], layer=M.CALL_LAYER, certainty=M.CERTAIN, via="import")
            data["resolved"], data["reason"] = P.R_IMPORTED, ""
            self.stats["imported calls: direct"] += 1
            return
        if classes and single and not classes[0][2] and not self.class_doubt(classes[0][1]):
            g.add_edge(call, classes[0][1], layer=M.CALL_LAYER, certainty=M.CERTAIN, via="import")
            self.constructor_edges(call, classes[0][1])
            data["resolved"], data["reason"] = P.R_CLASS, ""
            self.stats["imported calls: class"] += 1
            return
        for t in funcs + classes:
            g.add_edge(call, t[1], layer=M.CALL_LAYER, certainty=M.CANDIDATE, via="import")
            if t[0] == "class":
                self.constructor_edges(call, t[1])
            elif t[2]:
                for wrapper in self.wrappers(t[1]):
                    g.add_edge(call, wrapper, layer=M.CALL_LAYER, certainty=M.CANDIDATE, via="decorator")
        data["resolved"] = P.R_CANDIDATE
        reasons = []
        if len(funcs) + len(classes) > 1:
            reasons.append(P.REASON_REBOUND)
        if any(t[2] for t in funcs + classes):
            reasons.append(P.REASON_DECORATED)
        if externals or others:
            reasons.append("プロジェクト外・未解決の束縛もありうる (" + ", ".join(
                t[1] if t[0] in ("external", "unresolved") else t[0] for t in externals + others)[:120] + ")")
        data["reason"] = "; ".join(reasons)
        self.stats["imported calls: candidate"] += 1

    def class_doubt(self, type_node):
        """Why ``C(...)`` may not simply construct a C (python-property-graph-spec §14.2): a metaclass in
        the project MRO, or a base outside the project whose metaclass is unknown."""
        from .py_builder import _builtin_type
        seq, _ = self.mro(type_node)
        g = self.g
        for cls in seq:
            data = g.nodes[cls]
            if any(str(k).startswith("metaclass") for k in data.get("keywords") or ()):
                return f"メタクラスの __call__ がありうる ({data['qualname']})"
            for index, base in enumerate(self.base_targets(cls)):
                texts = data.get("bases") or []
                if base is None:
                    text = texts[index] if index < len(texts) else "?"
                    if not _builtin_type(text.split("[", 1)[0].strip()):
                        return f"基底クラス {text} がプロジェクト外 (メタクラスの __call__ がありうる)"
        return None

    def dynamic_reason(self, node):
        """Why the module-level name of a def / class may be rebound at run time (its module's
        ``dynamic_names``, or an attribute store ``m.f = g`` elsewhere in the project), or None."""
        data = self.g.nodes[node]
        if data.get("scope") not in (None, "<module>#1") and "." in (data.get("qualname") or ""):
            return None
        if "." in (data.get("qualname") or "") or "<" in (data.get("qualname") or ""):
            return None
        info = self.file_dynamic.get(data["file"])
        name = data.get("name")
        if info:
            names, reasons = info
            if name in names or "*" in names:
                return "; ".join(reasons)[:200]
        external = self.external_stores.get((self.module_of_file.get(data["file"]), name))
        return external

    def constructor_edges(self, call, type_node):
        for special in ("__init__", "__new__"):
            for t in self.class_attr(type_node, special):
                if t[0] == "func":
                    self.g.add_edge(call, t[1], layer=M.CALL_LAYER, certainty=M.CANDIDATE, via=special)

    def resolve_receiver(self, call):
        g = self.g
        data = g.nodes[call]
        if data.get("receiver"):
            info = data["receiver"]
            classes = [("class", info["class"], False)]
            method, how = info["method"], info["how"]
        else:
            info = data["receiver_origin"]
            module = self.module_of_file.get(data["file"])
            if module is None:
                return
            targets = []
            for imp in info["imports"]:
                targets.extend(self.resolve_import(module, imp))
            classes = [t for t in self.follow(_dedup(targets), info.get("attrs") or ()) if t[0] == "class"]
            method, how = info["method"], info["how"]
            if not classes:
                return
        funcs, complete, overridden = [], True, []
        for cls in classes:
            seq, ok = self.mro(cls[1])
            complete = complete and ok
            found = [t for t in self.class_attr(cls[1], method) if t[0] == "func"]
            funcs.extend(t[1] for t in found)
            overridden.extend(self.overrides(cls[1], method))
        funcs = list(dict.fromkeys(funcs))
        if not funcs:
            return
        existing = {v: e.get("certainty") for _, v, e in g.out_edges(call, data=True) if e["layer"] == M.CALL_LAYER}
        wanted = list(dict.fromkeys(funcs + overridden))
        if set(wanted) <= {v for v, c in existing.items() if g.nodes[v]["kind"] == M.FUNC} and not \
                any(g.nodes[v]["kind"] == M.UNRESOLVED for v in existing):
            return              # the module's own resolution already says it
        self.drop_unresolved(call)
        for _, v, key, e in list(g.out_edges(call, keys=True, data=True)):
            if e["layer"] == M.CALL_LAYER and g.nodes[v]["kind"] == M.FUNC:
                g.remove_edge(call, v, key)
        direct = how == "new" and complete and not overridden and len(funcs) == 1 and len(classes) == 1 and \
            not self.class_doubt(classes[0][1]) and not [t for t in self.class_attr(classes[0][1], "__new__")
                                                         if t[0] == "func"]
        for target in wanted:
            g.add_edge(call, target, layer=M.CALL_LAYER, certainty=M.CERTAIN if direct else M.CANDIDATE,
                       via="receiver")
        data["resolved"] = P.R_METHOD
        data["reason"] = "" if complete else P.REASON_BASE_UNKNOWN
        self.stats["method calls: " + ("direct" if direct else "candidate")] += 1

    def drop_unresolved(self, call):
        g = self.g
        for _, v, key, e in list(g.out_edges(call, keys=True, data=True)):
            if e["layer"] == M.CALL_LAYER and g.nodes[v]["kind"] == M.UNRESOLVED:
                g.remove_edge(call, v, key)
                if g.in_degree(v) == 0:
                    g.remove_node(v)

    def mark_call_external(self, call, externals):
        g = self.g
        dotted = externals[0][1]
        top = dotted.split(".")[0]
        for _, v, e in g.out_edges(call, data=True):
            if e["layer"] == M.CALL_LAYER and g.nodes[v]["kind"] == M.UNRESOLVED:
                g.nodes[v]["external_module"] = top
                g.nodes[v]["stdlib"] = top in STDLIB
                g.nodes[v]["reason"] = f"{P.REASON_EXTERNAL_MODULE} ({top}{'、標準ライブラリ' if top in STDLIB else ''})"
        g.nodes[call]["reason"] = f"{P.REASON_EXTERNAL_MODULE} ({top})"
        self.stats["calls to outside modules"] += 1

    def dynamic_import(self, call):
        """``importlib.import_module("x")`` / ``__import__("x")``: an include edge to x, as a candidate."""
        g = self.g
        data = g.nodes[call]
        args = [v for _, v, e in g.out_edges(call, data=True) if e["layer"] == M.AST and e.get("role") == "arg"]
        literal = next((g.nodes[a].get("value") for a in args if g.nodes[a]["kind"] == M.STR), None)
        if not isinstance(literal, str):
            return
        module = self.module_of_file.get(data["file"])
        target = literal
        if literal.startswith(".") and module:
            target = self.absolute(module, literal) or literal
        file_node = self.modules.get(module) if module else None
        if file_node is None:
            return
        if target in self.modules:
            g.add_edge(file_node, self.modules[target], layer=M.INCLUDE, line=data["line"], names=[],
                       candidate=True, via=data.get("callee_name"))
            self.stats["dynamic imports resolved"] += 1

    def link_imports(self):
        """include edges: File -> File for the imports resolved in the project."""
        g = self.g
        for u, v, key, e in list(g.edges(keys=True, data=True)):
            if e["layer"] != M.INCLUDE or g.nodes[v]["kind"] != M.UNRESOLVED:
                continue
            module = self.module_of_file.get(g.nodes[u]["file"])
            spelled = g.nodes[v]["name"]
            full = self.absolute(module, spelled) if module else spelled
            names = e.get("names") or []
            target = None
            if full in self.modules:
                target = self.modules[full]
            if target is not None:
                g.add_edge(u, target, **{k: val for k, val in e.items()})
                g.remove_edge(u, v, key)
                if g.in_degree(v) == 0:
                    g.remove_node(v)
                self.stats["imports resolved to project modules"] += 1
            else:
                top = (full or spelled).lstrip(".").split(".")[0]
                g.nodes[v]["external_module"] = top
                g.nodes[v]["stdlib"] = top in STDLIB
                for name, _ in names:
                    if full and f"{full}.{name}" in self.modules:
                        g.add_edge(u, self.modules[f"{full}.{name}"], layer=M.INCLUDE, line=e["line"],
                                   names=[[name, None]])

    def mark_external(self):
        for node, data in self.g.nodes(data=True):
            if data["kind"] == M.UNRESOLVED and data.get("what") == P.WHAT_MODULE and "stdlib" not in data:
                top = data["name"].lstrip(".").split(".")[0]
                data["external_module"] = top
                data["stdlib"] = top in STDLIB


def _dedup(items):
    out = []
    seen = set()
    for item in items:
        key = tuple(item)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def resolver_of(graph):
    """A resolver over a merged project graph (for tools: ``resolve_name(module, name)``)."""
    modules = {}
    for node, data in graph.nodes(data=True):
        if data["kind"] == M.FILE and data.get("module"):
            modules[data["module"]] = node
    resolver = Resolver.__new__(Resolver)
    Resolver.__init__(resolver, graph, modules)
    return resolver


def failed_units(graph):
    return [u for u in graph.graph.get("units", ()) if u.get("error")]
