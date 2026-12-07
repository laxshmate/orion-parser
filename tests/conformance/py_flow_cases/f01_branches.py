"""if / elif / else, early return, short circuit, conditional expressions, assert, walrus, assignments."""
from _helpers import X, After, Items


def classify(n):
    if n < 0:
        label = "neg"
    elif n == 0:
        label = "zero"
    elif n < 10:
        label = "small"
    else:
        label = "big"
    return label


def nested_if(a, b):
    r = 0
    if a:
        if b:
            r = 1
        else:
            r = 2
    else:
        if b:
            r = 3
    return r


def early_return(x):
    if x is None:
        return -1
    if x > 10:
        return 10
    y = x * 2
    return y


def ternary(x, y):
    m = x if x > y else y
    s = "a" if m else "b"
    return m, s


def short_circuit(a, b):
    r = a and b
    s = a or b
    if a and not b:
        s = None
    t = (a or b) and r
    return r, s, t


def assert_fn(x):
    assert x > 0
    y = x - 1
    assert y >= 0, "neg"
    return y


def walrus_if(xs, d):
    if (n := xs[0]) > 2:
        m = n * d
    else:
        m = n
    while (k := m - 1) > 0 and m < 4:
        m = k
    return n, m, k


def aug_assign(a, b):
    a += b
    a *= 2
    b -= a
    b //= 3
    return a, b


def chained(x):
    a = b = c = x
    b += 1
    a, (c, d) = b, (c * 2, 5)
    return a, b, c, d


def unpack(t):
    first, *rest = t
    a, b = first, len(t)
    a, b = b, a
    return a, b, rest


def delete(d, k, n):
    x = dict(d)
    y = k * 2
    del x[k]
    del y
    z = len(x) + n
    return x, z


def lambdas(n, xs):
    add = lambda a, b=n: a + b
    key = lambda s: -s
    r = sorted(xs, key=key)
    return add(1), add(2, 3), r


CALLS = [
    ("classify", (-5,)), ("classify", (0,)), ("classify", (4,)), ("classify", (40,)),
    ("classify", (X(),)), ("classify", (X(lt=False),)), ("classify", (X(lt={0: False}, eq=False),)),
    ("nested_if", (1, 1)), ("nested_if", (1, 0)), ("nested_if", (0, 1)), ("nested_if", (0, 0)),
    ("nested_if", (X(), 0)), ("nested_if", (1, X())), ("nested_if", (0, X())),
    ("early_return", (None,)), ("early_return", (50,)), ("early_return", (3,)),
    ("early_return", (X(),)), ("early_return", (X(gt=False),)),
    ("ternary", (1, 2)), ("ternary", (5, 2)), ("ternary", (0, 0)), ("ternary", (X(), 1)),
    ("ternary", (X(gt=True), 1)),
    ("short_circuit", (1, 0)), ("short_circuit", (0, 0)), ("short_circuit", (1, 1)), ("short_circuit", (0, 3)),
    ("short_circuit", (X(), 0)), ("short_circuit", (X(bool=After(1)), 0)), ("short_circuit", (1, X())),
    ("short_circuit", (X(bool=After(3)), 1)),
    ("assert_fn", (3,)), ("assert_fn", (0,)), ("assert_fn", (1,)), ("assert_fn", (X(),)),
    ("assert_fn", (X(gt=True),)), ("assert_fn", (X(gt=True, sub=X()),)),
    ("walrus_if", ([3], 2)), ("walrus_if", ([3], 1)), ("walrus_if", ([2], 1)), ("walrus_if", ([0], 1)), ("walrus_if", ([], 1)),
    ("walrus_if", ([3], X())), ("walrus_if", ([X(gt=False)], 1)),
    ("aug_assign", (1, 2)), ("aug_assign", (10, 3)), ("aug_assign", (X(), 1)), ("aug_assign", (X(add=X()), 1)),
    ("aug_assign", (1, X())), ("aug_assign", (1, X(add=5))), ("aug_assign", (1, X(add=5, sub=X()))),
    ("chained", (1,)), ("chained", (7,)), ("chained", (X(),)), ("chained", (X(add=1),)),
    ("unpack", ((5, 2, 3),)), ("unpack", ((9,),)), ("unpack", ((),)), ("unpack", (None,)),
    ("unpack", (X(iter=Items((7, 8))),)),
    ("delete", ({1: 2}, 1, 1)), ("delete", ({1: 2, 3: 4}, 3, 2)), ("delete", ({}, 1, 1)), ("delete", (None, 1, 1)),
    ("delete", ({}, X(), 1)), ("delete", ({1: 2}, 1, "n")),
    ("lambdas", (5, [3, 1, 2])), ("lambdas", (5, ["a"])), ("lambdas", (0, [])), ("lambdas", (5, None)), ("lambdas", ("a", [1])),
]
