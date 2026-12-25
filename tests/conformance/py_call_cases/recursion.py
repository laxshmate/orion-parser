def self_rec(n):
    return self_rec(n - 1) if n else 0


def ping(n):
    return pong(n)


def pong(n):
    return ping(n)


def t1(n):
    return t2(n)


def t2(n):
    return t3(n)


def t3(n):
    return t1(n)


def mixed(n):
    helper()
    return mixed(n - 1)


def helper():
    pass


def twice():
    helper()
    helper()


class C:
    def m(self, n):
        return self.m(n - 1) if n else self.k()

    def k(self):
        return self.m(0)


def outer(n):
    def inner(m):
        return inner(m - 1) + outer(m)
    return inner(n)


def fact(n):
    return n * fact(n - 1) * fact(n - 1) if n > 1 else 1


def walk(tree):
    for child in tree:
        walk(child)
    walk(tree[:0])
    return sorted(tree, key=walk)


def a3(n):
    a3(n)
    return b3(n)


def b3(n):
    return a3(n) if n else c3(n)


def c3(n):
    return a3(n) + b3(n) + c3(n)


class Node:
    def visit(self, depth):
        if depth:
            self.visit(depth - 1)
        self.leave(depth)

    def leave(self, depth):
        return self.visit(0) if depth else None


def lambdas(n):
    step = lambda k: lambdas(k - 1)
    return [lambdas(i) for i in range(n)] and step(n)
