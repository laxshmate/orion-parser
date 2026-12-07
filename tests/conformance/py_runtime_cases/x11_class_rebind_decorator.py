import functools

def deco(fn):
    @functools.wraps(fn)
    def wrapper(*a):
        return fn(*a) + 1
    return wrapper

def plain(x):
    return x

plain = deco(plain)

class C:
    pass

def make():
    return 5

C = make

def main():
    return plain(1), C()
