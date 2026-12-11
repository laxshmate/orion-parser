"""Applies the mutation named by ORION_MUTATION at interpreter start (check_c_mutations.py).

This folder is put on PYTHONPATH only by check_c_mutations.py, so that the mutation is active in every
process a check starts (multiprocessing workers, subprocesses of tests) and nowhere else.  Every function
the mutation replaces is wrapped with a counter; at exit the number of calls is appended to
ORION_MUTATION_LOG (the harness adds them up: 0 means the patch never ran in that check).  A mutation that
cannot be applied writes UNKNOWN / HOOK-ERROR there instead of passing for a detection.
"""
import atexit
import importlib
import os
import sys

_COUNT = [0]


def _record(text):
    log = os.environ.get("ORION_MUTATION_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as stream:
            stream.write(text + "\n")


def _targets():
    """(owner, attribute name, value) of every attribute of the modules and classes a mutation may patch."""
    out = []
    for name, module in list(sys.modules.items()):
        if module is None or not (name.startswith("orionparser") or name.startswith("check_c_")
                                  or name in ("c_clang_oracle", "c_gnu_pp_oracle", "c_libclang_oracle")):
            continue
        for attr, value in list(vars(module).items()):
            out.append((module, attr, value))
            if isinstance(value, type) and getattr(value, "__module__", "") == name:
                for cattr, cvalue in list(vars(value).items()):
                    out.append((value, cattr, cvalue))
    return out


def _counted(function):
    if isinstance(function, staticmethod):
        inner = function.__func__

        def wrapper(*args, **kwargs):
            _hit()
            return inner(*args, **kwargs)
        return staticmethod(wrapper)

    def wrapper(*args, **kwargs):
        _hit()
        return function(*args, **kwargs)
    return wrapper


def _hit():
    # the first call is written at once: multiprocessing workers end without running atexit handlers
    if _COUNT[0] == 0:
        _record("1")
    _COUNT[0] += 1


if os.environ.get("ORION_MUTATION"):
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(_here, "..", "..", "..", "src"))
    sys.path.insert(0, os.path.join(_here, ".."))
    try:
        for _module in ("orionparser.graph.c_builder", "orionparser.graph.c_constant_builtins", "orionparser.graph.c_float", "orionparser.graph.project", "orionparser.graph.cache",
                        "orionparser.graph.variants", "orionparser.languages.c.recorded",
                        "orionparser.languages.c.source_map", "orionparser.languages.c.cpp.preprocessor",
                        "orionparser.languages.c.cpp.output", "orionparser.languages.c.cpp.expr",
                        "orionparser.languages.c.cpp.clang_lex", "orionparser.languages.c.lexer",
                        "orionparser.languages.c.cpp.target", "check_c_graph", "c_clang_oracle",
                        "c_gnu_pp_oracle", "c_libclang_oracle"):
            importlib.import_module(_module)
        before = {(id(owner), attr): value for owner, attr, value in _targets()}
        import check_c_mutations
        check_c_mutations.apply(os.environ["ORION_MUTATION"])
        for owner, attr, value in _targets():
            if before.get((id(owner), attr), value) is not value and (callable(value) or isinstance(value, staticmethod)):
                setattr(owner, attr, _counted(value))
        atexit.register(lambda: _COUNT[0] > 1 and _record(str(_COUNT[0] - 1)))
    except SystemExit:
        _record("UNKNOWN")
        raise
    except Exception as error:      # the mutation could not be applied
        _record("HOOK-ERROR")
        print(f"mutation hook: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(97)
