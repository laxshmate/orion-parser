"""Python graph cache (python-property-graph-spec.md §14.4): same design as the C cache."""
import pickle

from orionparser.graph import py_cache
from orionparser.graph import py_model as P
from orionparser.graph.py_project import build_py_project


def entry_files(cache_dir):
    return sorted(p.name for p in (cache_dir / "python").glob("*"))


def test_hit_after_miss_and_same_graph(tmp_path):
    src = tmp_path / "m.py"
    src.write_text("def f():\n    return 1\n", encoding="utf-8")
    first = py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    second = py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    assert first.graph["cache"]["hit"] is False and second.graph["cache"]["hit"] is True
    assert dict(first.nodes(data=True)) == dict(second.nodes(data=True))
    assert sorted(map(repr, first.edges(keys=True, data=True))) == sorted(map(repr, second.edges(keys=True, data=True)))
    assert {k: v for k, v in first.graph.items() if k != "cache"} == {k: v for k, v in second.graph.items() if k != "cache"}
    assert {n.rsplit(".", 1)[1] for n in entry_files(tmp_path / "c")} == {"pickle", "json"}


def test_key_follows_content_root_module_and_schema(tmp_path, monkeypatch):
    src = tmp_path / "m.py"
    src.write_text("x = 1\n", encoding="utf-8")
    key, _ = py_cache.module_key(src, tmp_path)
    assert py_cache.module_key(src, tmp_path)[0] == key
    assert py_cache.module_key(src, tmp_path, module="pkg.m")[0] != key
    assert py_cache.module_key(src, tmp_path / "other")[0] != key
    monkeypatch.setattr(P, "PY_GRAPH_SCHEMA_VERSION", P.PY_GRAPH_SCHEMA_VERSION + 100)
    assert py_cache.module_key(src, tmp_path)[0] != key
    monkeypatch.undo()
    src.write_text("x = 2\n", encoding="utf-8")
    assert py_cache.module_key(src, tmp_path)[0] != key


def test_changed_file_is_rebuilt(tmp_path):
    src = tmp_path / "m.py"
    src.write_text("def f(): pass\n", encoding="utf-8")
    py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    src.write_text("def g(): pass\n", encoding="utf-8")
    g = py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    assert g.graph["cache"]["hit"] is False
    assert any(d.get("name") == "g" for _, d in g.nodes(data=True))


def test_broken_and_foreign_entries_are_rebuilt(tmp_path):
    src = tmp_path / "m.py"
    src.write_text("def f(): pass\n", encoding="utf-8")
    g = py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    entry = tmp_path / "c" / "python" / f"{g.graph['cache']['key']}.pickle"
    entry.write_bytes(b"not a pickle")
    again = py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    assert again.graph["cache"]["hit"] is False and any(d.get("name") == "f" for _, d in again.nodes(data=True))

    class Evil:
        def __reduce__(self):
            return (print, ("pwned",))
    entry.write_bytes(pickle.dumps(Evil()))                 # a refused global: removed and rebuilt
    third = py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    assert third.graph["cache"]["hit"] is False
    assert py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c").graph["cache"]["hit"] is True


def test_no_cache_writes_nothing_and_invalidate_removes(tmp_path):
    src = tmp_path / "m.py"
    src.write_text("x = 1\n", encoding="utf-8")
    py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c", use_cache=False)
    assert not (tmp_path / "c" / "python").exists()
    py_cache.load_or_build(src, root=tmp_path, cache_dir=tmp_path / "c")
    assert py_cache.invalidate(tmp_path / "c") == 2 and entry_files(tmp_path / "c") == []


def test_project_cache_follows_the_set_of_files_and_each_hash(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.py").write_text("def f(): pass\n", encoding="utf-8")
    (root / "main.py").write_text("from a import f\n\ndef main():\n    f()\n", encoding="utf-8")
    cache = tmp_path / "c"
    first = build_py_project(root, cache_dir=cache)
    second = build_py_project(root, cache_dir=cache)
    assert first.graph["cache"]["hit"] is False and second.graph["cache"]["hit"] is True
    assert (first.number_of_nodes(), first.number_of_edges()) == (second.number_of_nodes(), second.number_of_edges())
    (root / "b.py").write_text("def g(): pass\n", encoding="utf-8")            # a file added
    third = build_py_project(root, cache_dir=cache)
    assert third.graph["cache"]["hit"] is False
    assert any(d.get("name") == "g" for _, d in third.nodes(data=True))
    (root / "a.py").write_text("def f():\n    return 2\n", encoding="utf-8")   # a file changed
    assert build_py_project(root, cache_dir=cache).graph["cache"]["hit"] is False
    (root / "b.py").unlink()                                                    # a file removed
    fifth = build_py_project(root, cache_dir=cache)
    assert fifth.graph["cache"]["hit"] is False and not any(d.get("name") == "g" for _, d in fifth.nodes(data=True))


def test_c_cache_file_is_not_touched():
    """py_cache imports the C cache's helpers; it does not define its own unpickler."""
    import inspect
    from orionparser.graph import cache
    assert py_cache._load_graph is cache._load_graph and py_cache._atomic_write is cache._atomic_write
    assert "Unpickler" not in inspect.getsource(py_cache)
