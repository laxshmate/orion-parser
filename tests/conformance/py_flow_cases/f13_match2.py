"""match (2): star in sequences, **rest in mappings, keyword / positional class patterns, OR with captures, AS,
guards with :=, dotted value patterns, nested patterns, match inside loops with break / continue / return."""
from _helpers import X, After, BadLen, BadMap, BadClass, Mimic, sink


class Color:
    RED = 1
    GREEN = 2


class P2:
    __match_args__ = ("a", "b")

    def __init__(self, a, b):
        self.a = a + 0
        self.b = b + 0


def p2(a, b):
    return P2(a, b)


def seq_star(v, d):
    match v:
        case [first, *mid, last]:
            r = first + last + len(mid)
        case [*_]:
            r = d
        case _:
            r = None
    return r


def map_rest(v, d):
    match v:
        case {"k": k, **rest}:
            r = k + len(rest)
        case {}:
            r = d
    return v


def class_kw_pos(v, d):
    match v:
        case P2(1, b=y):
            r = y + d
        case P2(a=x):
            r = x * d
        case _:
            r = 0
    return r


def or_capture(v, d):
    match v:
        case [x, 0] | [0, x]:
            r = x + d
        case _:
            r = -1
    return r


def as_nested(v, d):
    match v:
        case [(1 | 2) as a, [b, *_] as inner]:
            r = a + b + len(inner) + d
        case _:
            r = 0
    return r


def guard_walrus(v, lim):
    match v:
        case int(n) if (m := n * 2) > lim:
            r = m
        case int(k):
            r = k + lim
        case _:
            r = None
    return r


def dotted_value(v, d):
    match v:
        case Color.RED:
            r = "red"
        case Color.GREEN:
            r = "green"
        case _:
            r = d * 2
    return r


def match_in_loop(items, stop, out):
    for it in items:
        match it:
            case int() if it == stop:
                break
            case int():
                out.append(it + 0)
            case str():
                continue
            case _:
                return out
        out.append("-")
    return out


def match_mapping_values(v, d):
    match v:
        case {"x": 0, "y": y}:
            r = y + d
        case {"x": x}:
            r = x * d
        case _:
            r = 0
    return r


def match_tuple_literal(v, d):
    match v:
        case (0, 0):
            r = "origin"
        case (0, y):
            r = y + d
        case (x, 0):
            r = x - d
        case _:
            r = None
    return r


def match_single_capture(v, d):
    match v:
        case x:
            r = x + d
    return r


def match_singletons(v, d):
    match v:
        case True:
            r = 1
        case False:
            r = 0
        case None:
            r = d * 2
        case _:
            r = -1
    return r


CALLS = [
    ("seq_star", ([1, 2, 3], 0)), ("seq_star", ([5], 0)), ("seq_star", (5, 0)), ("seq_star", (["a", 2], 0)),
    ("seq_star", (BadLen(), 0)), ("seq_star", ([1], None)), ("seq_star", (BadLen([1], 1), 0)),
    ("map_rest", ({"k": 1, "z": 2}, 0)), ("map_rest", ({}, 0)), ("map_rest", ({"z": 2}, 0)),
    ("map_rest", (BadMap(), 0)), ("map_rest", ({"k": "s"}, 0)), ("map_rest", (BadMap({"z": 1}, 1), 0)),
    ("map_rest", (5, 0)), ("class_kw_pos", (Mimic(P2, 1, a=5), 1)), ("p2", (1, 2)), ("p2", ("s", 2)), ("p2", (1, "s")),
    ("class_kw_pos", (P2(1, 2), 1)), ("class_kw_pos", (P2(3, 2), 1)), ("class_kw_pos", (5, 1)),
    ("class_kw_pos", (Mimic(P2, 3, a=X(), b=2), 1)), ("class_kw_pos", (P2(1, 2), None)), ("class_kw_pos", (P2(3, 2), None)),
    ("class_kw_pos", (Mimic(P2, 3, a=X(eq=False), b=2), 1)),
    ("or_capture", ([5, 0], 1)), ("or_capture", ([0, 5], 1)), ("or_capture", ([1, 1], 1)), ("or_capture", (BadLen(), 1)),
    ("or_capture", ([5, 0], None)),
    ("as_nested", ([1, [2, 3]], 0)), ("as_nested", ([3, [2]], 0)), ("as_nested", ([1, 5], 0)), ("as_nested", (BadLen(), 0)),
    ("as_nested", ([1, [2]], None)), ("as_nested", ([X(), [2]], 0)),
    ("guard_walrus", (5, 3)), ("guard_walrus", (1, 3)), ("guard_walrus", ("s", 3)), ("guard_walrus", (5, X())),
    ("guard_walrus", (1, X(lt=False))), ("guard_walrus", (BadClass(1), 1)),
    ("dotted_value", (1, 0)), ("dotted_value", (2, 0)), ("dotted_value", (3, 0)), ("dotted_value", (X(), 0)),
    ("dotted_value", (X(eq={1: False}), 0)), ("dotted_value", (3, None)),
    ("match_in_loop", ([1, 2, 3], 2, [])), ("match_in_loop", (["a", 1], 9, [])), ("match_in_loop", ([1.5], 9, [])),
    ("match_in_loop", ([], 9, [])), ("match_in_loop", (None, 9, [])), ("match_in_loop", ([1], X(), [])),
    ("match_in_loop", ([1], 9, None)), ("match_in_loop", ([1], 9, [])), ("match_in_loop", ([BadClass(1)], 9, [])),
    ("match_in_loop", ([BadClass(2)], 9, [])), ("match_in_loop", ([5], 9, X(append=After(1, sink)))),
    ("match_mapping_values", ({"x": 0, "y": 1}, 1)), ("match_mapping_values", ({"x": 2}, 1)),
    ("match_mapping_values", ({}, 1)), ("match_mapping_values", (BadMap(), 1)),
    ("match_mapping_values", ({"x": 0, "y": 1}, None)), ("match_mapping_values", ({"x": 2}, None)),
    ("match_mapping_values", ({"x": X()}, 1)), ("match_mapping_values", (BadMap({"x": 1}, 1), 1)),
    ("match_tuple_literal", ((0, 0), 1)), ("match_tuple_literal", ((0, 5), 1)), ("match_tuple_literal", ((5, 0), 1)),
    ("match_tuple_literal", ((5, 5), 1)), ("match_tuple_literal", (BadLen(), 1)), ("match_tuple_literal", ((0, 5), None)),
    ("match_tuple_literal", ((5, 0), None)), ("match_tuple_literal", ((X(), 0), 1)),
    ("match_tuple_literal", ((0, X(eq=False)), 1)), ("match_tuple_literal", ((X(eq=False), X()), 1)),
    ("match_tuple_literal", (BadLen([5, 5], 1), 1)),
    ("match_single_capture", (1, 2)), ("match_single_capture", (1, None)),
    ("match_singletons", (True, 1)), ("match_singletons", (False, 1)), ("match_singletons", (None, 1)),
    ("match_singletons", (5, 1)), ("match_singletons", (None, None)),
]
