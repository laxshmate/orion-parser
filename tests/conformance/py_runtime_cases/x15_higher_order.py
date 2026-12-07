import functools

def sq(x):
    return x * x

def key(x):
    return -x

def red(a, b):
    return a + b

def gen():
    yield sq(2)
    yield sq(3)

table = {"a": sq, "b": key}

class O:
    def meth(self):
        return 1

def main():
    a = list(map(sq, [1, 2]))
    b = sorted([1, 2], key=key)
    c = functools.reduce(red, [1, 2, 3])
    d = list(gen())
    e = table["a"](3)
    f = getattr(O(), "meth")()
    g = [sq(i) for i in range(2)]
    h = (lambda: sq(5))()
    p = functools.partial(sq, 3)()
    return a, b, c, d, e, f, g, h, p
