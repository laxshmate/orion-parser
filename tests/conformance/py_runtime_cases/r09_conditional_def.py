"""A def chosen by a condition: two defs bound to the same name."""

FAST = True

if FAST:
    def compute(x):
        return x + 1
else:
    def compute(x):
        return x - 1


def main():
    return compute(1)
