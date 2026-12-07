def main():
    from lazy import load
    import lazy
    return load("a") + lazy.load("b")
