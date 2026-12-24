"""Graph cache (spec §12.10): hits, invalidation by content / header / options, recovery, invalidate()."""
import os
from pathlib import Path

import pytest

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


# -- audit 3: same-size edits, shadowing headers, concurrent writers, planted pickles --------------
import pickle
import subprocess
import sys
import textwrap

import pytest

from orionparser.graph import cache as cache_module


def test_same_size_edit_with_restored_mtime_is_seen(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    build(source, cache)
    header = tmp_path / "h.h"
    stat = header.stat()
    header.write_text("int helper(ynt);\n", encoding="utf-8")         # same length, other content
    os.utime(header, ns=(stat.st_atime_ns, stat.st_mtime_ns))           # and the old mtime back
    assert header.stat().st_size == stat.st_size
    assert build(source, cache).graph["cache"]["hit"] is False


def test_stat_mode_still_hashes_recent_files(tmp_path, monkeypatch):
    source, cache = project(tmp_path), tmp_path / "cache"
    build(source, cache)
    header = tmp_path / "h.h"
    stat = header.stat()
    header.write_text("int helper(ynt);\n", encoding="utf-8")
    os.utime(header, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    monkeypatch.setenv("ORION_CACHE_VERIFY", "stat")
    # written within 2 s of the recording (racy): the hash is compared even in stat mode
    assert build(source, cache).graph["cache"]["hit"] is False


def _cpp():
    from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


@pytest.mark.skipif(not _cpp(), reason="needs a C preprocessor")
def test_a_header_appearing_earlier_on_the_include_path_invalidates(tmp_path):
    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    (tmp_path / "second" / "conf.h").write_text("#define LEVEL 2\n", encoding="utf-8")
    source = tmp_path / "main.c"
    source.write_text('#include "conf.h"\nint level(void) { return LEVEL; }\n', encoding="utf-8")
    dirs = [tmp_path / "first", tmp_path / "second"]
    cache = tmp_path / "cache"
    first = load_or_build(source, include_dirs=dirs, root=tmp_path, cache_dir=cache)
    meta = next(cache.glob("*.deps.json")).read_text(encoding="utf-8")
    assert str(tmp_path / "first" / "conf.h") in meta.replace("\\\\", "\\")          # recorded as absent
    assert load_or_build(source, include_dirs=dirs, root=tmp_path, cache_dir=cache).graph["cache"]["hit"]
    (tmp_path / "first" / "conf.h").write_text("#define LEVEL 1\n", encoding="utf-8")   # now shadows it
    again = load_or_build(source, include_dirs=dirs, root=tmp_path, cache_dir=cache)
    assert again.graph["cache"]["hit"] is False
    raws = {d["raw"] for _, d in again.nodes(data=True) if d["kind"] == M.NUM}
    assert raws == {"1"} and {d["raw"] for _, d in first.nodes(data=True) if d["kind"] == M.NUM} == {"2"}


def test_a_held_entry_does_not_raise(tmp_path, monkeypatch):
    source, cache = project(tmp_path), tmp_path / "cache"

    def refuse(*_args):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(cache_module.os, "replace", refuse)
    monkeypatch.setattr(cache_module.time, "sleep", lambda _s: None)
    g = build(source, cache)
    assert g.graph["cache"]["hit"] is False and "PermissionError" in g.graph["cache"]["write_error"]
    assert "main.c::main" in g and not list(cache.glob("*.tmp")) and not list(cache.glob("*.deps.json"))


def test_concurrent_writer_and_reader(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    script = textwrap.dedent(f"""\
        import sys
        sys.path.insert(0, {str(Path(__file__).resolve().parents[2] / "src")!r})
        from orionparser.graph.cache import load_or_build, invalidate
        errors = 0
        for i in range(25):
            try:
                g = load_or_build({str(source)!r}, root={str(tmp_path)!r}, cache_dir={str(cache)!r})
                assert "main.c::main" in g
                if sys.argv[1] == "writer":
                    invalidate({str(source)!r}, cache_dir={str(cache)!r})
            except Exception as error:
                errors += 1
                print(type(error).__name__, error)
        print("errors", errors)
        """)
    runner = tmp_path / "run.py"
    runner.write_text(script, encoding="utf-8")
    processes = [subprocess.Popen([sys.executable, str(runner), role], stdout=subprocess.PIPE, text=True)
                 for role in ("writer", "reader", "reader")]
    outputs = [p.communicate(timeout=300)[0] for p in processes]
    assert all(out.strip().endswith("errors 0") for out in outputs), outputs


class _Planted:
    def __init__(self, marker):
        self.marker = marker

    def __reduce__(self):
        return (open, (self.marker, "w"))


def test_planted_pickle_does_not_run(tmp_path):
    source, cache = project(tmp_path), tmp_path / "cache"
    entry = Path(build(source, cache).graph["cache"]["path"])
    marker = tmp_path / "pwned.txt"
    entry.write_bytes(pickle.dumps(_Planted(str(marker))))
    g = build(source, cache)
    assert not marker.exists()                                        # the payload was refused, not run
    assert g.graph["cache"]["hit"] is False and "main.c::main" in g
    assert build(source, cache).graph["cache"]["hit"] is True         # the entry was replaced


def test_a_graph_whose_views_were_used_is_still_cached(tmp_path, monkeypatch):
    from orionparser.graph import c_builder
    original = c_builder.build_c_graph

    def build_and_look(*args, **kwargs):
        g = original(*args, **kwargs)
        list(g.nodes(data=True)), list(g.edges)            # networkx caches these views in the instance
        return g
    monkeypatch.setattr(c_builder, "build_c_graph", build_and_look)
    source, cache = project(tmp_path), tmp_path / "cache"
    build(source, cache)
    assert build(source, cache).graph["cache"]["hit"] is True


def test_same_size_edit_rebuilds_from_the_new_content(tmp_path):
    """The built-in preprocessor must not reuse tokens of a file edited with the same size and mtime."""
    (tmp_path / "h.h").write_text("int helper(int);\n", encoding="utf-8")
    source, cache = tmp_path / "m.c", tmp_path / "cache"
    source.write_text('#include "h.h"\nint main(void) { return 0; }\n', encoding="utf-8")
    first = build(source, cache)
    assert first.graph["preprocessor"]["name"] == "orion-cpp"
    header = tmp_path / "h.h"
    stat = header.stat()
    header.write_text("int helpex(int);\n", encoding="utf-8")
    os.utime(header, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False
    names = lambda g: {d["name"] for _, d in g.nodes(data=True) if d["kind"] == M.FUNC}
    assert "helpex" in names(again) and "helpex" not in names(first)
    assert build(source, cache).graph["cache"]["hit"] is True


# -- audit5 (spec §12.10): every option in the key, the files whose existence was looked at ---------------
def test_false_and_non_default_options_are_in_the_key(tmp_path):
    source = tmp_path / "s.c"
    source.write_text("int f(void) { return ({ 1; }); }\n", encoding="utf-8", newline="\n")
    cache = tmp_path / "cache"
    plain = cache_key(source)[0]
    assert cache_key(source, gnu_extensions=True)[0] == plain           # the default: the same graph
    assert cache_key(source, gnu_extensions=False)[0] != plain
    assert cache_key(source, lenient=True)[0] != plain
    assert cache_key(source, gnu_extensions=False, lenient=True)[0] not in (plain, cache_key(source, lenient=True)[0])
    assert cache_key(source, tolerant=True)[0] != plain
    # the GNU graph cached first: the strict request is not answered from it (clang -pedantic-errors rejects)
    assert build(source, cache).graph["cache"]["hit"] is False
    with pytest.raises(ValueError):
        build(source, cache, gnu_extensions=False)
    assert build(source, cache).graph["cache"]["hit"] is True


def _probe_project(tmp_path):
    (tmp_path / "there.h").write_text("int there;\n", encoding="utf-8", newline="\n")
    source = tmp_path / "p.c"
    source.write_text('#if __has_include("missing.h")\nint have_missing;\n#endif\n'
                      '#if __has_include("there.h")\nint have_there;\n#endif\n'
                      '#if __has_include_next(<nextprobe.h>)\nint have_next;\n#endif\n',
                      encoding="utf-8", newline="\n")
    return source


def test_has_include_probe_created_invalidates(tmp_path):
    source, cache = _probe_project(tmp_path), tmp_path / "cache"
    first = build(source, cache)
    assert "p.c::have_missing" not in first and "p.c::have_there" in first
    assert build(source, cache).graph["cache"]["hit"] is True
    (tmp_path / "missing.h").write_text("\n", encoding="utf-8")
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False and "p.c::have_missing" in again


def test_has_include_probe_removed_invalidates(tmp_path):
    source, cache = _probe_project(tmp_path), tmp_path / "cache"
    build(source, cache)
    (tmp_path / "there.h").unlink()
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False and "p.c::have_there" not in again


def test_has_include_next_probe_created_invalidates(tmp_path):
    source, cache = _probe_project(tmp_path), tmp_path / "cache"
    inc = tmp_path / "inc"
    inc.mkdir()
    first = build(source, cache, include_dirs=[inc])
    assert "p.c::have_next" not in first
    (inc / "nextprobe.h").write_text("\n", encoding="utf-8")
    again = build(source, cache, include_dirs=[inc])
    assert again.graph["cache"]["hit"] is False and "p.c::have_next" in again


def test_include_search_miss_before_the_found_header_invalidates(tmp_path):
    first_dir, second_dir = tmp_path / "a", tmp_path / "b"
    first_dir.mkdir()
    second_dir.mkdir()
    (second_dir / "cfg.h").write_text("int from_b;\n", encoding="utf-8")
    source = tmp_path / "m.c"
    source.write_text("#include <cfg.h>\n", encoding="utf-8", newline="\n")
    cache = tmp_path / "cache"
    first = build(source, cache, include_dirs=[first_dir, second_dir])
    assert any(d.get("name") == "from_b" for _, d in first.nodes(data=True))
    (first_dir / "cfg.h").write_text("int from_a;\n", encoding="utf-8")
    again = build(source, cache, include_dirs=[first_dir, second_dir])
    assert again.graph["cache"]["hit"] is False and any(d.get("name") == "from_a" for _, d in again.nodes(data=True))


# -- audit8 R24: what changes a unit without being read --------------------------------------------------------
def _once_pair(tmp_path):
    """Two #pragma once headers with the same content; GNU cpp skips the second when it also has the first's size
    and modification time (seconds).  ``read_twice`` is declared when the second one is read."""
    for name in ("once_a.h", "once_b.h"):
        (tmp_path / name).write_text("#pragma once\n#ifdef SEEN\nint read_twice;\n#endif\n#define SEEN\n",
                                     encoding="utf-8", newline="\n")
    stamp = (tmp_path / "once_a.h").stat()
    os.utime(tmp_path / "once_b.h", ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    source = tmp_path / "u.c"
    source.write_text('#include "once_a.h"\n#include "once_b.h"\nint f(void) { return 0; }\n',
                      encoding="utf-8", newline="\n")
    return source


def _named(graph, name):
    return any(d.get("name") == name for _, d in graph.nodes(data=True))


@pytest.mark.parametrize("touched", ["once_b.h", "once_a.h"])
def test_pragma_once_identity_broken_by_a_touch_invalidates(tmp_path, touched):
    source, cache = _once_pair(tmp_path), tmp_path / "cache"
    first = build(source, cache)
    assert not _named(first, "read_twice")
    assert build(source, cache).graph["cache"]["hit"] is True
    later = (tmp_path / touched).stat().st_mtime + 5
    os.utime(tmp_path / touched, (later, later))
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False and _named(again, "read_twice")


def test_pragma_once_identity_made_by_a_touch_invalidates(tmp_path):
    source, cache = _once_pair(tmp_path), tmp_path / "cache"
    later = (tmp_path / "once_b.h").stat().st_mtime + 5
    os.utime(tmp_path / "once_b.h", (later, later))
    assert _named(build(source, cache), "read_twice")
    stamp = (tmp_path / "once_a.h").stat()
    os.utime(tmp_path / "once_b.h", ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False and not _named(again, "read_twice")


def _texts(graph):
    return {d.get("raw") for _, d in graph.nodes(data=True) if d.get("raw")}


def test_timestamp_follows_the_file_time(tmp_path):
    source, cache = tmp_path / "t.c", tmp_path / "cache"
    source.write_text("const char *s = __TIMESTAMP__;\n", encoding="utf-8", newline="\n")
    first = build(source, cache)
    assert build(source, cache).graph["cache"]["hit"] is True
    later = source.stat().st_mtime + 3600
    os.utime(source, (later, later))
    again = build(source, cache)
    assert again.graph["cache"]["hit"] is False and _texts(again) != _texts(first)


def test_time_is_never_served_and_date_only_on_its_day(tmp_path, monkeypatch):
    from orionparser.languages.c.cpp import preprocessor
    cache = tmp_path / "cache"
    clock = tmp_path / "clock.c"
    clock.write_text("const char *t = __TIME__;\n", encoding="utf-8", newline="\n")
    build(clock, cache)
    assert build(clock, cache).graph["cache"]["hit"] is False
    day = tmp_path / "day.c"
    day.write_text("const char *d = __DATE__;\n", encoding="utf-8", newline="\n")
    build(day, cache)
    assert build(day, cache).graph["cache"]["hit"] is True
    monkeypatch.setattr(preprocessor, "clock_texts", lambda now=None: ('"Jan  1 1999"', '"00:00:00"'))
    assert build(day, cache).graph["cache"]["hit"] is False


def test_key_has_the_clang_target_and_the_folder_of_relative_paths(tmp_path, monkeypatch):
    source = project(tmp_path)
    monkeypatch.delenv("ORION_CLANG_TARGET", raising=False)
    plain = cache_key(source)[0]
    monkeypatch.setenv("ORION_CLANG_TARGET", "aarch64-linux-gnu")
    assert cache_key(source)[0] != plain
    monkeypatch.delenv("ORION_CLANG_TARGET")
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.i").write_bytes(source.read_bytes())
    monkeypatch.chdir(tmp_path)
    here = cache_key(Path("main.i"), forced_includes=["h.h"])[0]
    monkeypatch.chdir(other)
    (other / "h.h").write_bytes((tmp_path / "h.h").read_bytes())
    assert cache_key(Path("main.i"), forced_includes=["h.h"])[0] != here


def test_file_found_asks_the_case_under_the_sysroot(tmp_path):
    from orionparser.languages.c.cpp.preprocessor import file_found
    root = tmp_path / "sysroot"
    (root / "usr" / "include").mkdir(parents=True)
    (root / "usr" / "include" / "Stdio.h").write_text("\n", encoding="utf-8")
    asked = str(root / "usr" / "include" / "stdio.h")
    assert file_found(asked) is (os.name == "nt")       # (Windows: the case does not count)
    assert file_found(asked, str(root)) is False       # (Linux semantics in the sysroot)
    (root / "usr" / "include" / "Stdio.h").rename(root / "usr" / "include" / "stdio.h")
    assert file_found(asked, str(root)) is True
    assert file_found(str(tmp_path / "gone" / ".." / "sysroot" / "usr" / "include" / "stdio.h")) is False
