class Base:
    def template(self):
        return self.hook() + self.common()

    def hook(self):
        return 0

    def common(self):
        return 1
