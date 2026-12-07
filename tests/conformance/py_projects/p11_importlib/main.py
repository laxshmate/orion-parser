import importlib


def main():
    plugin = importlib.import_module("plugins.alpha")
    return plugin.run()
