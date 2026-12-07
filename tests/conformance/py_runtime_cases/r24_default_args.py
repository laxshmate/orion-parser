"""Default values evaluated at def time call a function in the enclosing scope."""


def base():
    return 7


def offset(x, extra=base()):
    return x + extra


def main():
    return offset(1) + offset(1, 2)
