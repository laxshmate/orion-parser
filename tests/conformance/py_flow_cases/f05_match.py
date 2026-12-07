"""match / case: literal, capture, sequence, mapping, class, guard, wildcard, or, no match."""


class Pt:
    __match_args__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x
        self.y = y


def match_literal(v):
    match v:
        case 1:
            r = "one"
        case "a":
            r = "a"
        case None:
            r = "none"
        case _:
            r = "other"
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
            r = x
        case [x, y, *rest]:
            r = x + y + len(rest)
        case _:
            r = "other"
    return r


def match_mapping(v):
    match v:
        case {"k": val, "j": 2}:
            r = val
        case {"k": val}:
            r = -val
        case _:
            r = None
    return r


def match_class(v):
    match v:
        case Pt(x=0, y=0):
            r = "origin"
        case Pt(x, y) if x == y:
            r = "diag"
        case Pt(x, y):
            r = x + y
        case str() | bytes():
            r = "text"
        case _:
            r = "?"
    return r


def match_guard(v):
    r = None
    match v:
        case int(n) if n > 10:
            r = "big"
        case int(n) if n < 0:
            r = "neg"
        case int():
            r = "small"
    return r


def match_or_as(v):
    r = 0
    match v:
        case (1 | 2) as small:
            r = small
        case [a, b] | (a, b, _):
            r = a + b
    return r


def match_nomatch(v):
    n = 0
    match v:
        case 1:
            n = 1
    return n


def match_loop(items):
    out = []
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


CALLS = [
    ("match_literal", (1,)), ("match_literal", ("a",)), ("match_literal", (None,)), ("match_literal", (7,)),
    ("match_capture", (0,)), ("match_capture", (4,)),
    ("match_seq", ([],)), ("match_seq", ([5],)), ("match_seq", ([1, 2, 3, 4],)), ("match_seq", (9,)),
    ("match_mapping", ({"k": 3, "j": 2},)), ("match_mapping", ({"k": 3},)), ("match_mapping", ({},)),
    ("match_class", (Pt(0, 0),)), ("match_class", (Pt(2, 2),)), ("match_class", (Pt(1, 2),)),
    ("match_class", ("s",)), ("match_class", (3.5,)),
    ("match_guard", (50,)), ("match_guard", (-4,)), ("match_guard", (3,)), ("match_guard", ("x",)),
    ("match_or_as", (1,)), ("match_or_as", ([1, 2],)), ("match_or_as", ((3, 4, 5),)), ("match_or_as", (9,)),
    ("match_nomatch", (1,)), ("match_nomatch", (2,)),
    ("match_loop", ([1, "a", 2.5, 3],)), ("match_loop", ([],)),
]
