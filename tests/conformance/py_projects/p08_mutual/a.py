import b


def ping(n):
    return b.pong(n - 1) if n > 0 else 0
