def f():
    return 1

def g():
    return 2

class K:
    f = g
    def m(self):
        return f()

class L:
    f = staticmethod(g)
    x = f()

def main():
    return K().m(), L.x
