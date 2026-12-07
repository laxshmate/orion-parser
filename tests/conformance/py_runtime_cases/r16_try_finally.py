"""Calls in try / except / finally and a return through finally."""


def risky(x):
    if x < 0:
        raise ValueError(x)
    return x


def cleanup():
    return 0


def guarded(x):
    try:
        return risky(x)
    except ValueError:
        return -1
    finally:
        cleanup()


def main():
    return guarded(1) + guarded(-1)
