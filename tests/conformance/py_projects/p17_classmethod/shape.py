class Shape:
    @classmethod
    def unit(cls):
        return cls(1)

    @staticmethod
    def describe():
        return "shape"

    def __init__(self, size):
        self.size = size

    def grow(self):
        return Shape.describe() + str(self.size)
