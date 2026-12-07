"""Run a recursive walk over a deep tree without RecursionError (python-property-graph-spec.md §14.9).

CPython accepts expressions nested about 3,000 deep (``a + a + …``, ``elif`` chains, unary chains,
``.m()`` chains to about 1,500); the graph builder and the conformance checkers walk the tree
recursively, a few frames per level.  ``call_deep(fn, ...)`` runs ``fn`` in a thread with a 255 MiB
stack and a recursion limit of 200,000 (restored afterwards), so every input CPython accepts is
walked.  Nested calls run in place.
"""
from __future__ import annotations

import sys
import threading

# (stack bytes, recursion limit): the first that can be had is used; Windows refuses 256 MiB and more.  The
# limit scales with the stack (CPython 3.12+ keeps Python-to-Python calls off the C stack, but builtins that
# call back into Python use it).
ATTEMPTS = ((255 * 1024 * 1024, 200_000), (64 * 1024 * 1024, 50_000), (16 * 1024 * 1024, 12_000))
RECURSION_LIMIT, STACK_BYTES = ATTEMPTS[0][1], ATTEMPTS[0][0]
_LOCAL = threading.local()
_LOCK = threading.Lock()
LAST = {}          # what the last call used: {"stack": bytes or None, "limit": int, "attempts": [...]}


class TooDeepError(RecursionError):
    """The input is nested deeper than the stack this process could get allows (``line`` when known)."""

    def __init__(self, message, line=None):
        super().__init__(message)
        self.line = line


def call_deep(fn, *args, deep_line=None, **kwargs):
    """``fn(*args, **kwargs)`` with room for deep recursion.

    Runs in a new thread with the largest stack of ATTEMPTS that the system grants (a smaller one is tried
    when the thread cannot be created, e.g. when memory is short), and a recursion limit to match; inside
    such a call (any thread: the engine's, the GUI's) nested calls run in place.  When no thread can be
    started at all, ``fn`` runs in the calling thread with its own limits.  A RecursionError then becomes
    ``TooDeepError`` with the line ``deep_line()`` names (the deepest point of the input), if given."""
    if getattr(_LOCAL, "inside", False):
        return fn(*args, **kwargs)
    result = {}

    def target():
        _LOCAL.inside = True
        try:
            result["value"] = fn(*args, **kwargs)
        except BaseException as error:  # noqa: BLE001 - re-raised in the caller's thread
            result["error"] = error
        finally:
            _LOCAL.inside = False

    with _LOCK:
        old_limit = sys.getrecursionlimit()
        worker = _worker()
        if worker is not None:
            sys.setrecursionlimit(max(old_limit, LAST["limit"]))
            try:
                done = threading.Event()
                worker.jobs.put((target, done))
                done.wait()
            finally:
                sys.setrecursionlimit(old_limit)
        else:
            _LOCAL.inside = True
            try:
                result["value"] = fn(*args, **kwargs)
            except RecursionError as error:
                result["error"] = error
            finally:
                _LOCAL.inside = False
    error = result.get("error")
    if isinstance(error, RecursionError) and not isinstance(error, TooDeepError):
        line = None
        if deep_line is not None:
            try:
                line = deep_line()
            except Exception:  # noqa: BLE001 - the position is a courtesy
                line = None
        stack = LAST.get("stack")
        where = f" (行 {line} の入れ子)" if line else ""
        room = f"スタック {stack // (1024 * 1024)} MiB" if stack else "新しいスレッドを作れず呼び出し元のスタック"
        raise TooDeepError(f"入力の入れ子が深すぎる{where}: {room}、再帰の上限 {LAST.get('limit')} で足りない",
                           line) from error
    if error is not None:
        raise error
    return result.get("value")


_WORKER = []


def _worker():
    """The long-lived deep-stack thread (created on first use with the largest stack of ATTEMPTS that the
    system grants; a thread per call cost about 1.4 ms).  None when no thread can be started."""
    if _WORKER and _WORKER[0].is_alive():
        return _WORKER[0]
    _WORKER.clear()
    import queue
    tried = []
    for stack, limit in ATTEMPTS:
        try:
            old_size = threading.stack_size(stack)
        except (ValueError, RuntimeError, MemoryError) as error:
            tried.append((stack, f"{type(error).__name__}: {error}"))
            continue
        try:
            jobs = queue.SimpleQueue()

            def run(jobs=jobs):
                while True:
                    job, done = jobs.get()
                    try:
                        job()
                    finally:
                        done.set()
            thread = threading.Thread(target=run, name="orion-deep-walk", daemon=True)
            thread.jobs = jobs
            thread.start()
        except (RuntimeError, MemoryError) as error:          # the stack could not be reserved
            tried.append((stack, f"{type(error).__name__}: {error}"))
            continue
        finally:
            threading.stack_size(old_size)
        LAST.update(stack=stack, limit=limit, attempts=tried)
        _WORKER.append(thread)
        return thread
    LAST.update(stack=None, limit=sys.getrecursionlimit(), attempts=tried)
    return None


def reset_worker():
    """Forget the worker (tests: the next call creates one again with the current ATTEMPTS)."""
    if _WORKER:
        _WORKER[0].jobs.put((lambda: None, threading.Event()))
    _WORKER.clear()


def deepest_line(tree):
    """The ``_line`` of the most deeply nested dict of an AST (without recursion)."""
    best = (0, None)
    stack = [(tree, 0)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict):
            if depth > best[0] and item.get("_line"):
                best = (depth, item["_line"])
            stack.extend((v, depth + 1) for v in item.values() if isinstance(v, (dict, list)))
        elif isinstance(item, list):
            stack.extend((v, depth) for v in item)
    return best[1]


def dumps_deep(obj, **options):
    """``json.dumps``; for trees deeper than the C encoder's fixed recursion limit, the pure-Python
    encoder under ``call_deep`` (same text)."""
    import json
    try:
        return json.dumps(obj, **options)
    except RecursionError:
        pass
    from json import encoder

    def encode():
        saved = encoder.c_make_encoder
        encoder.c_make_encoder = None            # JSONEncoder.iterencode then uses _make_iterencode
        try:
            return json.dumps(obj, **options)
        finally:
            encoder.c_make_encoder = saved
    with _JSON_LOCK:
        return call_deep(encode)


def loads_deep(text):
    """``json.loads``; deep documents through the pure-Python scanner under ``call_deep``."""
    import json
    try:
        return json.loads(text)
    except RecursionError:
        pass
    from json import scanner

    def decode():
        decoder = json.JSONDecoder()
        decoder.scan_once = scanner.py_make_scanner(decoder)
        return decoder.decode(text)
    return call_deep(decode)


_JSON_LOCK = threading.Lock()
