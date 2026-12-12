"""On-disk cache of C property graphs (docs/specs/c-property-graph-spec.md §12.10).

    g = load_or_build("src/a.c", include_dirs=["inc"], defines=["DEBUG"])
    g.graph["cache"]  # {"hit": bool, "key": str, "path": str, "seconds": float[, "write_error": str]}
    invalidate("src/a.c")   # or invalidate() for everything

The key is the SHA-256 of: the input's absolute path and content hash, include dirs, defines, every option of
``analyze_c_unit`` that differs from its default (``gnu_extensions=False``, ``lenient=True``, -isystem, -U, ...: a
false value is an option too), the preprocessor's name and version, the root and ``model.GRAPH_SCHEMA_VERSION``.

Each entry also records what the unit depended on:

* ``deps``: every file it read that Windows can open (path, mtime, size, SHA-256).  On a lookup the
  content hash of every one is compared (``ORION_CACHE_VERIFY=hash``, the default); with
  ``ORION_CACHE_VERIFY=stat`` only mtime and size are compared, and the hash only when one differs or the
  file changed within 2 seconds of the recording (racy-git rule).
* ``absent``: places where a header was looked for before the place it was found (see
  ``absent_candidates``), and with the built-in preprocessor every name it looked at and did not find (an
  ``#include`` / ``#include_next`` search, ``__has_include`` / ``__has_include_next``, ``-include``).  If one
  of them exists now, a new header would shadow the old one or a test would change: rebuilt.
* ``present``: the names the built-in preprocessor looked at and found (a ``__has_include`` that is true reads
  nothing).  If one of them is gone: rebuilt.
* ``probes``: every name the built-in preprocessor looked at, with its answer as the preprocessor gave it (in the
  sysroot the case of every component counts, ``a/../b`` needs ``a``: ``file_found``); asked again on a lookup.
* ``dirs``: every search directory given (-I, -iquote, -isystem, -idirafter) with whether the preprocessor could use
  it (a folder; ``a/../b`` only through an existing ``a``): a folder that appears or goes changes the search.
* ``stamps``: the files GNU cpp's ``#pragma once`` identity compared (size, modification time in seconds and
  content): one it skipped is not read, one it read could become a copy - a touch changes the unit (audit8 R24).
* ``clock``: ``__DATE__`` (valid while the date is the same), ``__TIME__`` (never valid again) and
  ``__TIMESTAMP__`` (the file's modification time) the text took.

The key also has the strict analysis's Clang target (``ORION_CLANG_TARGET``) and, when a path was given relative,
the current folder (a relative -include / -I / file name is found and spelled from it).

Unreadable, stale or foreign-version entries are rebuilt silently; broken files are removed.  The graph is
read with a restricted unpickler (only networkx's MultiDiGraph besides plain data), so a planted pickle
cannot run code.  Writes go to a temporary file renamed into place, retried while another process holds
the target; if that keeps failing the graph is still returned, with ``write_error``.  Do not point the
cache folder at a place others can write to.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import pickle
import tempfile
import time

from . import model as M

GNU_MODE = True         # the default of analyze_c_unit's gnu_extensions
RACY_SECONDS = 2.0
CACHE_FORMAT = 2        # what an entry records (2: ``..`` kept in probes, ``dirs``; audit9 D12) - part of the key


def default_cache_dir():
    env = os.environ.get("ORION_CACHE_DIR")
    if env:
        return Path(env)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "orion-parser" / "cache"
    return Path.home() / ".cache" / "orion-parser"


def verify_mode():
    mode = os.environ.get("ORION_CACHE_VERIFY", "hash").strip().lower()
    return mode if mode in ("hash", "stat") else "hash"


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
        tool = pipeline.select_preprocessor()
        info = dict(tool.info())
        folder = getattr(tool, "folder", None)
        if folder is not None and (folder / "profile.json").is_file():
            info["profile_sha256"] = _sha256(folder / "profile.json")   # a remade target rebuilds
        return info
    except ValueError as error:          # no preprocessor: the build will fail with the full message
        return {"name": "unavailable", "error": str(error)[:200]}


def _option_defaults():
    """analyze_c_unit's options and their defaults."""
    import inspect
    from orionparser.languages.c.source_map import analyze_c_unit
    return {name: parameter.default for name, parameter in inspect.signature(analyze_c_unit).parameters.items()
            if parameter.default is not inspect.Parameter.empty}


