from left import B
from right import C


class D(B, C):
    pass


def main():
    return D().m()
