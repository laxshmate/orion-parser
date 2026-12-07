"""Calls inside comprehensions of all kinds."""


def weight(x):
    return x * 10


def keep(x):
    return x % 2 == 0


def main():
    items = [1, 2, 3, 4]
    a = [weight(x) for x in items if keep(x)]
    b = {x: weight(x) for x in items}
    c = {weight(x) for x in items}
    d = sum(weight(x) for x in items)
    return a, b, c, d
