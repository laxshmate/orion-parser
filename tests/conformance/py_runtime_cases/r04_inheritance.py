"""Inheritance: a base method calls an overridden method through self."""


class Shape:
    def area(self):
        return 0

    def describe(self):
        return self.area() * 2


class Square(Shape):
    def __init__(self, side):
        self.side = side

    def area(self):
        return self.side * self.side


def main():
    return Square(3).describe() + Shape().describe()
