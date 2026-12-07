"""A decorator that wraps a function: calling the name runs the wrapper."""


def logged(func):
    def wrapper(*args):
        return func(*args)
    return wrapper


@logged
def square(x):
    return x * x


def main():
    return square(4)
