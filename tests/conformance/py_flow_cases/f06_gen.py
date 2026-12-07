"""generators: yield, send, throw, close, yield from, return, consumed by the caller, try/finally in a generator.

(close() of a generator suspended at a yield outside any try / with does not run the frame in CPython 3.12+: the
generator is marked finished; throw() reaches the yield's exception edge.)"""
from _helpers import X, Oops


def gen_simple(n, step):
    i = 0
    while i < n:
        yield i
        i += step


def gen_send(items, acc):
    for it in items:
        x = yield acc
        acc += it
    return acc


def gen_yield_from(a, b, step):
    yield from a
    r = yield from gen_simple(b, step)
    yield r


def gen_return(n, k):
    if n < 0:
        return
    yield n
    yield n * k


def gen_consume(n, lim, total):
    for v in gen_simple(n, 1):
        if v > lim:
            break
        total += v
    return total


def gen_try(xs, d):
    try:
        for x in xs:
            yield 10 // x
    except ZeroDivisionError:
        yield d
    finally:
        yield "end"


def gen_expr_consume(xs, k, s):
    g = (i * k for i in xs)
    for v in g:
        s += v
    return s


def drive(gen, args, sends, how):
    g = gen(*args)
    v = next(g)
    for s in sends:
        v = g.send(s)
    if how == "close":
        g.close()
    elif how == "throw":
        v = g.throw(Oops("thrown"))
    return v


CALLS = [
    ("gen_simple", (0, 1)), ("gen_simple", (3, 1)), ("gen_simple", (X(), 1)), ("gen_simple", (3, "a")),
    ("drive", (gen_simple, (3, 1), [], "close")),
    ("gen_send", ([1, 2], 0)), ("gen_send", ([], 0)), ("gen_send", (None, 0)), ("gen_send", ([1], "a")),
    ("drive", (gen_send, ([1, 2], 0), [5], "close")), ("drive", (gen_send, ([1, 2], 0), [5, 6], "x")),
    ("gen_yield_from", ([1, 2], 2, 1)), ("gen_yield_from", ([], 0, 1)), ("gen_yield_from", (None, 0, 1)),
    ("gen_yield_from", ([], X(), 1)), ("gen_yield_from", ([], 1, 1)), ("drive", (gen_yield_from, ([], 1, 1), [None], "close")),
    ("gen_return", (-1, 2)), ("gen_return", (4, 2)), ("gen_return", (X(), 2)), ("gen_return", (4, None)),
    ("drive", (gen_return, (4, 2), [], "close")), ("drive", (gen_return, (4, 2), [None], "throw")),
    ("gen_consume", (3, 3, 0)), ("gen_consume", (9, 3, 0)), ("gen_consume", (0, 3, 0)), ("gen_consume", ("a", 3, 0)),
    ("gen_consume", (2, X(), 0)), ("gen_consume", (2, 3, "t")),
    ("gen_try", ([1, 2], -1)), ("gen_try", ([1, 0, 2], -1)), ("gen_try", (None, -1)), ("gen_try", (["a"], -1)),
    ("drive", (gen_try, ([0], -1), [], "close")), ("drive", (gen_try, ([1], -1), [], "throw")),
    ("drive", (gen_try, ([0], -1), [None], "throw")), ("drive", (gen_try, ([1], -1), [None], "throw")),
    ("gen_expr_consume", ([1, 2], 2, 0)), ("gen_expr_consume", ([], 2, 0)), ("gen_expr_consume", (None, 2, 0)),
    ("gen_expr_consume", ([X()], 2, 0)), ("gen_expr_consume", (["a"], 2, 0)),
    ("drive", (None, (), [], "close")), ("drive", (gen_return, (-1, 2), [], "close")),
    ("drive", (gen_simple, (3, 1), None, "close")), ("drive", (gen_simple, (3, 1), [], X())),
    ("drive", (gen_simple, (3, 1), [], X(eq={"close": False}))), ("drive", (gen_simple, (3, 1), [], "throw")),
    ("drive", (gen_simple, (3, 1), [None], "keep")), ("drive", (gen_send, ([1, 2], 0), [5], "throw")),
    ("drive", (gen_yield_from, ([], 1, 1), [None], "throw")), ("drive", (gen_return, (4, 2), [], "throw")),
]
