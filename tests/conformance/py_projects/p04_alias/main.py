import pkg.mod
import pkg.mod as m
from pkg import mod as mm


def main():
    return pkg.mod.value() + m.value() + mm.Box().size()
