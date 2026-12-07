from models import Store


def use(store: Store):
    return store.count()


def main():
    store = Store()
    store.add(1)
    Store().add(2)
    return use(store)
