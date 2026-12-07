def f():
    return 1

def g():
    return 2

f: "callable" = g

def h():
    return 3

class Wrap:
    def __init__(self, fn):
        self.fn = fn
    def __call__(self):
        return 30
    def __iadd__(self, other):
        return self

h = Wrap(h)
h += 0

def main():
    return f(), h()
