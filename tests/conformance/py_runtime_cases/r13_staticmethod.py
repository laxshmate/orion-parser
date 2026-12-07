"""Static and class methods called through the class and the instance."""


class Tools:
    @staticmethod
    def clamp(x):
        return max(0, x)

    @classmethod
    def make(cls):
        return cls()

    def run(self):
        return Tools.clamp(-1) + self.clamp(2)


def main():
    return Tools.make().run()
