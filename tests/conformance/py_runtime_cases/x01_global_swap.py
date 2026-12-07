def f():
    return 1

def g():
    return 2

def swap():
    global f
    f = g

def main():
    a = f()
    swap()
    return a + f()
