"""comprehensions, closures, nested functions, recursion, lambdas, defaults, methods."""
from _helpers import X, After


def comprehensions(xs, k):
    a = [x * k for x in xs if x > 0]
    b = {x: x + k for x in xs}
    c = {x % 3 for x in xs}
    d = [[i + j for j in range(2)] for i in xs]
    e = sum(x * k for x in xs)
    return a, b, c, d, e


def closures(n, m):
    def add(k):
        return k + n
    total = 0
    for i in range(m):
        total += add(i)
    return total


def make_counter(start, d):
    count = start

    def inc():
        nonlocal count
        count += d
        return count * 1
    inc()
    return inc()


def fact(n):
    if n <= 1:
        return 1
    r = n * fact(n - 1)
    return r


def fib(n):
    if n < 2:
        return n
    a = fib(n - 1)
    b = fib(n - 2)
    return a + b


def lambda_map(xs, k):
    f = lambda v: v * k
    g = lambda v, f=f: f(v) + 1
    return [g(x) for x in xs], list(map(f, xs))


def default_and_kwargs(a, b=2, *args, c=3, **kw):
    r = a + b + c
    for v in sorted(args):
        r += v
    for k in sorted(kw, key=kw.get):
        r += kw[k]
    return r


class Acc:
    def __init__(self, start):
        self.v = start + 0

    def add(self, n):
        if n < 0:
            raise ValueError("neg")
        self.v += n
        return self.v * 1


def use_class(xs, start):
    a = Acc(start)
    for x in xs:
        try:
            a.add(x)
        except ValueError:
            pass
    return a.v + 0


def walrus_comp(xs, k):
    y = None
    zs = [y for x in xs if (y := x * k) > 2]
    return y, zs


CALLS = [
    ("comprehensions", ([1, -2, 3], 2)), ("comprehensions", ([], 2)), ("comprehensions", (None, 2)),
    ("comprehensions", ([1], None)), ("comprehensions", ([-1], None)), ("comprehensions", ([X(gt=False, add=1, hash=1)], 1)),
    ("comprehensions", ([X(gt=False, add=1, hash=1, mod=1)], 1)),
    ("comprehensions", ([X(gt=False, add=X(eq=True, hash=2), hash=1, mod=1)], 1)),
    ("comprehensions", ([X(gt=False, add={1: 1}, hash=1, mod=1)], 1)),
    ("comprehensions", ([X(gt=False, add={1: 1, 0: 0}, hash=1, mod=1)], 1)),
    ("closures", (2, 3)), ("closures", (0, 0)), ("closures", ("a", 1)), ("closures", (2, "m")),
    ("closures", (X(radd=X()), 1)),
    ("make_counter", (5, 1)), ("make_counter", ("s", 1)), ("make_counter", (X(add=X()), 1)),
    ("make_counter", (5, X(add=After(1, 7)))),
    ("fact", (1,)), ("fact", (5,)), ("fact", (0,)), ("fact", (X(),)), ("fact", (X(le=False, sub=1, mul=X()),)),
    ("fact", (X(le=False, sub=X()),)),
    ("fib", (0,)), ("fib", (6,)), ("fib", (X(),)), ("fib", (X(lt=False, sub=X()),)),
    ("fib", (X(lt=False, sub={1: 1, 2: X()}),)), ("fib", (X(lt=False, sub={1: X(lt=True), 2: 0}),)),
    ("lambda_map", ([1, 2], 2)), ("lambda_map", ([], 2)), ("lambda_map", ([1], None)), ("lambda_map", (None, 2)),
    ("default_and_kwargs", (1,)), ("default_and_kwargs", (1, 2, 3, 4)),
    ("default_and_kwargs", (1,), {"c": 0, "zz": 1}), ("default_and_kwargs", ("a",)),
    ("default_and_kwargs", (1, 2, 3, "x")), ("default_and_kwargs", (1, 2, "x")),
    ("default_and_kwargs", (1,), {"zz": 1, "y": "s"}), ("default_and_kwargs", (1,), {"zz": "s"}),
    ("default_and_kwargs", (1, 2, 3), {"zz": 4}), ("default_and_kwargs", (1,), {"p": 1, "q": 2}),
    ("use_class", ([1, -1, 2], 0)), ("use_class", ([None], 0)), ("use_class", ([], 0)), ("use_class", (None, 0)),
    ("use_class", ([], "s")), ("use_class", ([], X(add=X()))), ("use_class", ([X(lt=False)], 0)),
    ("use_class", ([1], X(add=X(add=X())))),
    ("walrus_comp", ([1, 2, 3], 2)), ("walrus_comp", ([], 2)), ("walrus_comp", (None, 2)),
    ("walrus_comp", ([1], "s")),
]
