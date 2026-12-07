"""loops (2): every combination of else / break / continue, nested loops, loops over dicts / zip / enumerate,
negative steps, while True with return, loops inside try and try inside loops."""
from _helpers import X, Seq


def for_else_break_continue(xs, stop, skip, acc):
    for x in xs:
        if x == skip:
            continue
        if x == stop:
            break
        acc += x
    else:
        acc *= 2
    return acc


def while_else_break_continue(n, stop, skip, step):
    i = 0
    acc = 0
    while i < n:
        i += step
        if i == skip:
            continue
        if i == stop:
            break
        acc += i
    else:
        acc = -acc
    return acc


def nested_break_both(rows, target):
    found = None
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v == target:
                found = (r, c)
                break
        if found is not None:
            break
    return found


def nested_else(rows, bad, w):
    good = 0
    for row in rows:
        for v in row:
            if v == bad:
                break
        else:
            good += w
    return good


def loop_dict(d, scale):
    out = {}
    for k in d:
        out[k] = d[k] * scale
    return out


def loop_zip(a, b, f):
    out = []
    for x, y in zip(a, b):
        out.append(f(x, y))
    return out


def loop_negative_step(n, k):
    out = []
    for i in range(n, 0, -1):
        out.append(i * k)
    return out


def while_true_return(xs, target, step):
    i = 0
    while True:
        if xs[i] == target:
            return i
        i += step


def loop_in_try(xs, d):
    try:
        for x in xs:
            d += x
    except TypeError:
        d = -1
    return d


def while_cond_side_effect(it, stop, step):
    n = 0
    while next(it) != stop:
        n += step
    return n


def for_target_attr(xs, box):
    for box.v in xs:
        pass
    return box


def for_unpack_star(rows, out):
    for first, *rest in rows:
        out.append(first + len(rest))
    return out


def double_continue(xs, ys, a, b, out):
    for x in xs:
        if x == a:
            continue
        for y in ys:
            if y == b:
                continue
            out.append(x + y)
    return out


class Box:
    pass


CALLS = [
    ("for_else_break_continue", ([1, 2, 3], 9, 2, 0)), ("for_else_break_continue", ([1, 2, 3], 3, 2, 0)),
    ("for_else_break_continue", ([], 9, 2, 0)), ("for_else_break_continue", (None, 9, 2, 0)),
    ("for_else_break_continue", ([X()], 9, 2, 0)), ("for_else_break_continue", ([X(eq={2: False})], 9, 2, 0)),
    ("for_else_break_continue", ([1], 9, 2, "a")), ("for_else_break_continue", ([], 9, 2, X())),
    ("for_else_break_continue", ([1, 1], 9, 2, 0)), ("for_else_break_continue", ([2, 1], 9, 2, 0)),
    ("while_else_break_continue", (5, 9, 2, 1)), ("while_else_break_continue", (5, 3, 2, 1)),
    ("while_else_break_continue", (0, 9, 2, 1)), ("while_else_break_continue", (X(), 9, 2, 1)),
    ("while_else_break_continue", (5, 9, 2, "s")), ("while_else_break_continue", (5, 9, X(), 1)),
    ("while_else_break_continue", (5, 9, X(eq=False), 1)),
    ("while_else_break_continue", (5, X(), 9, 1)), ("while_else_break_continue", (1, 9, 2, X(add=X(eq=False)))),
    ("while_else_break_continue", (2, 9, 1, 1)), ("while_else_break_continue", (3, 9, 1, 1)),
    ("while_else_break_continue", (1, 9, 2, X(add=X(eq=False, lt=False, add=X())))),
    ("nested_break_both", ([[1, 2], [3, 4]], 3)), ("nested_break_both", ([[1]], 9)), ("nested_break_both", ([], 9)),
    ("nested_break_both", (None, 9)), ("nested_break_both", ([None], 9)), ("nested_break_both", ([[X()]], 9)),
    ("nested_break_both", ([[1], [2]], 9)),
    ("nested_else", ([[1, 2], [3]], 3, 1)), ("nested_else", ([], 3, 1)), ("nested_else", (None, 3, 1)),
    ("nested_else", ([None], 3, 1)), ("nested_else", ([[X()]], 3, 1)), ("nested_else", ([[1, 3]], 3, 1)),
    ("nested_else", ([[1]], 3, "w")), ("nested_else", ([[1], [2]], 3, 1)),
    ("loop_dict", ({1: 2, 3: 4}, 2)), ("loop_dict", ({}, 2)), ("loop_dict", (None, 2)), ("loop_dict", ({1: 2}, None)),
    ("loop_zip", ([1, 2], [3, 4], max)), ("loop_zip", ([], [], max)), ("loop_zip", (None, [], max)),
    ("loop_zip", ([1], [2], None)),
    ("loop_negative_step", (3, 2)), ("loop_negative_step", (0, 2)), ("loop_negative_step", ("n", 2)),
    ("loop_negative_step", (2, None)),
    ("while_true_return", ([1, 2, 3], 2, 1)), ("while_true_return", ([1], 5, 1)), ("while_true_return", ([X()], 1, 1)),
    ("while_true_return", ([5], 5, 1)), ("while_true_return", ([1, 2, 3], 3, 1)), ("while_true_return", ([1], 5, "s")),
    ("loop_in_try", ([1, 2], 0)), ("loop_in_try", ([], 0)), ("loop_in_try", (["a"], 0)), ("loop_in_try", (None, 0)),
    ("loop_in_try", (Seq([1], 0), 0)),
    ("while_cond_side_effect", (iter([1, 2, 0]), 0, 1)), ("while_cond_side_effect", (iter([0]), 0, 1)),
    ("while_cond_side_effect", (None, 0, 1)), ("while_cond_side_effect", (iter([X()]), 0, 1)),
    ("while_cond_side_effect", (iter([1, 0]), 0, "s")),
    ("for_target_attr", ([1, 2], Box())), ("for_target_attr", ([1], None)), ("for_target_attr", (None, Box())),
    ("for_unpack_star", ([[1, 2], [3]], [])), ("for_unpack_star", ([], [])), ("for_unpack_star", (None, [])),
    ("for_unpack_star", ([[]], [])), ("for_unpack_star", ([["a"]], [])),
    ("double_continue", ([1, 2], [1, 2], 1, 2, [])), ("double_continue", ([], [], 1, 2, [])),
    ("double_continue", (None, [], 1, 2, [])), ("double_continue", ([X()], [], 1, 2, [])),
    ("double_continue", ([1], [1], X(eq=False), X(), [])), ("double_continue", ([1], [1], 2, 3, None)),
    ("double_continue", ([1, 3], [1, 3], 1, 2, [])), ("double_continue", ([3], None, 1, 2, [])),
]
