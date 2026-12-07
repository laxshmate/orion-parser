try:
    from fast_impl_missing import speed
except ImportError:
    from slow import speed


def main():
    return speed()
