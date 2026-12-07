"""data: comprehensions (nested, conditions, :=), generator expressions, unpacking with *, del, augmented
assignment on names / attributes / subscripts, assert, chained comparisons, short circuits that bind."""
from _helpers import X


class Holder:
    def __init__(self, v):
        self.v = v + 0


def nested_comp(rows, k):
    flat = [v * k for row in rows for v in row if v]
    return flat


def comp_walrus(xs, k, flag):
    last = None
    big = [y for x in xs if (y := x * k) > 1]
    if flag:
        last = y
    return big, last


def dict_set_comp(xs, k):
    d = {x: x * k for x in xs}
    s = {x % k for x in xs}
    return d, s


def genexpr_any(xs, lim):
    found = any(x > lim for x in xs)
    total = sum(x for x in xs if x)
    return found, total


def unpack_star(t, d):
    a, *b, c = t
    *e, f = b or d
    return a + c, e, f


def unpack_nested(t, d):
    (a, b), c = t
    a, b = b + d, a
    return a, b, c


def del_names(x, y):
    a = x + 0
    b = y + 0
    del a
    c = b * 2
    del b, c
    return x


def del_items(d, k, j):
    del d[k]
    del d[j], d[k + 1]
    return d


def aug_attr_item(h, items, k, d):
    h.v += d
    items[k] += d
    items[k] *= 2
    return h, items


def assert_msg(x, lim):
    assert x > lim, f"{x} <= {lim}"
    assert x, "zero"
    return x


def chain_cmp(a, b, c):
    if a < b < c:
        r = "asc"
    elif a == b == c:
        r = "same"
    else:
        r = "other"
    return r


def bind_short(a, b):
    r = a and (m := b * 2)
    s = (n := a + 1) or b
    return r, s, n


def ternary_chain(x, lo, hi):
    r = "lo" if x < lo else "hi" if x > hi else "mid"
    return r


def slices(xs, i, j, k):
    a = xs[i:j]
    b = xs[::k]
    xs[i:j] = a * 2
    del xs[j:]
    return a, b, xs


CALLS = [
    ("nested_comp", ([[1, 0], [2]], 2)), ("nested_comp", ([], 2)), ("nested_comp", (None, 2)),
    ("nested_comp", ([[1]], None)),
    ("comp_walrus", ([1, 2], 1, 1)), ("comp_walrus", ([], 1, 0)), ("comp_walrus", (None, 1, 1)),
    ("comp_walrus", ([1], 1, 0)), ("comp_walrus", ([1], X(rmul=X(), mul=X()), 1)), ("comp_walrus", ([], 1, 1)),
    ("comp_walrus", ([1], 1, X())), ("comp_walrus", ([2], 1, 1)),
    ("dict_set_comp", ([1, 2], 3)), ("dict_set_comp", ([], 3)), ("dict_set_comp", (None, 3)),
    ("dict_set_comp", ([1], "s")), ("dict_set_comp", ([X(mul=1, hash=1, eq=True)], 3)),
    ("genexpr_any", ([1, 2], 1)), ("genexpr_any", ([], 1)), ("genexpr_any", (None, 1)), ("genexpr_any", ([1], X())),
    ("genexpr_any", (["a"], "b")),
    ("unpack_star", ((1, 2, 3, 4), [0])), ("unpack_star", ((1, 2), [0])), ("unpack_star", ((1,), [0])),
    ("unpack_star", (("a", 2, 3), [0])), ("unpack_star", ((1, 2), [])),
    ("unpack_nested", (((1, 2), 3), 1)), ("unpack_nested", ((1, 3), 1)), ("unpack_nested", (((1, 2), 3), None)),
    ("del_names", (1, 2)), ("del_names", ("s", 2)), ("del_names", (1, "s")), ("del_names", (1, X(add=X()))),
    ("del_items", ({1: 1, 2: 2, 3: 3}, 1, 3)), ("del_items", ({}, 1, 3)), ("del_items", ({1: 1}, 1, 3)),
    ("del_items", ({1: 1, 3: 3}, 1, 3)),
    ("aug_attr_item", (Holder(1), [1, 2], 0, 1)), ("aug_attr_item", (Holder(1), [1, 2], 0, "s")),
    ("aug_attr_item", (Holder(1), [1, 2], 5, 1)), ("aug_attr_item", (Holder(1), ["a"], 0, "b")),
    ("aug_attr_item", (Holder(1), [X(add=X())], 0, 1)), ("holder", (1,)), ("holder", ("s",)),
    ("assert_msg", (5, 1)), ("assert_msg", (0, 1)), ("assert_msg", (X(), 1)), ("assert_msg", (X(gt=False), 1)),
    ("assert_msg", (X(gt=False, format=X()), 1)), ("assert_msg", (X(gt=True), 1)), ("assert_msg", (0, -1)),
    ("chain_cmp", (1, 2, 3)), ("chain_cmp", (2, 2, 2)), ("chain_cmp", (3, 2, 1)), ("chain_cmp", (X(), 2, 3)),
    ("chain_cmp", (1, 2, X())), ("chain_cmp", (X(lt=False, eq=X()), 2, 3)), ("chain_cmp", (2, 2, X())),
    ("chain_cmp", (1, X(gt=True, lt=X()), 3)),
    ("bind_short", (1, 2)), ("bind_short", (0, 2)), ("bind_short", (X(), 2)), ("bind_short", (1, None)),
    ("bind_short", (X(bool=True, add=X()), 2)), ("bind_short", (-1, 2)), ("bind_short", ("a", 2)),
    ("ternary_chain", (1, 2, 5)), ("ternary_chain", (9, 2, 5)), ("ternary_chain", (3, 2, 5)),
    ("ternary_chain", (X(), 2, 5)), ("ternary_chain", (X(lt=False), 2, 5)),
    ("slices", ([1, 2, 3], 0, 2, 1)), ("slices", (None, 0, 2, 1)), ("slices", ([1], 0, 2, 0)),
    ("slices", ((1, 2), 0, 1, 1)), ("slices", ([1, 2], 0, "s", 1)), ("slices", (X(getitem=X()), 0, 2, 1)),
    ("slices", (X(getitem=X(), setitem=1), 0, 2, 1)), ("slices", (X(getitem=[1], setitem=1), 0, 2, 1)),
]


def holder(v):
    return Holder(v)
