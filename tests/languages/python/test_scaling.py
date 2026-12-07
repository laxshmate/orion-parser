"""Parse time grows linearly with the input (audit M6: it was quadratic in the number of statements / items,
because every reduction rescanned the whole list being built)."""
import time

import pytest

from orionparser.languages.python.parser import parse_detailed

SHAPES = {
    "statements": lambda n: "".join(f"x{i} = {i}\n" for i in range(n)),
    "dict items": lambda n: "d = {" + ", ".join(f"{i}: {i}" for i in range(n)) + "}\n",
    "call arguments": lambda n: "f(" + ", ".join(f"a{i}" for i in range(n)) + ")\n",
    "list elements": lambda n: "l = [" + ", ".join(str(i) for i in range(n)) + "]\n",
    "chained binary operators": lambda n: "y = " + " + ".join("a" for _ in range(n)) + "\n",
    "elif chain": lambda n: "if a == 0:\n    pass\n" + "".join(f"elif a == {i}:\n    pass\n" for i in range(1, n)),
}


def best_time(source, repeat=3):
    best = None
    for _ in range(repeat):
        started = time.perf_counter()
        outcome = parse_detailed(source)
        seconds = time.perf_counter() - started
        assert outcome.tree is not None and not outcome.errors
        best = seconds if best is None else min(best, seconds)
    return best


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_four_times_the_input_takes_about_four_times_as_long(shape):
    make = SHAPES[shape]
    parse_detailed("x = 1\n")                 # tables built
    small, large = best_time(make(2000)), best_time(make(8000))
    # linear: 4x (measured 3.9-4.3x); quadratic gave 16x. The threshold leaves room for a busy machine.
    assert large / small < 6.0, (shape, small, large)
