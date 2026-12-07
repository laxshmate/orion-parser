"""Lambdas bound to names and passed as arguments."""


def scale(values, factor):
    return [factor(v) for v in values]


def main():
    triple = lambda x: x * 3
    return scale([1, 2], triple), scale([1], lambda y: y + 1)
