"""Plain functions calling each other."""


def add(a, b):
    return a + b


def twice(x):
    return add(x, x)


def main():
    total = 0
    for i in range(3):
        total = add(total, twice(i))
    return total
