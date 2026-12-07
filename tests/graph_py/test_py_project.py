"""Python projects (python-property-graph-spec.md §14.2): files, module names, imports, calls across modules."""
from pathlib import Path
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.py_project import build_py_project, collect_files, import_root, module_name, resolver_of

PROJECTS = Path(__file__).resolve().parents[1] / "conformance" / "py_projects"


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


def project(tmp_path, files, **options):
    return build_py_project(write(tmp_path / "proj", files), use_cache=False, **options)


def func(g, qualname, file=None):
    found = [n for n, d in g.nodes(data=True) if d["kind"] == M.FUNC and d.get("qualname") == qualname
             and (file is None or d["file"].replace("\\", "/").endswith(file))]
    assert len(found) == 1, (qualname, found)
    return found[0]


def calls_to(g, caller_q, file=None):
    """{callee qualname or name: certainty} of the calls inside one def."""
    caller = func(g, caller_q, file)
    out = {}
    stack = [caller]
    seen = set()
    while stack:
        node = stack.pop()
        for _, child, data in g.out_edges(node, data=True):
            if data["layer"] == M.AST and child not in seen and (g.nodes[child]["kind"] != M.FUNC):
                seen.add(child)
                stack.append(child)
            if data["layer"] == M.CALL_LAYER and g.nodes[node]["kind"] == M.CALL:
                target = g.nodes[child]
                out[target.get("qualname") or target.get("name")] = data["certainty"]
    return out


def test_collect_files_skips_caches_venvs_and_hidden(tmp_path):
    root = write(tmp_path / "p", {"a.py": "", "pkg/__init__.py": "", "pkg/__pycache__/x.py": "",
                                  ".hidden/h.py": "", "venv/pyvenv.cfg": "", "venv/lib/v.py": "",
                                  "node_modules/n.py": ""})
    files, skipped = collect_files(root)
    names = sorted(p.relative_to(root).as_posix() for p in files)
    assert names == ["a.py", "pkg/__init__.py"]
    reasons = {Path(u["file"]).name: u["skipped"] for u in skipped}
    assert {"__pycache__", ".hidden", "venv"} <= set(reasons)


def test_module_names_packages_namespace_and_src_layout(tmp_path):
    root = write(tmp_path / "p", {"src/app/__init__.py": "", "src/app/core.py": "", "ns/tool.py": "", "main.py": ""})
    assert import_root(root, None) == (root / "src").absolute()      # src/ layout
    roots = [root / "src", root]
    assert module_name(root / "src/app/__init__.py", roots) == ("app", True)
    assert module_name(root / "src/app/core.py", roots) == ("app.core", False)
    assert module_name(root / "ns/tool.py", roots) == ("ns.tool", False)
    assert import_root(root / "src" / "app", None) == (root / "src").absolute()


def test_imports_from_relative_alias_and_reexport(tmp_path):
    g = project(tmp_path, {
        "pkg/__init__.py": "from .core import run as go\n",
        "pkg/core.py": "def run():\n    return 1\n",
        "pkg/sub/__init__.py": "",
        "pkg/sub/a.py": "from ..core import run\nfrom .. import core\n\ndef f():\n    return run() + core.run()\n",
        "main.py": "import pkg\nfrom pkg import go\nimport pkg.core as pc\n\ndef main():\n    return go() + pkg.go() + pc.run()\n",
    })
    resolver = resolver_of(g)
    assert resolver.resolve_name("main", "go")[0][0] == "func"
    assert resolver.resolve_name("main", "pc") == [("module", "pkg.core")]
    assert calls_to(g, "main", "main.py") == {"run": "direct"}
    assert calls_to(g, "f", "a.py") == {"run": "direct"}


def test_star_import_all_and_public_names_and_unknown(tmp_path):
    g = project(tmp_path, {
        "a.py": "__all__ = ['f']\n\ndef f(): pass\n\ndef g(): pass\n",
        "b.py": "def h(): pass\n\ndef _p(): pass\n",
        "main.py": "from a import *\nfrom b import *\n\ndef main():\n    f()\n    h()\n",
        "other.py": "from a import *\nfrom os.path import *\n\ndef main():\n    f()\n",
    })
    resolver = resolver_of(g)
    assert resolver.public_names("a") == {"f"}
    assert "h" in resolver.public_names("b") and "_p" not in resolver.public_names("b")
    out = calls_to(g, "main", "main.py")
    assert out["f"] == "direct" and out["h"] == "direct"
    # a later star import from outside the project may rebind f: a candidate, not direct
    assert calls_to(g, "main", "other.py")["f"] == "candidate"


def test_conditional_imports_both_sides_and_function_level(tmp_path):
    g = project(tmp_path, {
        "fast.py": "def speed(): return 2\n",
        "slow.py": "def speed(): return 1\n",
        "main.py": "try:\n    from fast import speed\nexcept ImportError:\n    from slow import speed\n\n"
                   "def main():\n    from slow import speed as s2\n    return speed() + s2()\n",
    })
    out = calls_to(g, "main", "main.py")
    assert out == {"speed": "candidate"}
    targets = [g.nodes[v]["file"] for _, v, d in g.edges(data=True) if d["layer"] == M.CALL_LAYER
               and g.nodes[v].get("qualname") == "speed"]
    assert any(t.endswith("fast.py") for t in targets) and any(t.endswith("slow.py") for t in targets)


