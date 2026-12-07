from base import Base


class Child(Base):
    def hook(self):
        return 10


class GrandChild(Child):
    def common(self):
        return super().common() + 100
