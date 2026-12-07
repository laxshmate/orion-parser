class V:
    def __init__(self, x):
        self.x = x
    def __add__(self, o):
        return V(self.x + o.x)
    def __eq__(self, o):
        return self.x == o.x
    def __hash__(self):
        return 0
    def __getitem__(self, k):
        return k
    def __call__(self, y):
        return y
    def __getattr__(self, name):
        return lambda: name
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def __iter__(self):
        return iter([1])
    def __len__(self):
        return 1
    def __bool__(self):
        return True
    def __repr__(self):
        return "V"

def main():
    a = V(1)
    b = a + V(2)
    c = b == a
    d = a[3]
    e = a(4)
    f = a.zzz()
    with a as w:
        pass
    for i in a:
        pass
    n = len(a)
    if a:
        pass
    s = repr(a)
    return c, d, e, f, n, s
