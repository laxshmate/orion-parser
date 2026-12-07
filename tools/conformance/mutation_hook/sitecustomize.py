"""Applies the mutation named by ORION_MUTATION at interpreter start (check_c_mutations.py).

This folder is put on PYTHONPATH only by check_c_mutations.py, so that the mutation is active in every
process a check starts (multiprocessing workers, subprocesses of tests) and nowhere else.
"""
import os
import sys

if os.environ.get("ORION_MUTATION"):
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(_here, "..", "..", "..", "src"))
    sys.path.insert(0, os.path.join(_here, ".."))
    import check_c_mutations

    check_c_mutations.apply(os.environ["ORION_MUTATION"])
