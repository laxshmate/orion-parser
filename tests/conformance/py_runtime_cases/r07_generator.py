"""A generator function consumed by a for loop and by sum()."""


def numbers(limit):
    n = 0
    while n < limit:
        yield n
        n += 1


def double(x):
    return x * 2


def main():
    total = 0
    for value in numbers(3):
        total += double(value)
    return total + sum(numbers(2))
