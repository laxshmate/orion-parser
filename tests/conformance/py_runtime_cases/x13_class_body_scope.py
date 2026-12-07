def f():
    return "global"

class C:
    def f(self):
        return "method"
    def m(self):
        return f()
    r = f(None)
    def n(self):
        return self.f()

class D(C):
    def f(self):
        return "D"

def main():
    return C().m(), D().n(), C().n()
