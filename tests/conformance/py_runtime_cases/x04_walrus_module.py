def f():
    return 1

def g():
    return 2

[f := g for _ in [0]]

def main():
    return f()
