"""Mixed small algorithms: every function mixes several constructs (the operands come from the parameters, so
that an input can make any statement raise)."""
from _helpers import X


def string_build(words, sep, lim):
    out = ""
    for i, w in enumerate(words):
        if i > lim:
            out += sep
        out += w.upper() if len(w) > 2 else w
    return out


def binary_search(xs, t, top, step):
    lo = 0
    hi = top
    while lo <= hi:
        mid = (lo + hi) // 2
        if xs[mid] == t:
            return mid
        if xs[mid] < t:
            lo = mid + step
        else:
            hi = mid - step
    return -1


def collatz(n, one, inc):
    steps = 0
    while n != one:
        if n % 2 == 0:
            n //= 2
        else:
            n = 3 * n + 1
        steps += inc
    return steps


def bubble(xs, n, start):
    for i in range(n):
        swapped = start
        for j in range(n - 1 - i):
            if xs[j] > xs[j + 1]:
                xs[j], xs[j + 1] = xs[j + 1], xs[j]
                swapped = True
        if not swapped:
            break
    return xs


def parse_kv(items, out):
    for s in items:
        try:
            k, v = s.split("=")
        except ValueError:
            continue
        out[k] = int(v) if v.isdigit() else v
    return out


def flags(a, b, c):
    if a and (b or c) and not (a and c):
        r = 1
    elif b and not c:
        r = 2
    else:
        r = 3
    return r


def gcd(a, b):
    if b == 0:
        return a
    return gcd(b, a % b)


def matrix_sum(m, total):
    for row in m:
        total += sum([v for v in row if v])
    return total


def retry(n, limit, step, scale):
    attempts = 0
    result = None
    while attempts < limit:
        attempts += step
        try:
            if attempts < n:
                raise RuntimeError("again")
            result = attempts * scale
        except RuntimeError:
            continue
        else:
            break
        finally:
            attempts *= 2
    return result, attempts


def sum_until(xs, limit, s):
    for x in xs:
        s += x
        if s > limit:
            break
    else:
        return -s
    return s


def classify_all(xs, d):
    pos = neg = zero = 0
    for x in xs:
        if x > 0:
            pos += d
        elif x < 0:
            neg += d
        else:
            zero += d
    return pos, neg, zero


CALLS = [
    ("string_build", (["a", "bcd", "ef"], ",", 0)), ("string_build", ([], ",", 0)), ("string_build", (None, ",", 0)),
    ("string_build", (["a"], ",", X())), ("string_build", (["a", "b"], 1, 0)), ("string_build", ([1], ",", 0)),
    ("string_build", (["a"], ",", -1)), ("string_build", (["a", "b"], ",", 5)),
    ("binary_search", ([1, 3, 5, 7], 5, 3, 1)), ("binary_search", ([1, 3, 5, 7], 1, 3, 1)),
    ("binary_search", ([1, 3, 5, 7], 4, 3, 1)), ("binary_search", ([], 1, -1, 1)), ("binary_search", ([1], 1, X(), 1)),
    ("binary_search", ([1], 1, X(ge=True), 1)), ("binary_search", ([1], 1, 5, 1)),
    ("binary_search", ([1, 3], X(eq=False), 1, 1)), ("binary_search", ([1, 3], 9, 1, "s")),
    ("binary_search", ([5, 7], 1, 1, "s")),
    ("collatz", (1, 1, 1)), ("collatz", (6, 1, 1)), ("collatz", (X(), 1, 1)), ("collatz", (X(ne=True), 1, 1)),
    ("collatz", (X(ne=True, mod=0, eq=False), 1, 1)), ("collatz", (X(ne=True, mod=0, eq=True), 1, 1)),
    ("collatz", (X(ne=True, mod=1, eq=False), 1, 1)), ("collatz", (2, X(ne={2: True}, eq=False), 1)),
    ("collatz", (X(ne=True, mod=0, eq=True, floordiv=X(ne=False)), 1, 1)), ("collatz", (4, 1, 1)),
    ("collatz", (2, 1, "s")), ("collatz", (X(ne=True, mod=1, mul=X(add=X(ne=True, mod=1, mul=X(add=X(ne=False))))), 1, 1)),
    ("bubble", ([3, 1, 2], 3, False)), ("bubble", ([1, 2], 2, False)), ("bubble", ([], 0, False)),
    ("bubble", ([1], "n", False)), ("bubble", ([1, 2], "n", False)), ("bubble", ([X(), 1], 2, False)),
    ("bubble", ([2, 1], 2, False)), ("bubble", ((2, 1), 2, False)), ("bubble", ([1], 2, False)),
    ("bubble", ([1, 2], X(index=2, sub=X()), False)), ("bubble", ([1, 2], 2, X())),
    ("parse_kv", (["a=1", "b", "c=x"], {})), ("parse_kv", ([1], {})), ("parse_kv", ([], {})),
    ("parse_kv", (None, {})), ("parse_kv", (["a=1"], None)), ("parse_kv", (["a=1", "b=2"], {})),
    ("flags", (1, 1, 0)), ("flags", (1, 1, 1)), ("flags", (0, 1, 0)), ("flags", (0, 0, 0)), ("flags", (X(), 1, 0)),
    ("flags", (0, X(), 0)), ("flags", (0, 1, X())), ("flags", (1, 0, 0)),
    ("gcd", (12, 8)), ("gcd", (7, 0)), ("gcd", (7, X())), ("gcd", ("s", 1)),
    ("matrix_sum", ([[1, 0], [2, 3]], 0)), ("matrix_sum", ([], 0)), ("matrix_sum", (None, 0)),
    ("matrix_sum", ([[1]], "t")), ("matrix_sum", ([[1], [2]], 0)),
    ("retry", (1, 5, 1, 10)), ("retry", (3, 5, 1, 10)), ("retry", (9, 5, 1, 10)), ("retry", (1, X(), 1, 10)),
    ("retry", (X(), 5, 1, 10)), ("retry", (1, X(gt=True), 1, 10)), ("retry", (2, 50, 1, 10)),
    ("retry", (1, 5, "s", 10)), ("retry", (1, 5, 1, X())), ("retry", (1, 0, 1, 10)),
    ("sum_until", ([1, 2, 3], 4, 0)), ("sum_until", ([1, 2], 10, 0)), ("sum_until", ([], 10, 0)),
    ("sum_until", (None, 10, 0)), ("sum_until", ([1], 10, "s")), ("sum_until", ([1], X(), 0)),
    ("sum_until", ([], 10, "s")),
    ("classify_all", ([1, -1, 0, 2], 1)), ("classify_all", ([], 1)), ("classify_all", (None, 1)),
    ("classify_all", ([X()], 1)), ("classify_all", ([X(gt=False)], 1)), ("classify_all", ([1], "d")),
    ("classify_all", ([-1], "d")), ("classify_all", ([0], "d")), ("classify_all", ([-1, -2, 0, 0], 1)),
]
