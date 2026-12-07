"""with: return / break / continue / exception inside, nested, several items, a manager that swallows (suppress),
__enter__ / __exit__ that fail."""
import contextlib

from _helpers import Ctx, X


def with_basic(c, d):
    with c as v:
        y = v + d
    return y


def with_return(c, d):
    with c as v:
        if v > d:
            return "pos"
        y = v - d
    return y


def with_exception(c, d):
    y = d
    with c as v:
        y = 10 // v
    return y


def with_try_inside(c, d):
    with c as v:
        try:
            y = 10 // v
        except ZeroDivisionError:
            y = d + 1
    return y


def with_nested(a, b, d):
    with a as p:
        with b as q:
            r = p + q
        s = r * d
    return s


def with_break(cs, t):
    for c in cs:
        with c as v:
            if v < 0:
                break
            t += v
    return t


def with_continue(cs, t):
    for c in cs:
        with c as v:
            if v < 0:
                continue
        t += v
    return t


def with_multi(a, b, d):
    with a as p, b as q:
        r = p * q
    s = r + d
    return s


def with_suppress(x, d):
    y = d
    with contextlib.suppress(ZeroDivisionError):
        y = 10 // x
    return y


def try_with_finally(c, z):
    try:
        with c as v:
            y = 10 // v
    except ZeroDivisionError:
        y = -1
    finally:
        w = z + 1
    return y + w


def with_suppress_loop(xs, total):
    for x in xs:
        with contextlib.suppress(ValueError):
            total += int(x)
    return total


def with_swallow_return(c, d):
    with c as v:
        if v:
            return v + d
        y = d - 1
    return d


