def g():
    return 2

def main():
    def f():
        return 1
    def inner():
        nonlocal f
        f = g
    a = f()
    inner()
    return a + f()
