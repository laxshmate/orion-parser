"""Direct and mutual recursion."""


def fact(n):
    if n <= 1:
        return 1
    return n * fact(n - 1)


def is_even(n):
    return True if n == 0 else is_odd(n - 1)


def is_odd(n):
    return False if n == 0 else is_even(n - 1)


def main():
    return fact(4), is_even(4)