def _plain(value):
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, os.PathLike):
        return str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return repr(value)          # (a callable such as edit_preprocessed: never equal to another one)


def cache_key(path, include_dirs=(), defines=(), root=None, **options):
    """Every option that changes the output is in the key: one equal to analyze_c_unit's default is left out (the
    same graph), any other value is kept - False, or an empty list where the default is not empty, too."""
    raw = path
    path = Path(path).absolute()
    defaults = _option_defaults()
    gnu = options.pop("gnu_extensions", GNU_MODE)
    kept = {}
    for name, value in sorted(options.items()):
        if name in defaults and _plain(value) == _plain(defaults[name]):
            continue
        kept[name] = _plain(value)
    given = [str(raw)] + [str(d) for d in include_dirs]
    for name in ("system_include_dirs", "quote_dirs", "after_dirs", "forced_includes", "imacros"):
        value = options.get(name)
        if isinstance(value, (list, tuple)):
            given.extend(str(v) for v in value)
    material = {
        "options": kept,
        "given": [str(raw)] + [str(d) for d in include_dirs],
        "cwd": os.path.normcase(os.getcwd()) if any(not os.path.isabs(g) for g in given) else None,
        "clang_target": os.environ.get("ORION_CLANG_TARGET") or None,
        "path": os.path.normcase(str(path)),
        "sha256": _sha256(path),
        "include_dirs": [os.path.normcase(str(Path(d).absolute())) for d in include_dirs],
        "defines": list(defines),
        "root": os.path.normcase(str(Path(root).absolute())) if root is not None else None,
        "gnu": bool(gnu),
        "preprocessor": _preprocessor(path),
        "schema": M.GRAPH_SCHEMA_VERSION,
        "format": CACHE_FORMAT,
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


# -- loading only what a graph contains ------------------------------------------------
_ALLOWED = {("networkx.classes.multidigraph", "MultiDiGraph")}


class _GraphUnpickler(pickle.Unpickler):
    """Plain data (dict, list, tuple, str, int, float, bool, None) and networkx's MultiDiGraph only."""

    def find_class(self, module, name):
        if (module, name) in _ALLOWED:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"refused to load {module}.{name} from the graph cache")


def _dump_graph(graph):
    """Pickle without networkx's cached views (``g.nodes``, ``g.edges`` … are cached_property values kept
    in the instance once used; they are rebuilt on demand and are not on the loader's allow-list)."""
    cached = {name: value for name, value in vars(graph).items()
              if type(value).__module__.startswith(("networkx.classes.reportviews", "networkx.classes.coreviews"))}
    for name in cached:
        del graph.__dict__[name]
    try:
        return pickle.dumps(graph, protocol=pickle.HIGHEST_PROTOCOL)
    finally:
        graph.__dict__.update(cached)


def _load_graph(path):
    with open(path, "rb") as stream:
        return _GraphUnpickler(io.BufferedReader(stream)).load()


# -- dependencies -------------------------------------------------------------------------
def _deps_fresh(meta, mode=None):
    """True if every recorded file is unchanged and no recorded absent place exists now.

    Refreshes mtimes in place (second value: something to write back)."""
    mode = mode or verify_mode()
    changed = False
    from orionparser.languages.c.cpp.preprocessor import clock_texts, dir_usable, file_found, timestamp_text
    for path, usable in meta.get("dirs", ()):
        if dir_usable(path) != usable:
            return False, changed
    for path, found, sysroot in meta.get("probes", ()):
        if file_found(path, sysroot) != found:
            return False, changed
    for stamp in meta.get("stamps", ()):
        try:
            stat = os.stat(stamp["path"])
        except OSError:
            if stamp["seconds"] is not None:
                return False, changed
            continue
        if int(stat.st_mtime) != stamp["seconds"] or stat.st_size != stamp["size"] \
                or _sha256(stamp["path"]) != stamp["sha256"]:
            return False, changed
    clock = meta.get("clock") or {}
    if clock.get("time"):
        return False, changed               # (__TIME__: a build now has another time)
    if clock.get("date") and clock["date"] != clock_texts()[0]:
        return False, changed
    for host, text in (clock.get("timestamps") or {}).items():
        if timestamp_text(host) != text:
            return False, changed
    for path in meta.get("absent", ()):
        if os.path.exists(path):
            return False, changed
    for path in meta.get("present", ()):
        if not os.path.isfile(path):
            return False, changed
    recorded = meta.get("recorded", 0)
    for dep in meta.get("deps", ()):
        try:
            stat = os.stat(dep["path"])
        except OSError:
            return False, changed
        same_stat = stat.st_mtime_ns == dep["mtime_ns"] and stat.st_size == dep["size"]
        racy = abs(stat.st_mtime_ns / 1e9 - recorded) < RACY_SECONDS
        if mode == "stat" and same_stat and not racy:
            continue
        if stat.st_size != dep["size"] or _sha256(dep["path"]) != dep["sha256"]:
            return False, changed
        if not same_stat:
            dep["mtime_ns"] = stat.st_mtime_ns
            changed = True
    return True, changed


