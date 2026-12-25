class C:
    def a(self, /):
        return self.b()      # KNOWN (check_py_calls): not resolved while ``self`` is positional-only

    def b(self):
        return 1
