"""while / for with break, continue, else; nested loops; return inside loops."""
from _helpers import X, Seq


def while_basic(n, step):
    total = 0
    while n > 0:
        total += n
        n -= step
    return total


def while_break_else(n, lim, d):
    i = 0
    while i < n:
        if i * i > lim:
            break
        i += d
    else:
        i = -1
    return i


def while_continue(n, d):
    i = 0
    odd = 0
    while i < n:
        i += d
        if i % 2 == 0:
            continue
        odd += i
    return odd


def while_true(xs, d):
    i = 0
    while True:
        if i >= len(xs):
            break
        if xs[i] < 0:
            i += d + 1
            continue
        i += d
    return i


def for_break_else(xs, target):
    found = None
    for x in xs:
        if x == target:
            found = x
            break
    else:
        found = -1
    return found


def for_continue(xs, base):
    s = base
    for x in xs:
        if x < 0:
            continue
        s += x
    return s


def nested_loops(n, m, w):
    c = 0
    for i in range(n):
        for j in range(m):
            if j * w > i:
                break
            c += w
    return c


def nested_continue_outer(grid, out):
    for row in grid:
        for v in row:
            if v is None:
                break
        else:
            out.append(sum(row))
            continue
        out.append(-1)
    return out


def loop_return(xs, lim):
    for i, x in enumerate(xs):
        if x < lim:
            return i
    return None


def while_else_return(n, d):
    while n:
        n -= d
    else:
        return "done"
    return "never"


def for_range_step(n, acc):
    for k in range(0, n, 2):
        acc.append(k)
    k = len(acc)
    return acc, k


def for_empty_else(xs, mark):
    x = mark
    for x in xs:
        pass
    else:
        x = x * 2
    return x


CALLS = [
    ("while_basic", (0, 1)), ("while_basic", (4, 1)), ("while_basic", (X(), 1)), ("while_basic", (X(gt=True), 1)),
    ("while_basic", (3, "a")),
    ("while_break_else", (3, 20, 1)), ("while_break_else", (10, 20, 1)), ("while_break_else", (0, 20, 1)),
    ("while_break_else", (3, -1, 1)), ("while_break_else", (X(), 1, 1)), ("while_break_else", (3, X(), 1)),
    ("while_break_else", (3, 20, "a")),
    ("while_continue", (0, 1)), ("while_continue", (6, 1)), ("while_continue", (X(), 1)),
    ("while_continue", (6, "a")), ("while_continue", (6, X(add=X(mod=1)))),
    ("while_continue", (6, X(add=X()))),
    ("while_true", ([], 1)), ("while_true", ([1, -1, 2, 3], 1)), ("while_true", ([-1, -1, -1], 1)),
    ("while_true", (None, 1)), ("while_true", ([X()], 1)), ("while_true", ([1], "a")),
    ("while_true", (X(len=1, getitem={0: -1}), 1)), ("while_true", ([-1], "a")), ("while_true", ([1, 2], 1)),
    ("for_break_else", ([1, 2, 3], 2)), ("for_break_else", ([1, 2, 3], 9)), ("for_break_else", ([], 1)),
    ("for_break_else", (None, 1)), ("for_break_else", ([X()], 1)),
    ("for_continue", ([], 0)), ("for_continue", ([1, -2, 3], 0)), ("for_continue", (None, 0)),
    ("for_continue", ([X()], 0)), ("for_continue", ([1], "a")), ("for_continue", (Seq([1, 2], 1), 0)),
    ("nested_loops", (3, 3, 1)), ("nested_loops", (0, 3, 1)), ("nested_loops", (2, 0, 1)),
    ("nested_loops", ("a", 1, 1)), ("nested_loops", (2, "a", 1)), ("nested_loops", (2, 1, None)),
    ("nested_loops", (2, 1, X(rmul=0, mul={0: 0}))), ("nested_loops", (1, 1, X(mul={0: 0}))),
    ("nested_continue_outer", ([[1, 2], [3, None], [4]], [])), ("nested_continue_outer", ([], [])),
    ("nested_continue_outer", (None, [])), ("nested_continue_outer", ([None], [])),
    ("nested_continue_outer", ([["a"]], [])), ("nested_continue_outer", ([[None]], None)),
    ("loop_return", ([1, 2, -3], 0)), ("loop_return", ([1, 2], 0)), ("loop_return", ([], 0)),
    ("loop_return", (None, 0)), ("loop_return", ([1], "a")),
    ("while_else_return", (3, 1)), ("while_else_return", (0, 1)), ("while_else_return", (X(), 1)),
    ("while_else_return", (3, "a")),
    ("for_range_step", (7, [])), ("for_range_step", (0, [])), ("for_range_step", ("a", [])),
    ("for_range_step", (3, None)), ("for_range_step", (0, X(len=X()))),
    ("for_empty_else", ([], 2)), ("for_empty_else", ([4, 5], 2)), ("for_empty_else", (None, 2)),
    ("for_empty_else", ([X()], 2)),
]
