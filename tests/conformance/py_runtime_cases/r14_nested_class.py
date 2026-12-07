"""A class defined inside a function and a method calling a closure variable."""


def build(offset):
    def shift(x):
        return x + offset

    class Point:
        def __init__(self, x):
            self.x = shift(x)

        def moved(self):
            return shift(self.x)

    return Point(1).moved()


def main():
    return build(2)
