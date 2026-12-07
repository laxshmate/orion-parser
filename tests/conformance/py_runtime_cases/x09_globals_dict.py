def f():
    return 1

def g():
    return 2

globals()["f"] = g

def h():
    return 3

import sys
setattr(sys.modules[__name__], "h", g)

def main():
    return f(), h()
