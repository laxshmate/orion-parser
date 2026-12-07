class Meta(type):
    def __call__(cls, *a, **k):
        return "singleton"

class S(metaclass=Meta):
    def __init__(self):
        self.x = 1

class N:
    def __new__(cls):
        return 42
    def __init__(self):
        raise RuntimeError

def main():
    return S(), N()
