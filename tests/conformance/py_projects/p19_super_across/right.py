from base import A


class C(A):
    def m(self):
        return "C" + super().m()
