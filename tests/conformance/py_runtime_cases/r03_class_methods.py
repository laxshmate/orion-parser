"""A class with __init__ and methods calling each other through self."""


class Account:
    def __init__(self, balance):
        self.balance = balance

    def deposit(self, amount):
        self.balance = self.balance + amount
        return self.report()

    def report(self):
        return self.balance


def main():
    account = Account(5)
    account.deposit(3)
    return account.report()
