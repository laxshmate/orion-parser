"""A context manager class used in a with statement."""


class Box:
    def __init__(self):
        self.items = []

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        return False

    def put(self, item):
        self.items.append(item)


def main():
    with Box() as box:
        box.put(1)
    return box.items
