"""if / elif / else, early return, short circuit, conditional expressions, assert, walrus, assignments."""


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


def walrus_if(xs):
    if (n := len(xs)) > 2:
        m = n * 2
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
    a, (c, d) = b, (c, 5)
    return a, b, c, d


def unpack(t):
    first, *rest = t
    a, b = first, len(rest)
    a, b = b, a
    return a, b, rest


def delete(d, k):
    x = dict(d)
    y = 1
    del x[k]
    del y
    z = 2
    return x, z


def lambdas(n):
    add = lambda a, b=n: a + b
    key = lambda s: -s
    r = sorted([3, 1, 2], key=key)
    return add(1), add(2, 3), r


CALLS = [
    ("classify", (-5,)), ("classify", (0,)), ("classify", (4,)), ("classify", (40,)),
    ("nested_if", (1, 1)), ("nested_if", (1, 0)), ("nested_if", (0, 1)), ("nested_if", (0, 0)),
    ("early_return", (None,)), ("early_return", (50,)), ("early_return", (3,)),
    ("ternary", (1, 2)), ("ternary", (5, 2)), ("ternary", (0, 0)),
    ("short_circuit", (1, 0)), ("short_circuit", (0, 0)), ("short_circuit", (1, 1)), ("short_circuit", (0, 3)),
    ("assert_fn", (3,)), ("assert_fn", (0,)), ("assert_fn", (1,)),
    ("walrus_if", ([1, 2, 3],)), ("walrus_if", ([5, 5, 5, 5, 5, 5, 5, 5, 5],)), ("walrus_if", ([1],)), ("walrus_if", ([],)),
    ("aug_assign", (1, 2)), ("aug_assign", (10, 3)),
    ("chained", (1,)), ("chained", (7,)),
    ("unpack", ((1, 2, 3),)), ("unpack", ((9,),)), ("unpack", ((),)),
    ("delete", ({1: 2}, 1)), ("delete", ({1: 2, 3: 4}, 3)), ("delete", ({}, 1)),
    ("lambdas", (5,)), ("lambdas", (0,)),
]
