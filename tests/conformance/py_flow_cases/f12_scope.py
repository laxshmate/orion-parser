"""scopes: global / nonlocal, closures, recursion, decorators, class bodies with methods, lambdas, defaults."""
from _helpers import X

COUNTER = 0


def bump(d):
    global COUNTER
    COUNTER += d
    return COUNTER * d


def set_global(v):
    global LAST
    LAST = v + 0
    return v


def outer(a, b):
    def inner(c):
        nonlocal a
        a += c
        return a * 1
    first = inner(b)
    second = inner(b)
    return first, second


def deco(f):
    def wrapper(x):
        r = f(x)
        return r + 1
    return wrapper


@deco
def decorated(x):
    return x * 2


def recurse(n, d):
    if n <= 0:
        return d
    return recurse(n - 1, d) + 1


def mutual_even(n):
    if n == 0:
        return True
    return mutual_odd(n - 1)


def mutual_odd(n):
    if n == 0:
        return False
    return mutual_even(n - 1)


class Shape:
    sides = 0

    def __init__(self, size):
        self.size = size + 0

    def area(self, k):
        if self.sides < k:
            return 0
        return self.size * k

    def scaled(self, f):
        s = Shape(self.size * f)
        return s


class Square(Shape):
    sides = 4

    def area(self, k):
        base = super().area(k)
        return base * self.size


def use_shapes(size, k, f):
    sq = Square(size)
    a = sq.area(k)
    b = sq.scaled(f).area(k)
    return a, b


def default_eval(x, items=None):
    if items is None:
        items = []
    items.append(x + 0)
    return items


def closure_loop(xs, k, fs):
    for x in xs:
        def mul(y, x=x):
            return x * y * k
        fs.append(mul)
    return [f(2) for f in fs]


CALLS = [
    ("bump", (1,)), ("bump", ("s",)), ("bump", (X(add=5),)), ("deco", (len,)),
    ("set_global", (1,)), ("set_global", ("s",)),
    ("outer", (1, 2)), ("outer", ("a", 2)), ("outer", (1, X(radd=X(), add=X()))), ("outer", (X(add=X()), 1)),
    ("outer", (X(add=X(add=X(mul=1))), 1)), ("outer", (1, "s")), ("outer", (1, X(add=X(mul=1)))),
    ("decorated", (2,)), ("decorated", ("s",)), ("decorated", (None,)),
    ("recurse", (2, 0)), ("recurse", (0, 5)), ("recurse", (X(), 0)), ("recurse", (1, "d")),
    ("recurse", (X(le=False, sub=X()), 0)),
    ("mutual_even", (4,)), ("mutual_even", (3,)), ("mutual_even", (X(),)), ("mutual_even", (X(eq=False),)),
    ("mutual_odd", (X(),)), ("mutual_odd", (X(eq=False),)), ("mutual_odd", (0,)),
    ("use_shapes", (2, 3, 2)), ("use_shapes", ("s", 3, 2)), ("use_shapes", (2, None, 2)),
    ("use_shapes", (2, 3, None)), ("use_shapes", (X(add=X(mul=X())), 3, 2)),
    ("use_shapes", (X(add=X(mul=X(mul=X()))), 3, 2)), ("use_shapes", (X(add=X()), 3, 2)),
    ("default_eval", (1,)), ("default_eval", (1, [])), ("default_eval", ("s",)), ("default_eval", (1, None)),
    ("default_eval", (1, X(append=X()))), ("default_eval", (1, X(eq=False))),
    ("closure_loop", ([1, 2], 3, [])), ("closure_loop", ([], 3, [])), ("closure_loop", (None, 3, [])),
    ("closure_loop", ([1], None, [])), ("closure_loop", ([1], 3, None)), ("use_shapes", (2, X(), 2)),
    ("use_shapes", (2, 1, 2)), ("use_shapes", (X(add=X()), 1, 2)),
]
