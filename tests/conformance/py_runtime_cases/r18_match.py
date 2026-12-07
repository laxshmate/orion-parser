"""match / case with calls in the guard and the bodies."""


def small(n):
    return n < 10


def label(n):
    return "n" + str(n)


def classify(value):
    match value:
        case 0:
            return "zero"
        case int() as n if small(n):
            return label(n)
        case [first, *rest]:
            return label(first + len(rest))
        case _:
            return "other"


def main():
    return [classify(v) for v in (0, 3, [1, 2], "x")]
