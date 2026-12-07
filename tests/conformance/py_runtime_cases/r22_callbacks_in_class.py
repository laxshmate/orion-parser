"""Bound methods stored and called later."""


class Button:
    def __init__(self, handler):
        self.handler = handler

    def click(self):
        return self.handler()


class Screen:
    def on_ok(self):
        return "ok"

    def build(self):
        return Button(self.on_ok)


def main():
    return Screen().build().click()
