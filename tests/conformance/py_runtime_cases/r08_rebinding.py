"""A name rebound to another function at module level."""


def first():
    return 1


def second():
    return 2


handler = first


def use_handler():
    return handler()


def main():
    global handler
    a = use_handler()
    handler = second
    return a + use_handler()
