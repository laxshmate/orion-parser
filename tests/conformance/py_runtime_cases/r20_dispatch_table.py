"""Functions called through a dict and through getattr (dynamic calls)."""


def on_add(a, b):
    return a + b


def on_sub(a, b):
    return a - b


TABLE = {"add": on_add, "sub": on_sub}


class Ops:
    def mul(self, a, b):
        return a * b


def main():
    ops = Ops()
    return TABLE["add"](1, 2) + getattr(ops, "mul")(2, 3) + TABLE["sub"](5, 1)
