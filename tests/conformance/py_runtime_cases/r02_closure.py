"""Closures: an inner function returned and called later."""


def make_counter(start):
    count = start

    def step():
        nonlocal count
        count += 1
        return count

    return step


def main():
    counter = make_counter(10)
    counter()
    return counter()
