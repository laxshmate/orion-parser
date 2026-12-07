def f():
    return 1

def g():
    return 2

match g:
    case f:
        pass

def main():
    return f()
