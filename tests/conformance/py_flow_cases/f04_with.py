"""with: return / break / continue / exception inside, nested, several items, suppressing manager."""
import contextlib

cm = contextlib.nullcontext


def with_basic(x):
    with cm(x) as v:
        y = v + 1
    return y


def with_return(x):
    with cm(x) as v:
        if v > 0:
            return "pos"
        y = v
    return y


def with_exception(x):
    with cm(x) as v:
        y = 10 // v
    return y


def with_try_inside(x):
    with cm(x) as v:
        try:
            y = 10 // v
        except ZeroDivisionError:
            y = 0
    return y


def with_nested(a, b):
    with cm(a) as p:
        with cm(b) as q:
            r = p + q
        s = r * 2
    return s


def with_break(xs):
    t = 0
    for x in xs:
        with cm(x) as v:
            if v < 0:
                break
            t += v
    return t


def with_continue(xs):
    t = 0
    for x in xs:
        with cm(x) as v:
            if v < 0:
                continue
        t += 1
    return t


def with_multi(a, b):
    with cm(a) as p, cm(b) as q:
        r = p * q
    return r


def with_suppress(x):
    y = 0
    with contextlib.suppress(ZeroDivisionError):
        y = 10 // x
    return y


def try_with_finally(x):
    try:
        with cm(x) as v:
            y = 10 // v
    except ZeroDivisionError:
        y = -1
    finally:
        z = 1
    return y + z


def with_suppress_loop(xs):
    total = 0
    for x in xs:
        with contextlib.suppress(ValueError):
            total += int(x)
    return total


CALLS = [
    ("with_suppress_loop", (["1", "a", "2"],)), ("with_suppress_loop", ([],)),
    ("with_basic", (1,)), ("with_basic", (None,)), ("with_basic", (5,)),
    ("with_return", (3,)), ("with_return", (-3,)),
    ("with_exception", (2,)), ("with_exception", (0,)),
    ("with_try_inside", (2,)), ("with_try_inside", ("a",)), ("with_try_inside", (0,)),
    ("with_nested", (1, 2)), ("with_nested", (1, None)), ("with_nested", (None, 1)), ("with_nested", (3, 4)),
    ("with_break", ([1, 2, -1, 4],)), ("with_break", ([None],)), ("with_break", ([1, 2],)), ("with_break", ([],)),
    ("with_continue", ([1, -2, 3],)), ("with_continue", ([],)),
    ("with_multi", (2, 3)), ("with_multi", (2, None)),
    ("with_suppress", (2,)), ("with_suppress", (0,)),
    ("try_with_finally", (2,)), ("try_with_finally", ("a",)), ("try_with_finally", (0,)),
]
