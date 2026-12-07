"""Run tools/conformance/check_py_cfg_bytecode.py (the cfg against CPython's bytecode, python-property-graph-spec.md
§17) on the flow cases and on a file of the constructs whose bytecode is the least regular."""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHECKER = REPO / "tools" / "conformance" / "check_py_cfg_bytecode.py"
CASES = REPO / "tests" / "conformance" / "py_flow_cases"

TRICKY = '''\
import contextlib


def f(xs, cm, d):
    """doc"""
    global G
    try:
        x = 1
        del x
    except* ValueError as eg:
        pass
    with cm as a, cm as b:
        return a
    if 0:
        unreachable()
    while True:
        if d:
            break
    for x in xs:
        match x:
            case [1, *_] | (2, _):
                continue
            case {"k": v, **rest} if (w := v):
                y = w
            case _:
                pass
    else:
        y = [z for z in xs if (q := z)]
    l = lambda m=lambda: 1: m
    g = (i for i in xs)
    return y


async def h(it, cm):
    async with cm:
        async for v in it:
            await v
    try:
        pass
    finally:
        return 1


class C[T](object):
    x: int = 1

    def m[U](self, a: U = 1) -> U:
        return a

type Alias[V] = list[V]
'''


def load_checker():
    spec = importlib.util.spec_from_file_location("check_py_cfg_bytecode", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cfg_matches_bytecode_on_the_flow_cases(capsys):
    files = [str(p) for p in sorted(CASES.glob("*.py"))]
    rc = load_checker().main([arg for f in files for arg in ("--file", f)])
    out = capsys.readouterr().out
    assert rc == 0, out


def test_cfg_matches_bytecode_on_tricky_constructs(tmp_path, capsys):
    path = tmp_path / "tricky.py"
    path.write_text(TRICKY, encoding="utf-8")
    rc = load_checker().main(["--file", str(path)])
    out = capsys.readouterr().out
    assert rc == 0, out
