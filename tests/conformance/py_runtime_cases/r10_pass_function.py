"""Functions passed as arguments and called by the callee."""


def apply(fn, value):
    return fn(value)


def inc(x):
    return x + 1


def main():
    a = apply(inc, 1)
    b = list(map(inc, [1, 2]))
    c = sorted([3, 1, 2], key=inc)
    return a, b, c
