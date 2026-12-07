class Store:
    def __init__(self):
        self.items = []

    def add(self, item):
        self.items.append(item)
        return self

    def count(self):
        return len(self.items)
