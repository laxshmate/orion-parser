class A:
    def m(self):
        return "A"
    def call(self):
        return self.m()

class B(A):
    def m(self):
        return "B" + super().m()

class C(A):
    def m(self):
        return "C" + super().m()

class D(B, C):
    pass

class E:
    @classmethod
    def make(cls):
        return cls.build()
    @classmethod
    def build(cls):
        return "E"
    @staticmethod
    def st():
        return "st"
    @property
    def prop(self):
        return self.st()

class F(E):
    @classmethod
    def build(cls):
        return "F"

def main():
    return D().call(), F.make(), E().prop, E.st()
