"""Walrus, global counters and a nested function using a global."""

COUNT = 0


def bump():
    global COUNT
    COUNT += 1
    return COUNT


def collect(values):
    return [y for x in values if (y := bump() + x) > 1]


def main():
    return collect([0, 1, 2])