CALLS = [
    ("with_basic", (Ctx("ok", 1), 1)), ("with_basic", (Ctx("ok", None), 1)), ("with_basic", (Ctx("enter"), 1)),
    ("with_basic", (Ctx("exit", 1), 1)), ("with_basic", (Ctx("swallow", None), 1)), ("with_basic", (None, 1)),
    ("with_return", (Ctx("ok", 3), 0)), ("with_return", (Ctx("ok", -3), 0)), ("with_return", (Ctx("exit", 3), 0)),
    ("with_return", (Ctx("exit", -3), 0)), ("with_return", (Ctx("ok", X()), 0)),
    ("with_return", (Ctx("swallow", X()), 0)), ("with_return", (Ctx("ok", X(gt=False)), 0)),
    ("with_return", (Ctx("enter"), 0)), ("with_return", (Ctx("swallow", X(gt=False)), 0)),
    ("with_exception", (Ctx("ok", 2), 7)), ("with_exception", (Ctx("ok", 0), 7)), ("with_exception", (Ctx("swallow", 0), 7)),
    ("with_exception", (Ctx("enter"), 7)), ("with_exception", (Ctx("exit", 2), 7)),
    ("with_try_inside", (Ctx("ok", 2), 1)), ("with_try_inside", (Ctx("ok", "a"), 1)),
    ("with_try_inside", (Ctx("ok", 0), 1)), ("with_try_inside", (Ctx("ok", 0), "d")),
    ("with_try_inside", (Ctx("swallow", 0), "d")), ("with_try_inside", (Ctx("enter"), 1)),
    ("with_try_inside", (Ctx("exit", 2), 1)), ("with_try_inside", (Ctx("swallow", "a"), 1)),
    ("with_nested", (Ctx("ok", 1), Ctx("ok", 2), 2)), ("with_nested", (Ctx("ok", 1), Ctx("ok", None), 2)),
    ("with_nested", (Ctx("enter"), Ctx("ok", 1), 2)), ("with_nested", (Ctx("ok", 1), Ctx("enter"), 2)),
    ("with_nested", (Ctx("ok", 1), Ctx("exit", 2), 2)), ("with_nested", (Ctx("exit", 1), Ctx("ok", 2), 2)),
    ("with_nested", (Ctx("ok", 1), Ctx("ok", 2), None)), ("with_nested", (Ctx("swallow", 1), Ctx("ok", None), 2)),
    ("with_nested", (Ctx("ok", 1), Ctx("swallow", None), 2)), ("with_nested", (Ctx("swallow", 1), Ctx("ok", 2), None)),
    ("with_break", ([Ctx("ok", 1), Ctx("ok", -1), Ctx("ok", 4)], 0)), ("with_break", ([Ctx("ok", None)], 0)),
    ("with_break", ([Ctx("ok", 1)], 0)), ("with_break", ([], 0)), ("with_break", (None, 0)),
    ("with_break", ([Ctx("enter")], 0)), ("with_break", ([Ctx("exit", -1)], 0)), ("with_break", ([Ctx("exit", 1)], 0)),
    ("with_break", ([Ctx("swallow", None), Ctx("ok", 2)], 0)), ("with_break", ([Ctx("ok", 1)], "t")),
    ("with_break", ([Ctx("swallow", 1)], "t")), ("with_break", ([Ctx("ok", 1), Ctx("ok", 2)], 0)),
    ("with_continue", ([Ctx("ok", 1), Ctx("ok", -2), Ctx("ok", 3)], 0)), ("with_continue", ([], 0)),
    ("with_continue", (None, 0)), ("with_continue", ([Ctx("enter")], 0)), ("with_continue", ([Ctx("exit", -1)], 0)),
    ("with_continue", ([Ctx("swallow", None), Ctx("ok", 2)], 0)), ("with_continue", ([Ctx("ok", 1)], "t")),
    ("with_continue", ([Ctx("ok", None)], 0)), ("with_continue", ([Ctx("exit", 1)], 0)),
    ("with_multi", (Ctx("ok", 2), Ctx("ok", 3), 1)), ("with_multi", (Ctx("ok", 2), Ctx("ok", None), 1)),
    ("with_multi", (Ctx("enter"), Ctx("ok", 3), 1)), ("with_multi", (Ctx("ok", 2), Ctx("enter"), 1)),
    ("with_multi", (Ctx("ok", 2), Ctx("exit", 3), 1)), ("with_multi", (Ctx("exit", 2), Ctx("ok", 3), 1)),
    ("with_multi", (Ctx("ok", 2), Ctx("swallow", None), "d")), ("with_multi", (Ctx("swallow", 2), Ctx("ok", None), 1)),
    ("with_multi", (Ctx("ok", 2), Ctx("ok", 3), "d")), ("with_multi", (Ctx("swallow", 2), Ctx("enter"), 1)),
    ("with_suppress", (2, 0)), ("with_suppress", (0, 5)), ("with_suppress", ("a", 0)),
    ("try_with_finally", (Ctx("ok", 2), 1)), ("try_with_finally", (Ctx("ok", "a"), 1)),
    ("try_with_finally", (Ctx("ok", 0), 1)), ("try_with_finally", (Ctx("ok", 2), "z")),
    ("try_with_finally", (Ctx("swallow", 0), 1)), ("try_with_finally", (Ctx("enter"), 1)),
    ("try_with_finally", (Ctx("exit", 2), 1)), ("try_with_finally", (Ctx("ok", 0), "z")),
    ("try_with_finally", (Ctx("ok", "a"), "z")),
    ("with_suppress_loop", (["1", "a", "2"], 0)), ("with_suppress_loop", ([], 0)), ("with_suppress_loop", (None, 0)),
    ("with_suppress_loop", ([None], 0)), ("with_suppress_loop", (["1"], "t")),
    ("with_swallow_return", (Ctx("ok", 1), 1)), ("with_swallow_return", (Ctx("ok", 0), 1)),
    ("with_swallow_return", (Ctx("swallow", X()), 1)), ("with_swallow_return", (Ctx("swallow", 1), "d")),
    ("with_swallow_return", (Ctx("exit", 1), 1)), ("with_swallow_return", (Ctx("enter"), 1)),
    ("with_swallow_return", (Ctx("ok", 0), "d")), ("with_swallow_return", (Ctx("swallow", 0), "d")),
]
