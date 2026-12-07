"""match / case: literal, capture, sequence, mapping, class, guard, wildcard, or, as, no match."""
from _helpers import X, After, BadLen, BadMap, BadClass, BadInt, sink


class Pt:
    __match_args__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x + 0
        self.y = y + 0


P2 = Pt.__new__(Pt)
P2.x, P2.y = "a", 1


def match_literal(v, d):
    match v:
        case 1:
            r = "one"
        case "a":
            r = "a"
        case None:
            r = "none"
        case _:
            r = d * 2
    return r


def match_capture(v):
    match v:
        case 0:
            r = 0
        case n:
            r = n * 2
    return r


def match_seq(v):
    match v:
        case []:
            r = "empty"
        case [x]:
            r = x + 1
        case [x, y, *rest]:
            r = x + y + len(rest)
        case _:
            r = "other"
    return r


def match_mapping(v):
    match v:
        case {"k": val, "j": 2}:
            r = val + 1
        case {"k": val}:
            r = -val
        case _:
            r = None
    return r


def match_class(x, y, v):
    p = Pt(x, y) if v is None else v
    match p:
        case Pt(x=0, y=0):
            r = "origin"
        case Pt(x=a, y=b) if a == b:
            r = "diag"
        case Pt(x=c, y=d):
            r = c + d
        case str() | bytes():
            r = "text"
        case _:
            r = "?"
    return r


def match_guard(v, lim):
    r = None
    match v:
        case int(n) if n > lim:
            r = "big"
        case int(m) if m < 0:
            r = "neg"
        case int():
            r = "small"
    return r


def match_or_as(v, d):
    r = 0
    match v:
        case (1 | 2) as small:
            r = small + d
        case [a, b] | (a, b, _):
            r = a + b
    return r


def match_nomatch(v):
    n = 0
    match v:
        case 1:
            n = v + 1
    return n


def match_loop(items, out):
    for it in items:
        match it:
            case int():
                out.append("i")
            case str():
                out.append("s")
            case _:
                continue
        out.append("-")
    return out


def match_wild_guard(v, g):
    match v:
        case 1:
            r = "one"
        case _ if g:
            r = "guarded"
    return v


CALLS = [
    ("match_literal", (1, 1)), ("match_literal", ("a", 1)), ("match_literal", (None, 1)), ("match_literal", (7, 1)),
    ("match_literal", (X(), 1)), ("match_literal", (X(eq={1: False}), 1)), ("match_literal", (7, None)),
    ("match_capture", (0,)), ("match_capture", (4,)), ("match_capture", (X(),)), ("match_capture", (X(eq=False),)),
    ("match_seq", ([],)), ("match_seq", ([5],)), ("match_seq", ([1, 2, 3, 4],)), ("match_seq", (9,)),
    ("match_seq", (BadLen(),)), ("match_seq", (["a"],)), ("match_seq", ([1, "b", 3],)),
    ("match_seq", (BadLen([1, 2], 1),)), ("match_seq", (BadLen([1, 2], 2),)),
    ("match_mapping", ({"k": 3, "j": 2},)), ("match_mapping", ({"k": 3},)), ("match_mapping", ({},)),
    ("match_mapping", (BadMap(),)), ("match_mapping", ({"k": "s", "j": 2},)), ("match_mapping", ({"k": "s"},)),
    ("match_mapping", ({"k": 1, "j": X()},)), ("match_mapping", (BadMap({"k": 1}, 1),)),
    ("match_class", (0, 0, None)), ("match_class", (2, 2, None)), ("match_class", (1, 2, None)),
    ("match_class", (0, 0, "s")), ("match_class", (0, 0, 3.5)), ("match_class", ("a", 0, None)),
    ("match_class", (0, "b", None)), ("match_class", (0, 0, Pt(X(add=X()), 0))),
    ("match_class", (0, 0, BadClass())), ("match_class", (X(add=X(eq={0: False})), 1, None)),
    ("match_class", (0, 0, Pt(X(add=X(eq={0: False}, add=X())), 2))),
    ("match_class", (0, 0, BadClass(2))), ("match_class", (0, 0, BadClass(3))), ("match_class", (0, 0, P2)),
    ("match_guard", (50, 10)), ("match_guard", (-4, 10)), ("match_guard", (3, 10)), ("match_guard", ("x", 10)),
    ("match_guard", (5, "a")), ("match_guard", (BadInt(5), 10)), ("match_guard", (BadClass(2), 10)),
    ("match_or_as", (1, 1)), ("match_or_as", ([1, 2], 1)), ("match_or_as", ((3, 4, 5), 1)), ("match_or_as", (9, 1)),
    ("match_or_as", (X(), 1)), ("match_or_as", (2, None)), ("match_or_as", ((3, "b"), 1)),
    ("match_or_as", (BadLen(), 1)), ("match_or_as", (X(eq=False), 1)),
    ("match_nomatch", (1,)), ("match_nomatch", (2,)), ("match_nomatch", (X(),)),
    ("match_nomatch", (X(eq={1: True}),)),
    ("match_loop", ([1, "a", 2.5, 3], [])), ("match_loop", ([], [])), ("match_loop", (None, [])),
    ("match_loop", ([BadClass()], [])), ("match_loop", ([1], None)), ("match_loop", (["s"], None)),
    ("match_loop", ([2.5, BadClass()], [])), ("match_loop", ([BadClass(1)], [])),
    ("match_loop", ([1], X(append=After(1, sink)))),
    ("match_wild_guard", (1, 0)), ("match_wild_guard", (2, 1)), ("match_wild_guard", (2, 0)),
    ("match_wild_guard", (X(), 0)), ("match_wild_guard", (2, X())),
]