def _dependencies(path, unit):
    result = getattr(unit, "preprocess_result", None)
    if result is not None:
        # built-in preprocessor: every file it read, with the hash it computed while reading
        deps = []
        for record in result.files:
            try:
                stat = os.stat(record.path)
            except OSError:
                continue
            deps.append({"path": str(record.path), "mtime_ns": stat.st_mtime_ns, "size": stat.st_size,
                         "sha256": record.sha256 if len(record.sha256) == 64 else _sha256(record.path)})
        return deps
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


def recorded_absent(unit, include_dirs=(), system_include_dirs=()):
    """With the built-in preprocessor: for each #include it resolved, the same header name under every
    directory searched before the one it was found in (GCC's order: the includer's folder for "...", then
    -I, -isystem, the target's system directories), where no file is now."""
    result = unit.preprocess_result
    profile = unit.recorded.tool.profile
    chain = [str(Path(d).absolute()) for d in include_dirs] + [str(Path(d).absolute()) for d in system_include_dirs] \
        + [d.host for d in profile.system_dirs]
    absent = set()
    for include in result.includes:
        if include.kind == "include_next" or not include.header or os.path.isabs(include.header):
            continue
        dirs = ([os.path.dirname(include.file)] if not include.system and include.file else []) + chain
        # a header that was not found (tolerant mode) is "absent" in every place it was looked for
        found = os.path.normcase(os.path.abspath(include.resolved)) if include.resolved is not None else None
        for directory in dirs:
            candidate = os.path.join(directory, include.header)
            if found is not None and os.path.normcase(os.path.abspath(candidate)) == found:
                break
            if not os.path.exists(candidate):
                absent.add(os.path.abspath(candidate))
        else:
            continue
    return sorted(absent)


def _absolute(path):
    """``path`` made absolute WITHOUT collapsing ``..`` (os.path.abspath would: ``sub/../top.h`` -> ``top.h`` and the
    probe would no longer need the folder ``sub`` - POSIX resolves ``a/..`` through ``a``, spec §12.10, audit9 D12)."""
    return path if os.path.isabs(path) else os.path.join(os.getcwd(), path)


def recorded_probes(unit):
    """[[path, found, sysroot]] of the built-in preprocessor's probes (file_found asks them again)."""
    result = unit.preprocess_result
    roots = getattr(result, "probe_roots", None) or {}
    return sorted([_absolute(p), bool(found), roots.get(p)] for p, found in (result.probes or {}).items())


def recorded_dirs(unit):
    """[[path, usable]]: each search directory that was given (-I, -isystem, ...) with what the preprocessor made of it."""
    given = getattr(unit.preprocess_result, "dir_probes", None) or {}
    return sorted([p, bool(ok)] for p, ok in given.items())


def recorded_stamps(unit):
    """The files the #pragma once identity compared: path, seconds, size and content as they are now."""
    out = []
    for path, (seconds, size) in sorted((getattr(unit.preprocess_result, "stamps", None) or {}).items()):
        try:
            digest = _sha256(path)
        except OSError:
            digest = None
        out.append({"path": path, "seconds": seconds, "size": size, "sha256": digest})
    return out


def probed(unit):
    """(absent, present): the names the built-in preprocessor looked at (Result.probes) and did not / did find.
    (``recorded_probes`` asks each again exactly; a name not found because of its case under the sysroot exists for
    Windows and is not "absent" here - it would never let the entry hit.)"""
    probes = getattr(unit.preprocess_result, "probes", None) or {}
    absent = sorted({os.path.abspath(p) for p, found in probes.items() if not found and not os.path.exists(p)})
    present = sorted({os.path.abspath(p) for p, found in probes.items() if found})
    return absent, present


