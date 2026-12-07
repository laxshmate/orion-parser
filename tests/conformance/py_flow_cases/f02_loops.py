"""while / for with break, continue, else; nested loops; return inside loops."""


def while_basic(n):
    total = 0
    while n > 0:
        total += n
        n -= 1
    return total


def while_break_else(n):
    i = 0
    while i < n:
        if i * i > 20:
            break
        i += 1
    else:
        i = -1
    return i


def while_continue(n):
    i = 0
    odd = 0
    while i < n:
        i += 1
        if i % 2 == 0:
            continue
        odd += i
    return odd


def while_true(xs):
    i = 0
    while True:
        if i >= len(xs):
            break
        if xs[i] < 0:
            i += 2
            continue
        i += 1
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


def for_continue(xs):
    s = 0
    for x in xs:
        if x < 0:
            continue
        s += x
    return s


def nested_loops(n, m):
    c = 0
    for i in range(n):
        for j in range(m):
            if j > i:
                break
            c += 1
    return c


def nested_continue_outer(grid):
    out = []
    for row in grid:
        for v in row:
            if v is None:
                break
        else:
            out.append(sum(row))
            continue
        out.append(-1)
    return out


def loop_return(xs):
    for i, x in enumerate(xs):
        if x < 0:
            return i
    return None


def while_else_return(n):
    while n:
        n -= 1
    else:
        return "done"
    return "never"


def for_range_step(n):
    acc = []
    for k in range(0, n, 2):
        acc.append(k)
    k = len(acc)
    return acc, k


def for_empty_else(xs):
    for x in xs:
        pass
    else:
        x = "empty-or-done"
    return x


CALLS = [
    ("while_basic", (0,)), ("while_basic", (4,)),
    ("while_break_else", (3,)), ("while_break_else", (10,)), ("while_break_else", (0,)),
    ("while_continue", (0,)), ("while_continue", (6,)),
    ("while_true", ([],)), ("while_true", ([1, -1, 2, 3],)), ("while_true", ([-1, -1, -1],)),
    ("for_break_else", ([1, 2, 3], 2)), ("for_break_else", ([1, 2, 3], 9)), ("for_break_else", ([], 1)),
    ("for_continue", ([],)), ("for_continue", ([1, -2, 3],)),
    ("nested_loops", (3, 3)), ("nested_loops", (0, 3)), ("nested_loops", (2, 0)),
    ("nested_continue_outer", ([[1, 2], [3, None], [4]],)), ("nested_continue_outer", ([],)),
    ("loop_return", ([1, 2, -3],)), ("loop_return", ([1, 2],)), ("loop_return", ([],)),
    ("while_else_return", (3,)), ("while_else_return", (0,)),
    ("for_range_step", (7,)), ("for_range_step", (0,)),
    ("for_empty_else", ([],)), ("for_empty_else", ([4, 5],)),
]
