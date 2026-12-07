from ..b import f
from . import c
from .c import g as gee


def compute():
    return f(c.g()) + gee()
