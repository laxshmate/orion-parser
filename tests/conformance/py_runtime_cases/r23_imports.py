"""Calls into the standard library through import forms."""

import os.path
from functools import reduce
import math as m


def combine(a, b):
    return a + b


def main():
    return os.path.join("a", "b"), reduce(combine, [1, 2, 3]), m.floor(2.5)
