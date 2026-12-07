"""super() calls to the base class."""


class Base:
    def __init__(self, value):
        self.value = value

    def total(self):
        return self.value


class Child(Base):
    def __init__(self, value, extra):
        super().__init__(value)
        self.extra = extra

    def total(self):
        return super().total() + self.extra


def main():
    return Child(1, 2).total()
