"""Mixed small algorithms: every function mixes several constructs."""


def string_build(words):
    out = ""
    for i, w in enumerate(words):
        if i:
            out += ","
        out += w.upper() if len(w) > 2 else w
    return out


def binary_search(xs, t):
    lo = 0
    hi = len(xs) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if xs[mid] == t:
            return mid
        if xs[mid] < t:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1


def collatz(n):
    steps = 0
    while n != 1:
        if n % 2 == 0:
            n //= 2
        else:
            n = 3 * n + 1
        steps += 1
    return steps


def bubble(xs):
    xs = list(xs)
    n = len(xs)
    for i in range(n):
        swapped = False
        for j in range(n - 1 - i):
            if xs[j] > xs[j + 1]:
                xs[j], xs[j + 1] = xs[j + 1], xs[j]
                swapped = True
        if not swapped:
            break
    return xs


def parse_kv(items):
    out = {}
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


def matrix_sum(m):
    total = 0
    for row in m:
        total += sum([v for v in row if v])
    return total


def retry(n):
    attempts = 0
    result = None
    while attempts < 5:
        attempts += 1
        try:
            if attempts < n:
                raise RuntimeError("again")
            result = attempts
        except RuntimeError:
            continue
        else:
            break
        finally:
            attempts += 0
    return result, attempts


def sum_until(xs, limit):
    s = 0
    for x in xs:
        s += x
        if s > limit:
            break
    else:
        return -s
    return s


def classify_all(xs):
    pos = neg = zero = 0
    for x in xs:
        if x > 0:
            pos += 1
        elif x < 0:
            neg += 1
        else:
            zero += 1
    return pos, neg, zero


CALLS = [
    ("string_build", (["a", "bcd", "ef"],)), ("string_build", ([],)),
    ("binary_search", ([1, 3, 5, 7], 5)), ("binary_search", ([1, 3, 5, 7], 1)), ("binary_search", ([1, 3, 5, 7], 4)),
    ("binary_search", ([], 1)),
    ("collatz", (1,)), ("collatz", (6,)),
    ("bubble", ([3, 1, 2],)), ("bubble", ([1, 2],)), ("bubble", ([],)),
    ("parse_kv", (["a=1", "b", "c=x"],)), ("parse_kv", ([1],)), ("parse_kv", ([],)),
    ("flags", (1, 1, 0)), ("flags", (1, 1, 1)), ("flags", (0, 1, 0)), ("flags", (0, 0, 0)),
    ("gcd", (12, 8)), ("gcd", (7, 0)),
    ("matrix_sum", ([[1, 0], [2, 3]],)), ("matrix_sum", ([],)),
    ("retry", (1,)), ("retry", (3,)), ("retry", (9,)),
    ("sum_until", ([1, 2, 3], 4)), ("sum_until", ([1, 2], 10)),
    ("classify_all", ([1, -1, 0, 2],)), ("classify_all", ([],)),
]
