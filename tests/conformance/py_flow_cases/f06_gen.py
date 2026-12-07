"""generators: yield, send, yield from, return, consumed by the caller, try/finally in a generator."""


def gen_simple(n):
    i = 0
    while i < n:
        yield i
        i += 1


def gen_send(items):
    acc = 0
    for it in items:
        x = yield acc
        acc += it
    return acc


def gen_yield_from(a, b):
    yield from a
    r = yield from gen_simple(b)
    yield r


def gen_return(n):
    if n < 0:
        return
    yield n
    yield n * 2


def gen_consume(n):
    total = 0
    for v in gen_simple(n):
        if v > 3:
            break
        total += v
    return total


def gen_try(xs):
    try:
        for x in xs:
            yield 10 // x
    except ZeroDivisionError:
        yield -1
    finally:
        yield "end"


def gen_expr_consume(n):
    g = (i * i for i in range(n))
    s = 0
    for v in g:
        s += v
    return s


CALLS = [
    ("gen_simple", (0,)), ("gen_simple", (3,)),
    ("gen_send", ([1, 2],)), ("gen_send", ([],)),
    ("gen_yield_from", ([1, 2], 2)), ("gen_yield_from", ([], 0)),
    ("gen_return", (-1,)), ("gen_return", (4,)),
    ("gen_consume", (3,)), ("gen_consume", (9,)), ("gen_consume", (0,)),
    ("gen_try", ([1, 2],)), ("gen_try", ([1, 0, 2],)),
    ("gen_expr_consume", (4,)), ("gen_expr_consume", (0,)),
]
