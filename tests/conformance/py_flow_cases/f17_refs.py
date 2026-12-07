"""one-line loops; globals, cells and attributes bound in other functions (the ref layer); class bodies; names
unbound at the read (NameError / UnboundLocalError)."""
from _helpers import X

LIMIT = 3
SEEN = None


def count_down(x, d):
    while x > d: x -= d
    return x


def sum_line(xs, s):
    for v in xs: s += v
    return s


def halve_line(n, k):
    while n: n = n // k
    return n


def skip_line(xs, n):
    for v in xs: continue
    return n


def set_seen(v):
    global SEEN
    SEEN = v + 0
    return v


def read_seen(k):
    r = SEEN * k
    return r


def drop_seen(k):
    global SEEN
    del SEEN
    return k


def read_limit(x):
    return x + LIMIT


def read_late(x):
    if x:
        return x + LATE
    return x


def set_late(v):
    global LATE
    LATE = v
    return v


def counter(start):
    n = start + 0
    def inc(d):
        nonlocal n
        n += d
        return n * 1
    def get():
        return n - 0
    return inc, get


def use_counter(a, d):
    inc, get = counter(a)
    first = get()
    second = inc(d)
    third = get()
    return first, second, third


def late_cell(flag):
    if flag:
        v = flag + 0
    def show():
        return v * 1
    return show()


class Box:
    kind = "box"
    size = 1
    double = size * 2

    def __init__(self, v):
        self.v = v + 0

    def put(self, v):
        self.v = v + 0
        return 0

    def get(self, k):
        return self.v * k

    def grow(self, k):
        self.size = self.size + k
        return self.size * 1


def use_box(a, b, k):
    box = Box(a)
    first = box.get(k)
    box.put(b)
    second = box.get(k)
    box.v = a + 1
    third = box.get(k)
    return first, second, third


def grow_box(a, k):
    box = Box(a)
    first = box.grow(k)
    second = box.grow(k)
    return first, second


def box_input(box, k):
    return box.get(k)


def put_on(obj, v):
    return Box.put(obj, v)


CALLS = [
    ("count_down", (5, 2)), ("count_down", (0, 2)), ("count_down", ("a", 1)), ("count_down", (X(gt=True), 1)),
    ("sum_line", ([1, 2], 0)), ("sum_line", ([], 0)), ("sum_line", (None, 0)), ("sum_line", (["a"], 0)),
    ("halve_line", (8, 2)), ("halve_line", (0, 2)), ("halve_line", (X(), 2)), ("halve_line", (3, 0)),
    ("skip_line", ([1, 2], 0)), ("skip_line", ([], 0)), ("skip_line", (None, 0)),
    ("read_seen", (2,)), ("set_seen", (2,)), ("read_seen", (3,)), ("read_seen", (X(),)), ("set_seen", ("s",)),
    ("drop_seen", (1,)), ("read_seen", (3,)), ("drop_seen", (1,)), ("set_seen", (4,)),
    ("read_limit", (1,)), ("read_limit", ("s",)),
    ("read_late", (1,)), ("read_late", (0,)), ("read_late", (X(),)), ("set_late", (2,)), ("read_late", (1,)),
    ("read_late", ("s",)),
    ("counter", (1,)), ("counter", (None,)), ("use_counter", (1, 2)), ("use_counter", (None, 2)),
    ("use_counter", (X(add=X()), 2)), ("use_counter", (1, "s")), ("use_counter", (1, X(add=X()))), ("use_counter", (1, X(add=X(mul=1)))),
    ("use_counter", (X(add=X(mul=1)), 2)),
    ("late_cell", (1,)), ("late_cell", (0,)), ("late_cell", ("s",)), ("late_cell", (X(),)),
    ("late_cell", (X(bool=True, add=X()),)),
    ("use_box", (1, 2, 3)), ("use_box", ("s", 2, 3)), ("use_box", (1, 2, None)), ("use_box", (1, None, 3)),
    ("use_box", (X(add={0: 0}), 2, 3)), ("use_box", (X(add={0: 5, 1: X()}), 2, 3)),
    ("grow_box", (1, 2)), ("grow_box", (1, "s")), ("grow_box", ("s", 2)), ("grow_box", (1, X(add=X()))),
    ("grow_box", (1, X(add=X(mul=1, add=X())))), ("use_box", (1, X(add=X()), 3)),
    ("box_input", (Box(2), 3)), ("box_input", (Box(2), None)), ("box_input", (None, 3)),
    ("put_on", (Box(1), 2)), ("put_on", (1, 2)),
]