def test_cycle_of_reexports_stops(tmp_path):
    g = project(tmp_path, {"a.py": "from b import x\n", "b.py": "from a import x\n",
                           "main.py": "from a import x\n\ndef main():\n    x()\n"})
    answer = resolver_of(g).resolve_name("main", "x")
    assert all(t[0] == "unresolved" for t in answer)


def test_method_calls_with_known_receivers_and_mro(tmp_path):
    g = project(tmp_path, {
        "base.py": "class Base:\n    def run(self):\n        return self.hook()\n    def hook(self): return 0\n",
        "child.py": "from base import Base\n\nclass Child(Base):\n    def hook(self): return 1\n",
        "main.py": "from child import Child\nfrom base import Base\n\n"
                   "def use(x: Child):\n    return x.run()\n\n"
                   "def main():\n    c = Child()\n    Child().run()\n    Base().hook()\n    return c.run() + use(c)\n",
    })
    main = calls_to(g, "main", "main.py")
    assert main["Base.run"] == "direct"           # Child() -> run found in Base by the MRO, no override
    assert main["Base.hook"] == "candidate"       # Child overrides hook: a Base() receiver might be a Child
    assert calls_to(g, "use", "main.py")["Base.run"] == "candidate"     # annotated: a subclass instance
    assert set(calls_to(g, "Base.run", "base.py")) == {"Base.hook", "Child.hook"}


def test_external_and_stdlib_calls_are_unresolved_with_module(tmp_path):
    g = project(tmp_path, {"main.py": "import json\nimport numpy_missing\n\ndef main():\n    json.dumps(1)\n"
                                      "    numpy_missing.go()\n"})
    unresolved = {d["name"]: d for _, d in g.nodes(data=True) if d["kind"] == M.UNRESOLVED}
    assert unresolved["json.dumps"].get("stdlib") is True
    assert unresolved["numpy_missing.go"].get("stdlib") is False
    assert "numpy_missing" in unresolved["numpy_missing.go"].get("external_module", "")


def test_importlib_literal_is_a_candidate_include(tmp_path):
    g = project(tmp_path, {"plugins/__init__.py": "", "plugins/alpha.py": "def run(): pass\n",
                           "main.py": "import importlib\n\ndef main():\n    importlib.import_module('plugins.alpha')\n"})
    includes = [(g.nodes[u]["kind"], g.nodes[v]["file"], d) for u, v, d in g.edges(data=True)
                if d["layer"] == M.INCLUDE and g.nodes[v]["file"].endswith("alpha.py")]
    assert any(d.get("candidate") for _, _, d in includes)


def test_failed_file_is_listed_and_others_kept(tmp_path):
    g = project(tmp_path, {"ok.py": "def f(): pass\n", "bad.py": "def (:\n"})
    assert any(d["kind"] == M.FUNC and d["name"] == "f" for _, d in g.nodes(data=True))
    assert len(g.graph["units"]) >= 2


@pytest.mark.parametrize("name", sorted(p.name for p in PROJECTS.iterdir() if p.is_dir()))
def test_conformance_projects_build(name):
    g = build_py_project(PROJECTS / name, use_cache=False)
    assert g.graph["modules"] and not [u for u in g.graph["units"] if u.get("error")]


def test_parallel_build_matches_serial(tmp_path):
    files = {f"m{i}.py": f"from m{(i + 1) % 4} import f{(i + 1) % 4}\n\ndef f{i}():\n    return f{(i + 1) % 4}()\n"
             for i in range(4)}
    root = write(tmp_path / "par", files)
    serial = build_py_project(root, use_cache=False)
    parallel = build_py_project(root, use_cache=False, jobs=2)
    assert (serial.number_of_nodes(), serial.number_of_edges()) == (parallel.number_of_nodes(), parallel.number_of_edges())


def test_super_across_modules_follows_the_mro_of_every_subclass(tmp_path):
    """B.m's super().m() reaches C.m when D(B, C) is in the project (B, C, D in other modules)."""
    g = project(tmp_path, {
        "base.py": "class A:\n    def m(self):\n        return 'A'\n",
        "left.py": "from base import A\n\nclass B(A):\n    def m(self):\n        return super().m()\n",
        "right.py": "from base import A\n\nclass C(A):\n    def m(self):\n        return super().m()\n",
        "main.py": "from left import B\nfrom right import C\n\nclass D(B, C):\n    pass\n",
    })
    calls = calls_to(g, "B.m", "left.py")
    assert calls.get("C.m") == "candidate" and calls.get("A.m") == "candidate"
    assert g.graph["resolution"].get("super() calls widened across modules", 0) >= 1
