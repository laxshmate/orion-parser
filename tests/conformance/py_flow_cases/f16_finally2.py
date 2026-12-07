"""finally (2): return / break / continue crossing nested finally and with blocks, exceptions replaced in finally,
try inside finally, statements without code (docstring, global, nonlocal) in the flow."""
from _helpers import X, After, Ctx, Oops

STATE = 0


def nested_finally_return(x, log):
    """A return crosses two finally blocks."""
    try:
        try:
            return 10 // x
        finally:
            log.append("in")
    finally:
        log.append("out")


def break_through_with_finally(cs, log):
    for c in cs:
        try:
            with c as v:
                if v:
                    break
                log.append(v)
        finally:
            log.append("f")
    return log


def continue_through_finally_with(cs, log):
    for c in cs:
        with c as v:
            try:
                if v:
                    continue
                log.append(v + 0)
            finally:
                log.append("f")
    return log


def replace_in_finally(x, y):
    try:
        r = 10 // x
    finally:
        if y:
            raise ValueError(y)
    return r


def try_in_finally(x, y, log):
    try:
        r = 10 // x
    finally:
        try:
            log.append(10 // y)
        except ZeroDivisionError:
            log.append("y0")
    return r


def finally_loop_else(xs, log):
    try:
        for x in xs:
            if x:
                break
        else:
            log.append("none")
    finally:
        log.append("done")
    return log


def global_in_try(v):
    try:
        global STATE
        STATE = v + 0
    except TypeError:
        nonlocal_free = None
    return STATE * 1


def nonlocal_finally(x):
    total = 0

    def add(v):
        nonlocal total
        try:
            total += v
        finally:
            total *= 2
        return total * 1
    add(x)
    return add(x)


def return_in_try_with_else(x, d):
    try:
        y = 10 // x
    except ZeroDivisionError:
        return d
    else:
        return y + d
    finally:
        d = None


def finally_exit_raise(c, x):
    try:
        with c:
            r = 10 // x
    finally:
        r2 = x * 2
    return r, r2


def raise_in_finally_loop(xs, bad):
    out = []
    for x in xs:
        try:
            out.append(x + 0)
        finally:
            if x == bad:
                raise Oops("bad")
    return out


def docstring_only_flow(x):
    """Docstring: no code."""
    y = x + 1
    return y


def return_path_def(c, d):
    x = d
    try:
        if c:
            x = d + 1
            return x
    finally:
        log = [x]
    return x, log


def with_return_path_def(cm, c, d):
    x = d
    with cm:
        if c:
            x = d + 1
            return x
    return x


CALLS = [
    ("nested_finally_return", (2, [])), ("nested_finally_return", (0, [])), ("nested_finally_return", (2, None)),
    ("nested_finally_return", (0, None)),
    ("break_through_with_finally", ([Ctx("ok", 0), Ctx("ok", 1)], [])), ("break_through_with_finally", ([], [])),
    ("break_through_with_finally", (None, [])), ("break_through_with_finally", ([Ctx("enter")], [])),
    ("break_through_with_finally", ([Ctx("ok", X())], [])), ("break_through_with_finally", ([Ctx("exit", 1)], [])),
    ("break_through_with_finally", ([Ctx("ok", 0)], None)), ("break_through_with_finally", ([Ctx("swallow", X())], [])),
    ("break_through_with_finally", ([Ctx("exit", 0)], [])), ("break_through_with_finally", ([Ctx("ok", 1)], None)),
    ("continue_through_finally_with", ([Ctx("ok", 1), Ctx("ok", 0)], [])), ("continue_through_finally_with", ([], [])),
    ("continue_through_finally_with", (None, [])), ("continue_through_finally_with", ([Ctx("enter")], [])),
    ("continue_through_finally_with", ([Ctx("ok", X())], [])), ("continue_through_finally_with", ([Ctx("exit", 1)], [])),
    ("continue_through_finally_with", ([Ctx("ok", 0)], None)), ("continue_through_finally_with", ([Ctx("ok", "s")], [])),
    ("continue_through_finally_with", ([Ctx("swallow", "s")], [])), ("continue_through_finally_with", ([Ctx("ok", 1)], None)),
    ("continue_through_finally_with", ([Ctx("exit", 0)], [])), ("continue_through_finally_with", ([Ctx("swallow", 1)], None)),
    ("replace_in_finally", (2, 0)), ("replace_in_finally", (0, 0)), ("replace_in_finally", (2, 1)),
    ("replace_in_finally", (0, 1)), ("replace_in_finally", (2, X())), ("replace_in_finally", (0, X())),
    ("try_in_finally", (2, 2, [])), ("try_in_finally", (0, 2, [])), ("try_in_finally", (2, 0, [])),
    ("try_in_finally", (2, "a", [])), ("try_in_finally", (2, 0, None)), ("try_in_finally", (0, 0, [])),
    ("try_in_finally", (0, "a", [])),
    ("finally_loop_else", ([0, 1], [])), ("finally_loop_else", ([0], [])), ("finally_loop_else", (None, [])),
    ("finally_loop_else", ([X()], [])), ("finally_loop_else", ([0], None)), ("finally_loop_else", ([1], None)),
    ("global_in_try", (1,)), ("global_in_try", ("s",)), ("global_in_try", (X(add=ValueError),)),
    ("global_in_try", (X(add=X()),)), ("nonlocal_finally", (X(add=After(1, X(mul=After(1, X())))),)),
    ("nonlocal_finally", (X(add=After(1, X(mul=X(mul=1)))),)),
    ("nonlocal_finally", (1,)), ("nonlocal_finally", ("s",)), ("nonlocal_finally", (X(radd=X()),)),
    ("nonlocal_finally", (X(radd=X(mul=X())),)),
    ("return_in_try_with_else", (2, 1)), ("return_in_try_with_else", (0, 1)), ("return_in_try_with_else", (2, "d")),
    ("return_in_try_with_else", ("a", 1)),
    ("finally_exit_raise", (Ctx("ok"), 2)), ("finally_exit_raise", (Ctx("ok"), 0)), ("finally_exit_raise", (Ctx("exit"), 2)),
    ("finally_exit_raise", (Ctx("swallow"), 0)), ("finally_exit_raise", (Ctx("enter"), 2)), ("finally_exit_raise", (Ctx("ok"), X(rfloordiv=1))),
    ("finally_exit_raise", (Ctx("exit"), X(rfloordiv=1))), ("finally_exit_raise", (Ctx("swallow"), X())),
    ("raise_in_finally_loop", ([1, 2], 9)), ("raise_in_finally_loop", ([1, 2], 2)), ("raise_in_finally_loop", ([], 9)),
    ("raise_in_finally_loop", (None, 9)), ("raise_in_finally_loop", (["a"], 9)), ("raise_in_finally_loop", ([1], X())),
    ("raise_in_finally_loop", (["a"], X())),
    ("docstring_only_flow", (1,)), ("docstring_only_flow", ("s",)),
    ("return_path_def", (1, 1)), ("return_path_def", (0, 1)), ("return_path_def", (X(), 1)),
    ("return_path_def", (1, "s")),
    ("with_return_path_def", (Ctx("ok"), 1, 1)), ("with_return_path_def", (Ctx("ok"), 0, 1)),
    ("with_return_path_def", (Ctx("enter"), 1, 1)), ("with_return_path_def", (Ctx("exit"), 1, 1)),
    ("with_return_path_def", (Ctx("ok"), X(), 1)), ("with_return_path_def", (Ctx("swallow"), X(), 1)),
    ("with_return_path_def", (Ctx("ok"), 1, "s")), ("with_return_path_def", (Ctx("swallow"), 1, "s")),
    ("with_return_path_def", (Ctx("exit"), 0, 1)),
]
