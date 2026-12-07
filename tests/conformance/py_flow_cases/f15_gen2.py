"""generators (2): send / throw / close into try / finally, yield from delegation, a generator's return value,
yield as an expression, generators consumed by for / next / list."""
from _helpers import X, Oops


def gen_finally(n, log):
    try:
        for i in range(n):
            yield i
    finally:
        log.append("closed")


def gen_catch(d):
    while True:
        try:
            v = yield d
        except Oops:
            d = -1
        else:
            d = v + 0


def gen_ret(a, b):
    yield a
    return a + b


def gen_delegate(a, b):
    r = yield from gen_ret(a, b)
    yield r * 2


def gen_expr_yield(xs, k):
    for x in xs:
        got = yield x * k
        if got is not None:
            k = got


def take(gen, args, n, out):
    g = gen(*args)
    for v in g:
        out.append(v)
        if len(out) >= n:
            break
    return out


def drive2(gen, args, sends, final):
    g = gen(*args)
    first = next(g)
    out = [first]
    for s in sends:
        if s == "throw":
            out.append(g.throw(Oops("t")))
        else:
            out.append(g.send(s))
    if final == "close":
        g.close()
    return out


def gen_with(cm, n):
    with cm:
        for i in range(n):
            yield i


def gen_nested_try(xs, d):
    for x in xs:
        try:
            yield 10 // x
        except ZeroDivisionError:
            yield d
        finally:
            d += 1


def list_gen(gen, args):
    r = list(gen(*args))
    return r


def gen_empty_return(flag):
    if flag:
        return
    yield flag


def next_default(gen, args, d):
    g = gen(*args)
    v = next(g, d)
    w = next(g, d)
    return v, w


CALLS = [
    ("gen_finally", (2, [])), ("gen_finally", ("n", [])), ("gen_finally", (2, None)), ("gen_finally", (0, None)),
    ("drive2", (gen_finally, (3, []), [None], "close")), ("drive2", (gen_finally, (3, []), ["throw"], "")),
    ("drive2", (gen_catch, (0,), [1, "throw", 2], "close")), ("drive2", (gen_catch, (0,), ["s"], "")),
    ("drive2", (gen_catch, (X(),), [], "close")),
    ("gen_ret", (1, 2)), ("gen_ret", (1, "b")), ("drive2", (gen_ret, (1, 2), ["throw"], "")),
    ("gen_delegate", (1, 2)), ("gen_delegate", (1, "b")), ("gen_delegate", (1, X(radd=X()))),
    ("drive2", (gen_delegate, (1, 2), ["throw"], "")), ("drive2", (gen_delegate, (1, 2), [None, "throw"], "")),
    ("gen_expr_yield", ([1, 2], 2)), ("gen_expr_yield", (None, 2)), ("gen_expr_yield", ([1], None)),
    ("drive2", (gen_expr_yield, ([1, 2, 3], 2), [3, None], "close")), ("drive2", (gen_expr_yield, ([1], 2), ["throw"], "")),
    ("drive2", (gen_expr_yield, ([1, 2], 2), [X()], "")),
    ("take", (gen_finally, (5, []), 2, [])), ("take", (gen_finally, (1, []), 5, [])), ("take", (None, (), 1, [])),
    ("take", (gen_finally, (2, []), 1, None)), ("take", (gen_finally, (2, []), X(), [])), ("take", (gen_ret, (1, "b"), 9, [])),
    ("drive2", (None, (), [], "")), ("drive2", (gen_empty_return, (1,), [], "")), ("drive2", (gen_ret, (1, 2), None, "")),
    ("drive2", (gen_ret, (1, 2), [X()], "")), ("drive2", (gen_ret, (1, 2), [], X())), ("drive2", (gen_ret, (1, 2), [], "close")),
    ("gen_with", (__import__("contextlib").nullcontext(), 2)), ("gen_with", (None, 2)),
    ("gen_with", (__import__("contextlib").nullcontext(), "n")),
    ("drive2", (gen_with, (__import__("contextlib").nullcontext(), 3), ["throw"], "")),
    ("drive2", (gen_with, (__import__("contextlib").suppress(Oops), 3), ["throw"], "")),
    ("drive2", (gen_with, (__import__("contextlib").nullcontext(), 3), [None], "close")),
    ("gen_nested_try", ([1, 0, 2], 5)), ("gen_nested_try", ([], 5)), ("gen_nested_try", (None, 5)),
    ("gen_nested_try", (["a"], 5)), ("gen_nested_try", ([1], "s")), ("gen_nested_try", ([0], "s")),
    ("drive2", (gen_nested_try, ([1, 1], 5), ["throw"], "")), ("drive2", (gen_nested_try, ([0, 1], 5), ["throw"], "")),
    ("list_gen", (gen_ret, (1, 2))), ("list_gen", (None, ())),
    ("gen_empty_return", (1,)), ("gen_empty_return", (0,)), ("gen_empty_return", (X(),)),
    ("drive2", (gen_empty_return, (0,), ["throw"], "")),
    ("next_default", (gen_ret, (1, 2), 0)), ("next_default", (gen_finally, ("n", []), 0)),
    ("drive2", (gen_ret, (1, 2), [], "")), ("drive2", (gen_finally, (3, None), [], "close")), ("next_default", (None, (), 0)), ("next_default", (gen_ret, (1, "b"), 0)),
]
