"""call_deep (python-property-graph-spec.md §14.9): deep inputs from any thread, smaller stacks when memory is
short, a clear "too deep" error with a position, and the cost of the thread per call."""
import threading
import time

import pytest

from orionparser.graph import py_deep
from orionparser.graph.py_builder import build_py_graph

DEEP = "y = " + " + ".join("a" for _ in range(2900)) + "\n"


def test_from_another_thread_like_the_engine_or_the_gui():
    out = {}

    def worker():
        out["nodes"] = build_py_graph(DEEP).number_of_nodes()
    thread = threading.Thread(target=worker)     # a default-size thread, as a JSON-RPC handler / GUI worker
    thread.start()
    thread.join()
    assert out["nodes"] > 2900


def test_concurrent_calls_from_several_threads():
    results = []

    def worker():
        results.append(build_py_graph(DEEP).number_of_nodes())
    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 3 and len(set(results)) == 1


def test_a_smaller_stack_when_the_big_one_is_refused(monkeypatch):
    real = threading.stack_size

    def refuse_big(size=0):
        if size > 64 * 1024 * 1024:
            raise ValueError("size not valid")      # as when memory is short
        return real(size)
    monkeypatch.setattr(py_deep.threading, "stack_size", refuse_big)
    py_deep.reset_worker()
    try:
        assert build_py_graph(DEEP).number_of_nodes() > 2900
        assert py_deep.LAST["stack"] == 64 * 1024 * 1024 and py_deep.LAST["attempts"]
    finally:
        monkeypatch.undo()
        py_deep.reset_worker()


def test_no_thread_at_all_gives_a_positioned_too_deep_error(monkeypatch):
    def refuse(size=0):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(py_deep.threading, "stack_size", refuse)
    py_deep.reset_worker()
    assert build_py_graph("x = 1\n").number_of_nodes() > 1          # shallow inputs still work in place
    deep = "if a == 0:\n    pass\n" + "".join(f"elif a == {i}:\n    pass\n" for i in range(1, 2900))
    with pytest.raises(py_deep.TooDeepError) as caught:
        build_py_graph(deep)
    assert caught.value.line is not None and caught.value.line > 1000
    assert "深すぎる" in str(caught.value)
    monkeypatch.undo()
    py_deep.reset_worker()


def test_the_thread_per_call_costs_little():
    sources = [f"def f{i}(x):\n    return x + {i}\n" for i in range(300)]
    started = time.perf_counter()
    for source in sources:
        build_py_graph(source)
    with_thread = time.perf_counter() - started
    py_deep._LOCAL.inside = True          # nested mode: no thread
    try:
        started = time.perf_counter()
        for source in sources:
            build_py_graph(source)
        without = time.perf_counter() - started
    finally:
        py_deep._LOCAL.inside = False
    per_call_ms = (with_thread - without) / len(sources) * 1000
    print(f"thread per call: {per_call_ms:.3f} ms (with {with_thread:.2f}s, without {without:.2f}s)")
    assert per_call_ms < 5.0
