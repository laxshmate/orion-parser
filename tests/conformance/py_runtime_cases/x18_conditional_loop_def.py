import sys

if sys.version_info >= (3,):
    def f():
        return 3
else:
    def f():
        return 2

fs = []
for i in range(2):
    def g(i=i):
        return i
    fs.append(g)

def main():
    return f(), [h() for h in fs], g()