def absent_candidates(path, unit, include_dirs=(), system_include_dirs=()):
    """Places that, if a file appeared there, would be found before a header the unit included.

    The external preprocessors do not report how an #include was written nor where they looked, so this
    is reconstructed: for each included header found under one of the search directories (the main file's
    folder, then -I, then -isystem, in that order), the same relative path under every directory searched
    *before* it is a candidate.  Headers included relative to another header's folder, ``#include_next``,
    and the preprocessor's own system directories are not covered (spec §12.10).
    """
    search = [Path(path).absolute().parent] + [Path(d).absolute() for d in include_dirs] \
        + [Path(d).absolute() for d in system_include_dirs]
    main = os.path.normcase(str(Path(path).absolute()))
    absent = []
    for local in unit._local_paths.values():
        if local is None or os.path.normcase(str(Path(local).absolute())) == main:
            continue
        found = Path(local).absolute()
        # the search directory it was found in: the deepest one containing it (the shortest written name)
        matches = []
        for index, directory in enumerate(search):
            try:
                matches.append((len(found.relative_to(directory).parts), index, found.relative_to(directory)))
            except ValueError:
                continue
        if not matches:
            continue
        _, index, relative = min(matches)
        for earlier in search[:index]:
            candidate = earlier / relative
            if not candidate.exists():
                absent.append(str(candidate))
    return sorted(set(absent))


# -- writing ------------------------------------------------------------------------------
def _atomic_write(target, data, attempts=8):
    """Write via a temporary file renamed into place; retry while the target is held by a reader."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=target.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        delay = 0.01
        for attempt in range(attempts):
            try:
                os.replace(temporary, target)
                return
            except PermissionError:
                if attempt == attempts - 1:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 0.2)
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
            fresh, refreshed = _deps_fresh(meta)
            if fresh and meta.get("schema") == M.GRAPH_SCHEMA_VERSION:
                graph = _load_graph(graph_file)
                if graph.graph.get("schema") != M.GRAPH_SCHEMA_VERSION:
                    raise ValueError("schema version")
                if refreshed:
                    try:
                        _atomic_write(deps_file, json.dumps(meta).encode())
                    except OSError:
                        pass
                graph.graph["cache"] = {"hit": True, "key": key, "path": str(graph_file),
                                        "seconds": round(time.perf_counter() - started, 3)}
                return graph
        except Exception:          # unreadable / foreign / broken / refused: rebuild and replace it
            _remove(graph_file, deps_file)
    unit = analyze_c_unit(path, include_dirs=include_dirs, defines=defines, root=root, **options)
    graph = build_c_graph(unit, root=root)
    graph.graph["schema"] = M.GRAPH_SCHEMA_VERSION
    info = {"hit": False, "key": key, "path": str(graph_file) if use_cache else "", "seconds": 0.0}
    if use_cache:
        recorded = time.time()
        builtin = getattr(unit, "preprocess_result", None) is not None
        absent, present = probed(unit) if builtin else ([], [])
        meta = {"schema": M.GRAPH_SCHEMA_VERSION, "source": str(path.absolute()), "material": material,
                "recorded": recorded, "deps": _dependencies(path, unit),
                "absent": sorted(set(recorded_absent(unit, include_dirs, options.get("system_include_dirs", ())))
                                 | set(absent)) if builtin
                else absent_candidates(path, unit, include_dirs, options.get("system_include_dirs", ())),
                "present": present,
                "probes": recorded_probes(unit) if builtin else [],
                "dirs": recorded_dirs(unit) if builtin else [],
                "stamps": recorded_stamps(unit) if builtin else [],
                "clock": dict(getattr(unit.preprocess_result, "clock", None) or {}) if builtin else {}}
        graph.graph["cache"] = dict(info)
        try:
            _atomic_write(graph_file, _dump_graph(graph))
            _atomic_write(deps_file, json.dumps(meta).encode())
        except OSError as error:
            # another process holds the entry: keep the graph, skip the cache
            _remove(deps_file)
            info["write_error"] = f"{type(error).__name__}: {error}"[:300]
    info["seconds"] = round(time.perf_counter() - started, 3)
    graph.graph["cache"] = info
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
