"""On-disk cache of Python property graphs (python-property-graph-spec.md §14.4).

    g = load_or_build("pkg/mod.py", root="pkg/..", module="pkg.mod")
    g.graph["cache"]   # {"hit": bool, "key": str, "path": str, "seconds": float[, "write_error": str]}

Same design as the C cache (``cache.py``, whose helpers are reused: the restricted unpickler, the atomic
write with retries, the cache folder): the key is the SHA-256 of the file's absolute path, its content
hash, ``root``, ``module`` and ``py_model.PY_GRAPH_SCHEMA_VERSION``.  A Python module depends on its own
text only (imports are resolved by the project, not baked into the module's graph), so the content hash
in the key is the whole validity check.  Entries live in ``<cache dir>/python/``.

A project (``py_project.build_py_project``) is cached as a whole too: its key covers the set of module
files with each file's hash, the roots and the schema version, so adding, removing or changing any file
rebuilds the merge (the unchanged modules still come from their own entries).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time

from .cache import _atomic_write, _dump_graph, _load_graph, _remove, _sha256, default_cache_dir
from . import py_model as P

SUBDIR = "python"


def cache_dir_of(cache_dir=None):
    return (Path(cache_dir) if cache_dir is not None else default_cache_dir()) / SUBDIR


def module_key(path, root=None, module=None):
    path = Path(path).absolute()
    material = {"path": os.path.normcase(str(path)), "sha256": _sha256(path),
                "root": os.path.normcase(str(Path(root).absolute())) if root is not None else None,
                "module": module, "schema": P.PY_GRAPH_SCHEMA_VERSION, "kind": "python-module"}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(), material


def project_key(files, roots, options=None):
    """``files``: [(path, module)]; any change of the set, of a file or of the roots changes the key."""
    material = {"files": sorted((os.path.normcase(str(Path(f).absolute())), m, _sha256(f)) for f, m in files),
                "roots": [os.path.normcase(str(Path(r).absolute())) for r in roots],
                "options": options or {}, "schema": P.PY_GRAPH_SCHEMA_VERSION, "kind": "python-project"}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(), material


def _read(cache_dir, key):
    graph_file = cache_dir / f"{key}.pickle"
    meta_file = cache_dir / f"{key}.json"
    if not (graph_file.exists() and meta_file.exists()):
        return None
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if meta.get("schema") != P.PY_GRAPH_SCHEMA_VERSION:
            raise ValueError("schema version")
        graph = _load_graph(graph_file)
        if graph.graph.get("schema") != P.PY_GRAPH_SCHEMA_VERSION:
            raise ValueError("schema version")
        return graph
    except Exception:          # unreadable / foreign / broken / refused: rebuilt and replaced
        _remove(graph_file, meta_file)
        return None


def _write(cache_dir, key, graph, material):
    """Store an entry; returns an error text when another process held it (the graph is still used)."""
    try:
        _atomic_write(cache_dir / f"{key}.pickle", _dump_graph(graph))
        _atomic_write(cache_dir / f"{key}.json", json.dumps({"schema": P.PY_GRAPH_SCHEMA_VERSION,
                                                              "material": material}).encode())
        return None
    except OSError as error:
        _remove(cache_dir / f"{key}.json")
        return f"{type(error).__name__}: {error}"[:300]


def load_or_build(path, root=None, module=None, cache_dir=None, use_cache=True):
    """The graph of one Python module, from the cache when its text is unchanged."""
    from .py_builder import build_py_graph

    started = time.perf_counter()
    folder = cache_dir_of(cache_dir)
    key, material = module_key(path, root, module)
    if use_cache:
        graph = _read(folder, key)
        if graph is not None:
            graph.graph["cache"] = {"hit": True, "key": key, "path": str(folder / f"{key}.pickle"),
                                    "seconds": round(time.perf_counter() - started, 3)}
            return graph
    graph = build_py_graph(Path(path), root=root, module=module)
    graph.graph["schema"] = P.PY_GRAPH_SCHEMA_VERSION
    info = {"hit": False, "key": key, "path": str(folder / f"{key}.pickle") if use_cache else "", "seconds": 0.0}
    if use_cache:
        error = _write(folder, key, graph, material)
        if error:
            info["write_error"] = error
    info["seconds"] = round(time.perf_counter() - started, 3)
    graph.graph["cache"] = info
    return graph


def load_project(key, cache_dir=None):
    return _read(cache_dir_of(cache_dir), key)


def store_project(key, graph, material, cache_dir=None):
    return _write(cache_dir_of(cache_dir), key, graph, material)


def invalidate(cache_dir=None):
    """Remove every Python entry."""
    folder = cache_dir_of(cache_dir)
    removed = 0
    if folder.exists():
        for entry in list(folder.glob("*.pickle")) + list(folder.glob("*.json")) + list(folder.glob("*.tmp")):
            _remove(entry)
            removed += 1
    return removed
