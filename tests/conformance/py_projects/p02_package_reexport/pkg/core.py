class Engine:
    def __init__(self, speed):
        self.speed = speed

    def start(self):
        return run(self.speed)


def run(speed):
    return speed * 2
