from pkg import Engine, run


def main():
    engine = Engine(3)
    return engine.start() + run(1)
