def f():
    return 1

def g():
    return 2

exec("f = g")

def main():
    return f()
