def make_adder(n):
    def add(x):
        return x + n
    return add

def fact(n):
    return 1 if n <= 1 else n * fact(n - 1)

def even(n):
    return True if n == 0 else odd(n - 1)

def odd(n):
    return False if n == 0 else even(n - 1)

def outer():
    def inner(k):
        return k if k == 0 else inner(k - 1)
    return inner(3)

def main():
    add5 = make_adder(5)
    return add5(1), fact(4), even(4), outer()
