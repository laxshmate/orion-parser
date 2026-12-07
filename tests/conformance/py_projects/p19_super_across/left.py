from base import A


class B(A):
    def m(self):
        return "B" + super().m()
