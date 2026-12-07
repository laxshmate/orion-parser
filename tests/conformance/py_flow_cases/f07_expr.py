"""comprehensions, closures, nested functions, recursion, lambdas, defaults, methods."""


def comprehensions(xs):
    a = [x * 2 for x in xs if x > 0]
    b = {x: x + 1 for x in xs}
    c = {x % 3 for x in xs}
    d = [[i + j for j in range(2)] for i in xs]
    e = sum(x for x in xs)
    return a, b, c, d, e


def closures(n):
    def add(k):
        return k + n
    total = 0
    for i in range(3):
        total += add(i)
    return total


def make_counter(start):
    count = start

    def inc():
        nonlocal count
        count += 1
        return count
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


def lambda_map(xs):
    f = lambda v: v * 2
    g = lambda v, f=f: f(v) + 1
    return [g(x) for x in xs], list(map(f, xs))


def default_and_kwargs(a, b=2, *args, c=3, **kw):
    r = a + b + c
    for v in args:
        r += v
    for k in kw:
        r += len(k)
    return r


class Acc:
    def __init__(self, start):
        self.v = start

    def add(self, n):
        if n < 0:
            raise ValueError("neg")
        self.v += n
        return self.v


def use_class(xs):
    a = Acc(0)
    for x in xs:
        try:
            a.add(x)
        except ValueError:
            pass
    return a.v


def walrus_comp(xs):
    y = None
    zs = [y for x in xs if (y := x * 2) > 2]
    return y, zs


CALLS = [
    ("comprehensions", ([1, -2, 3],)), ("comprehensions", ([],)),
    ("closures", (2,)), ("closures", (0,)),
    ("make_counter", (5,)),
    ("fact", (1,)), ("fact", (5,)), ("fact", (0,)),
    ("fib", (0,)), ("fib", (6,)),
    ("lambda_map", ([1, 2],)), ("lambda_map", ([],)),
    ("default_and_kwargs", (1,)), ("default_and_kwargs", (1, 2, 3, 4)),
    ("default_and_kwargs", (1,), {"c": 0, "zz": 1}),
    ("use_class", ([1, -1, 2],)), ("use_class", ([None],)), ("use_class", ([],)),
    ("walrus_comp", ([1, 2, 3],)), ("walrus_comp", ([],)),
]
