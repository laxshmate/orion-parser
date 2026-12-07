"""A property getter and a method that uses it."""


class Temperature:
    def __init__(self, celsius):
        self.celsius = celsius

    @property
    def fahrenheit(self):
        return self.convert(self.celsius)

    def convert(self, c):
        return c * 9 / 5 + 32


def main():
    return Temperature(100).fahrenheit
