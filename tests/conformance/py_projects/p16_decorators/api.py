from deco import logged


@logged
def call(x):
    return x * 5
