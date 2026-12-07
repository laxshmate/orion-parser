"""Graph cache (spec §12.10): hits, invalidation by content / header / options, recovery, invalidate()."""
import os
from pathlib import Path

from orionparser.graph import model as M
from orionparser.graph.cache import cache_key, invalidate, load_or_build


def project(tmp_path):
    """A .i whose line markers name a readable header, so the header is a dependency."""
    (tmp_path / "h.h").write_text("int helper(int);\n", encoding="utf-8")
    source = tmp_path / "main.i"
    source.write_text('# 1 "main.c"\n# 1 "h.h" 1\nint helper(int);\n# 2 "main.c" 2\n'
                      'int main(void) { return helper(1); }\n', encoding="utf-8", newline="\n")
    return source


def build(source, cache, **kwargs):
    return load_or_build(source, root=source.parent, cache_dir=cache, **kwargs)


def test_hit_and_content_change(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    first = build(source, cache)
    assert first.graph["cache"]["hit"] is False and Path(first.graph["cache"]["path"]).exists()
    second = build(source, cache)
    assert second.graph["cache"]["hit"] is True and second.graph["cache"]["key"] == first.graph["cache"]["key"]
    assert sorted(second.nodes) == sorted(first.nodes) and second.graph["schema"] == M.GRAPH_SCHEMA_VERSION
    source.write_text(source.read_text(encoding="utf-8") + "int extra;\n", encoding="utf-8")
    third = build(source, cache)
    assert third.graph["cache"]["hit"] is False and "main.c::extra" in third


def test_header_change_invalidates_and_touch_does_not(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    build(source, cache)
    header = tmp_path / "h.h"
    stat = header.stat()
    os.utime(header, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))   # same content, new mtime
    assert build(source, cache).graph["cache"]["hit"] is True
    header.write_text("int helper(long);\n", encoding="utf-8")                  # same size, new content
    os.utime(header, ns=(stat.st_atime_ns, stat.st_mtime_ns + 9_000_000_000))
    assert build(source, cache).graph["cache"]["hit"] is False
    assert build(source, cache).graph["cache"]["hit"] is True


def test_options_make_different_keys(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    plain = build(source, cache)
    defined = build(source, cache, defines=["DEBUG=1"])
    assert defined.graph["cache"]["hit"] is False and defined.graph["cache"]["key"] != plain.graph["cache"]["key"]
    assert cache_key(source, defines=["A"])[0] != cache_key(source, defines=["B"])[0]
    assert cache_key(source, undefines=["X"])[0] != cache_key(source)[0]
    assert build(source, cache).graph["cache"]["hit"] is True


def test_broken_cache_is_rebuilt(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    entry = Path(build(source, cache).graph["cache"]["path"])
    entry.write_bytes(b"not a pickle")
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False and "main.c::main" in again
    assert build(source, cache).graph["cache"]["hit"] is True        # the broken file was replaced
    deps = entry.with_name(entry.name.replace(".pickle", ".deps.json"))
    deps.write_text("{", encoding="utf-8")
    assert build(source, cache).graph["cache"]["hit"] is False


def test_invalidate(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    other = tmp_path / "other.i"
    other.write_text('# 1 "other.c"\nint z;\n', encoding="utf-8")
    build(source, cache)
    build(other, cache)
    assert invalidate(source, cache_dir=cache) == 1
    assert build(source, cache).graph["cache"]["hit"] is False
    assert build(other, cache).graph["cache"]["hit"] is True
    assert invalidate(cache_dir=cache) == 2
    assert list(cache.iterdir()) == []
    assert load_or_build(other, root=tmp_path, cache_dir=cache, use_cache=False).graph["cache"]["hit"] is False
    assert list(cache.iterdir()) == []
