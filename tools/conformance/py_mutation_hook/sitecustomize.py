"""Applies the mutation named by ORION_PY_MUTATION at interpreter start (check_py_mutations.py).

This folder is put on PYTHONPATH only by check_py_mutations.py, so that the mutation is active in every
process a check starts (multiprocessing workers, subprocesses of tests) and nowhere else.  Every function
the mutation replaces is wrapped with a counter; at exit the number of calls is appended to
ORION_PY_MUTATION_LOG (the harness adds them up: 0 means the patch never ran in that check).  A mutation
that cannot be applied writes UNKNOWN / HOOK-ERROR there instead of passing for a detection.
"""
import atexit
import importlib
import os
import sys

_COUNT = [0]
MODULES = ("orionparser.languages.python.tokenizer", "orionparser.languages.python.adapter",
           "orionparser.languages.python.grammar", "orionparser.languages.python.parser",
           "orionparser.languages.python.lexer", "orionparser.languages.python.positions",
           "orionparser.languages.python.pipeline", "orionparser.languages.python.semantic",
           "orionparser.graph.py_dynamic", "orionparser.graph.py_builder", "orionparser.graph.py_project")
# CPython's syntax errors (python-property-graph-spec.md §16): the PEG port and the later stages
MODULES += ("orionparser.languages.python.syntax_errors.lexer", "orionparser.languages.python.syntax_errors.runtime",
            "orionparser.languages.python.syntax_errors.generated_parser",
            "orionparser.languages.python.compile_stage", "orionparser.languages.python.verdict",
            "orionparser.languages.python.to_cpython_ast")
# the cfg / dfg of a scope (python-property-graph-spec.md §17)
MODULES += ("orionparser.graph.py_flow",)
# the lists of what a file defines (python-property-graph-spec.md §18)
MODULES += ("orionparser.graph.py_lists",)


def _record(text):
    log = os.environ.get("ORION_PY_MUTATION_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as stream:
            stream.write(text + "\n")


def _targets():
    out = []
    for name, module in list(sys.modules.items()):
        if module is None or not name.startswith("orionparser"):
            continue
        for attr, value in list(vars(module).items()):
            out.append((module, attr, value))
            if isinstance(value, type) and getattr(value, "__module__", "") == name:
                for cattr, cvalue in list(vars(value).items()):
                    out.append((value, cattr, cvalue))
    return out


def _counted(function):
    def wrapper(*args, **kwargs):
        _COUNT[0] += 1
        if _COUNT[0] == 1:
            # multiprocessing workers leave with os._exit (no atexit): say "ran" at the first call
            _record("1")
        return function(*args, **kwargs)
    wrapper.__wrapped__ = function
    return wrapper


if os.environ.get("ORION_PY_MUTATION"):
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(_here, "..", "..", "..", "src"))
    sys.path.insert(0, os.path.join(_here, ".."))
    try:
        for _module in MODULES:
            importlib.import_module(_module)
        before = {(id(owner), attr): value for owner, attr, value in _targets()}
        import check_py_mutations
        check_py_mutations.apply(os.environ["ORION_PY_MUTATION"])
        for owner, attr, value in _targets():
            if before.get((id(owner), attr), value) is not value and callable(value) and not isinstance(value, type):
                setattr(owner, attr, _counted(value))
        atexit.register(lambda: _record(str(max(0, _COUNT[0] - 1))))
    except SystemExit:
        _record("UNKNOWN")
        raise
    except Exception as error:      # the mutation could not be applied
        _record("HOOK-ERROR")
        print(f"mutation hook: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(97)
