"""On-disk cache of C property graphs (docs/specs/c-property-graph-spec.md §12.10).

    g = load_or_build("src/a.c", include_dirs=["inc"], defines=["DEBUG"])
    g.graph["cache"]  # {"hit": bool, "key": str, "path": str, "seconds": float}
    invalidate("src/a.c")   # or invalidate() for everything

The key is the SHA-256 of: the input's absolute path and content hash, include dirs, defines,
GNU mode, the preprocessor's name and version, the root and ``model.GRAPH_SCHEMA_VERSION``.
Each entry also lists every file the unit read that Windows can open (path, mtime, size,
SHA-256): an entry is used only if all of them are unchanged — mtime and size first, the hash
when those differ.  A header edited behind the cache's back therefore rebuilds the graph.
Unreadable, stale or foreign-version entries are rebuilt silently; broken files are removed.
Writes go to a temporary file that is renamed into place.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import pickle
import tempfile
import time

from . import model as M

GNU_MODE = True


def default_cache_dir():
    env = os.environ.get("ORION_CACHE_DIR")
    if env:
        return Path(env)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "orion-parser" / "cache"
    return Path.home() / ".cache" / "orion-parser"


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _preprocessor(path):
    """Name and version of the preprocessor ``analyze_c_unit`` would use for ``path``."""
    from orionparser.languages.c.pipeline import CPipeline
    pipeline = CPipeline()
    if not pipeline.preprocesses_path(Path(path)):
        return {"name": "none"}
    try:
        return pipeline.select_preprocessor().info()
    except ValueError as error:          # no preprocessor: the build will fail with the full message
        return {"name": "unavailable", "error": str(error)[:200]}


def cache_key(path, include_dirs=(), defines=(), root=None, **options):
    path = Path(path).absolute()
    material = {
        "options": {name: list(value) if isinstance(value, (list, tuple)) else value
                    for name, value in sorted(options.items()) if value},
        "path": os.path.normcase(str(path)),
        "sha256": _sha256(path),
        "include_dirs": [os.path.normcase(str(Path(d).absolute())) for d in include_dirs],
        "defines": list(defines),
        "root": os.path.normcase(str(Path(root).absolute())) if root is not None else None,
        "gnu": GNU_MODE,
        "preprocessor": _preprocessor(path),
        "schema": M.GRAPH_SCHEMA_VERSION,
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(), material


def _entry_paths(cache_dir, key):
    return cache_dir / f"{key}.pickle", cache_dir / f"{key}.deps.json"


def _remove(*paths):
    for path in paths:
        try:
            path.unlink()
        except OSError:
            pass


def _deps_fresh(deps):
    """True if every recorded file is unchanged (mtime/size, then content); refreshes mtimes in place."""
    changed = False
    for dep in deps:
        try:
            stat = os.stat(dep["path"])
        except OSError:
            return False, changed
        if stat.st_mtime_ns == dep["mtime_ns"] and stat.st_size == dep["size"]:
            continue
        if stat.st_size != dep["size"] or _sha256(dep["path"]) != dep["sha256"]:
            return False, changed
        dep["mtime_ns"] = stat.st_mtime_ns
        changed = True
    return True, changed


def _dependencies(path, unit):
    files = {os.path.normcase(str(Path(path).absolute())): Path(path).absolute()}
    for local in unit._local_paths.values():
        if local is not None:
            files.setdefault(os.path.normcase(str(Path(local).absolute())), Path(local).absolute())
    deps = []
    for local in files.values():
        try:
            stat = os.stat(local)
            deps.append({"path": str(local), "mtime_ns": stat.st_mtime_ns, "size": stat.st_size,
                         "sha256": _sha256(local)})
        except OSError:
            continue
    return deps


def _atomic_write(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=target.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, target)
    except BaseException:
        _remove(Path(temporary))
        raise


def load_or_build(path, include_dirs=(), defines=(), root=None, cache_dir=None, use_cache=True, **options):
    """The graph of one translation unit, from the cache when it is still valid.

    ``options`` are passed to ``analyze_c_unit`` (system_include_dirs, undefines, forced_includes,
    standard: the per-file flags of compile_commands.json) and are part of the key.
    """
    from orionparser.languages.c.source_map import analyze_c_unit
    from .c_builder import build_c_graph

    started = time.perf_counter()
    path = Path(path)
    cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    key, material = cache_key(path, include_dirs, defines, root, **options)
    graph_file, deps_file = _entry_paths(cache_dir, key)
    if use_cache and graph_file.exists() and deps_file.exists():
        try:
            meta = json.loads(deps_file.read_text(encoding="utf-8"))
            fresh, refreshed = _deps_fresh(meta["deps"])
            if fresh and meta.get("schema") == M.GRAPH_SCHEMA_VERSION:
                with open(graph_file, "rb") as stream:
                    graph = pickle.load(stream)
                if graph.graph.get("schema") != M.GRAPH_SCHEMA_VERSION:
                    raise ValueError("schema version")
                if refreshed:
                    _atomic_write(deps_file, json.dumps(meta).encode())
                graph.graph["cache"] = {"hit": True, "key": key, "path": str(graph_file),
                                        "seconds": round(time.perf_counter() - started, 3)}
                return graph
        except Exception:          # unreadable / foreign / broken: rebuild and replace it
            _remove(graph_file, deps_file)
    unit = analyze_c_unit(path, include_dirs=include_dirs, defines=defines, root=root, **options)
    graph = build_c_graph(unit, root=root)
    graph.graph["schema"] = M.GRAPH_SCHEMA_VERSION
    if use_cache:
        deps = _dependencies(path, unit)
        graph.graph["cache"] = {"hit": False, "key": key, "path": str(graph_file), "seconds": 0.0}
        _atomic_write(graph_file, pickle.dumps(graph, protocol=pickle.HIGHEST_PROTOCOL))
        _atomic_write(deps_file, json.dumps({"schema": M.GRAPH_SCHEMA_VERSION, "source": str(path.absolute()),
                                             "material": material, "deps": deps}).encode())
    graph.graph["cache"] = {"hit": False, "key": key, "path": str(graph_file) if use_cache else "",
                            "seconds": round(time.perf_counter() - started, 3)}
    return graph


def invalidate(path=None, cache_dir=None):
    """Remove the cache entries of ``path`` (every entry whose source is that file), or all of them."""
    cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    if not cache_dir.exists():
        return 0
    wanted = os.path.normcase(str(Path(path).absolute())) if path is not None else None
    removed = 0
    for deps_file in cache_dir.glob("*.deps.json"):
        key = deps_file.name[:-len(".deps.json")]
        if wanted is not None:
            try:
                source = json.loads(deps_file.read_text(encoding="utf-8")).get("source", "")
            except (OSError, ValueError):
                source = ""
            if os.path.normcase(source) != wanted:
                continue
        _remove(cache_dir / f"{key}.pickle", deps_file)
        removed += 1
    if wanted is None:
        for stray in list(cache_dir.glob("*.pickle")) + list(cache_dir.glob("*.tmp")):
            _remove(stray)
    return removed
