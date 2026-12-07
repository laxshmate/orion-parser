"""PLY parse tables built once per process and cached across processes (audit L11).

``load_parser(name, module_dict, start, tokens, sources)`` returns a PLY ``LRParser``:

* in this process: the tables of a grammar are built once (``yacc.yacc`` takes about 0.3 s for the
  Python grammar) and every later parser shares them;
* across processes: the action / goto tables and the productions are written as JSON (plain data:
  reading it executes nothing and unpickles nothing) to ``<cache dir>/tables/<name>-<key>.json``,
  where key = SHA-256 of the grammar sources, the token list, the start symbol, PLY's version and
  ``TABLE_FORMAT``.  A file that cannot be read, has another key or does not describe the same
  productions is ignored and rewritten.  ``ORION_NO_TABLE_CACHE=1`` turns the disk cache off.

The function takes the grammar as arguments, so another PLY grammar (the C one) can use it too.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import threading

from ply import yacc

TABLE_FORMAT = 1
_BUILT = {}
_LOCK = threading.Lock()


def cache_folder():
    from orionparser.graph.cache import default_cache_dir
    return Path(default_cache_dir()) / "tables"


def table_key(name, sources, tokens, start):
    digest = hashlib.sha256()
    for part in (name, start, yacc.__version__, str(TABLE_FORMAT), " ".join(sorted(tokens))):
        digest.update(part.encode("utf-8") + b"\0")
    for text in sources:
        digest.update(text.encode("utf-8") + b"\0")
    return digest.hexdigest()


class _Tables:
    """What ``yacc.LRParser`` reads from an ``LRTable``."""

    def __init__(self, action, goto, productions):
        self.lr_action = action
        self.lr_goto = goto
        self.lr_productions = productions


def _dump(parser):
    productions = [[p.str, p.name, p.len, p.func, p.file, p.line] for p in parser.productions]
    return {"format": TABLE_FORMAT,
            "action": {str(state): row for state, row in parser.action.items()},
            "goto": {str(state): row for state, row in parser.goto.items()},
            "productions": productions}


def _load(data, module_dict, errorf):
    if data.get("format") != TABLE_FORMAT:
        raise ValueError("format")
    productions = []
    for text, name, length, func, file, line in data["productions"]:
        production = yacc.MiniProduction(text, name, length, func, file, line)
        if func is not None:
            if func not in module_dict:
                raise ValueError(f"no action {func}")
            production.callable = module_dict[func]
        productions.append(production)
    action = {int(state): {str(k): int(v) for k, v in row.items()} for state, row in data["action"].items()}
    goto = {int(state): {str(k): int(v) for k, v in row.items()} for state, row in data["goto"].items()}
    return yacc.LRParser(_Tables(action, goto, productions), errorf)


def _module(module_dict):
    class _M:
        pass
    holder = _M()
    holder.__dict__.update(module_dict)
    return holder


def load_parser(name, module_dict, start, tokens, sources):
    """A fresh ``LRParser`` (its productions' callables are the module's ``p_*`` functions)."""
    with _LOCK:
        template = _BUILT.get(name)
        if template is None:
            template = _build(name, module_dict, start, tokens, sources)
            _BUILT[name] = template
    action, goto, productions, errorf = template
    return yacc.LRParser(_Tables(action, goto, [_copy_production(p) for p in productions]), errorf)


def _copy_production(p):
    copy = yacc.MiniProduction(p.str, p.name, p.len, p.func, p.file, p.line)
    copy.callable = p.callable
    return copy


def _build(name, module_dict, start, tokens, sources):
    errorf = module_dict.get("p_error")
    key = table_key(name, sources, tokens, start)
    path = None
    if os.environ.get("ORION_NO_TABLE_CACHE") != "1":
        try:
            path = cache_folder() / f"{name}-{key[:24]}.json"
        except Exception:  # noqa: BLE001 - no cache folder: build in memory only
            path = None
    if path is not None and path.is_file():
        try:
            parser = _load(json.loads(path.read_text(encoding="utf-8")), module_dict, errorf)
            return parser.action, parser.goto, parser.productions, errorf
        except Exception:  # noqa: BLE001 - a broken / foreign file: rebuilt and replaced
            pass
    parser = yacc.yacc(module=_module(dict(module_dict, tokens=tuple(tokens))), start=start, debug=False,
                       write_tables=False, errorlog=yacc.NullLogger())
    if path is not None:
        try:
            from orionparser.graph.cache import _atomic_write
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(path, json.dumps(_dump(parser)).encode("utf-8"))
        except Exception:  # noqa: BLE001 - another process holds it / read-only: the tables are still used
            pass
    return parser.action, parser.goto, parser.productions, errorf
