def f():
    return 1

def g():
    return 2

def use(f=g):
    return f()

def use2():
    f = g
    return f()

def use3():
    def f():
        return 3
    return f()

def main():
    return use(), use2(), use3()
