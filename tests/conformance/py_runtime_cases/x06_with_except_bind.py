import contextlib

def f():
    return 1

def g():
    return 2

@contextlib.contextmanager
def cm():
    yield g

with cm() as f:
    pass

def h():
    return 3

try:
    raise ValueError
except ValueError as h:
    pass

def k():
    return 4

def main():
    r = f()
    try:
        k()
    except Exception:
        pass
    return r
