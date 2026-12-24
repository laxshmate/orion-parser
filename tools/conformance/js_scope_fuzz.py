"""Random programs about scopes, for check_js_names.py (files acorn rejects are left out there).

    python tools/conformance/js_scope_fuzz.py OUT.json [--count 2000] [--seed 1]

A few names (so that they collide) in every construct that makes a scope, declares or uses a name.
"""
import argparse
import json
from pathlib import Path
import random

NAMES = ["a", "b", "f", "g", "arguments", "x"]


class Program:
    def __init__(self, rng, module, dynamic, limit):
        self.limit = limit
        self.rng, self.module, self.dynamic = rng, module, dynamic
        self.depth = 0
        self.private = []

    def name(self):
        return self.rng.choices(NAMES, [6, 6, 5, 5, 0 if self.module else 1, 3])[0]

    def pick(self, *options):
        return self.rng.choice(options)()

    def pattern(self, target=False):
        name = self.name
        if self.rng.random() < 0.7:
            return name()
        return self.pick(
            lambda: f"[{name()}, {name()} = {self.expr()}]", lambda: f"{{ {name()}, k: {name()} }}",
            lambda: f"{{ {name()} = {self.expr()}, [{self.expr()}]: {name()} }}", lambda: f"[, ...{name()}]",
            lambda: f"{{ k: [{name()}], ...{name()} }}")

    def params(self):
        out = [self.pattern() + (f" = {self.expr()}" if self.rng.random() < 0.3 else "")
               for _ in range(self.rng.choice((0, 0, 1, 1, 2, 3)))]
        return ", ".join(out)

    def body(self):
        strict = "'use strict'; " if self.rng.random() < 0.08 else ""
        return "{ " + strict + self.statements() + " }"

    def expr(self):
        self.depth += 1
        try:
            if self.depth > self.limit or self.rng.random() < 0.45:
                return self.name()
            name, expr = self.name, self.expr
            options = [
                lambda: f"({expr()} + {expr()})", lambda: f"{name()}({expr()})", lambda: f"({name()} = {expr()})",
                lambda: f"(() => {expr()})()", lambda: f"(({self.params()}) => {expr()})", lambda: f"({name()} => {self.body()})",
                lambda: f"(function ({self.params()}) {self.body()})", lambda: f"(function {name()}({self.params()}) {self.body()})",
                lambda: f"typeof {name()}", lambda: f"({name()} += {expr()})", lambda: f"{name()}++",
                lambda: f"({{ {name()}, m() {self.body()}, k: {expr()}, [{expr()}]: 1 }})", lambda: f"`${{{expr()}}}`",
                lambda: f"({self.pattern()} = {expr()})".replace("({", "({", 1), lambda: f"(class {self.class_tail(name())})",
                lambda: f"(class {self.class_tail('')})", lambda: f"({name()} ??= {expr()})", lambda: f"({expr()}, {expr()})",
                lambda: f"{name()}?.[{expr()}]", lambda: f"({expr()} ? {expr()} : {expr()})", lambda: f"new {name()}({expr()})",
                lambda: f"{name()}.{name()}"]
            if self.private:
                options += [lambda: f"{name()}.#{self.rng.choice(self.private)}"] * 2
            if self.dynamic:
                options += [lambda: f"eval({expr()})"] * 2
            return self.rng.choice(options)()
        finally:
            self.depth -= 1

    def class_tail(self, name):
        rng = self.rng
        heritage = f" extends ({self.expr()})" if rng.random() < 0.3 else ""
        own = rng.sample(["p", "q"], rng.randrange(3))
        before = self.private
        self.private = before + own
        members = [rng.choice((f"#{p};", f"#{p}() {self.body()}", f"static #{p} = {self.expr()};", f"get #{p}() {self.body()}",
                               f"static #{p}() {self.body()}")) for p in own]
        for _ in range(rng.randrange(3)):
            members.append(self.pick(
                lambda: f"m({self.params()}) {self.body()}", lambda: f"s = {self.expr()};",
                lambda: f"static t = {self.expr()};", lambda: f"[{self.expr()}]() {self.body()}",
                lambda: "static { " + self.statements() + " }", lambda: f"constructor({self.params()}) {self.body()}"))
        self.private = before
        return f"{name}{heritage} {{ {' '.join(members)} }}"

    def statements(self):
        return " ".join(self.statement() for _ in range(self.rng.randrange(1, 4)))

    def block(self):
        return "{ " + self.statements() + " }"

    def statement(self):
        self.depth += 1
        try:
            name, expr = self.name, self.expr
            if self.depth > self.limit:
                return f"{name()};"
            kind = self.rng.choice(("var", "let", "const"))
            options = [
                lambda: f"{expr()};" if True else "", lambda: f"var {self.pattern()} = {expr()};", lambda: f"var {name()};",
                lambda: f"let {self.pattern()} = {expr()};", lambda: f"let {name()};", lambda: f"const {name()} = {expr()};",
                lambda: f"function {name()}({self.params()}) {self.body()}", lambda: f"function {name()}({self.params()}) {self.body()}",
                lambda: f"async function {name()}() {self.body()}", lambda: f"class {self.class_tail(name())}",
                self.block, self.block, lambda: f"if ({expr()}) {self.block()} else {self.block()}",
                lambda: f"if ({expr()}) function {name()}() {self.body()}",
                lambda: f"for ({kind} {name()} = {expr()}, {name()} = 1; {expr()}; {expr()}) {self.block()}",
                lambda: f"for ({kind} {self.pattern()} of {expr()}) {self.block()}",
                lambda: f"for ({kind} {name()} in {expr()}) {self.block()}", lambda: f"for ({name()} of {expr()}) {self.block()}",
                lambda: f"switch ({expr()}) {{ case {expr()}: {self.statements()} default: {self.statements()} }}",
                lambda: f"try {self.block()} catch ({name()}) {self.block()}",
                lambda: f"try {self.block()} catch ({self.pattern()}) {self.block()} finally {self.block()}",
                lambda: f"{name()}: {self.block()}", lambda: f"while ({expr()}) {self.block()}"]
            if self.dynamic and not self.module:
                options += [lambda: f"with ({expr()}) {self.block()}"] * 2
            text = self.rng.choice(options)()
            return "(" + text[:-1] + ");" if text.startswith(("{ a", "{ b", "{ f", "{ g", "{ k", "function", "class")) \
                and text.endswith(";") else text
        finally:
            self.depth -= 1


def program(rng, limit, dynamic):
    module = rng.random() < 0.15
    maker = Program(rng, module, not module and rng.random() < dynamic, limit)
    shape = rng.random()
    text = " ".join(maker.statement() for _ in range(rng.randrange(1, 5)))
    if shape < 0.6 and not module:
        text = f"(function ({maker.params()}) {{ {text} }});"
    elif module and shape < 0.6:
        text += " export { a }; import { b as x } from 'm';"
    return text, "module" if module else rng.choice(("script", "script", "commonjs"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    parser.add_argument("--count", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--depth", type=int, default=6)
    parser.add_argument("--dynamic", type=float, default=0.3, help="how many of the programs can have eval / with")
    args = parser.parse_args()
    rng = random.Random(args.seed)
    cases = []
    for number in range(args.count):
        source, goal = program(rng, args.depth, args.dynamic)
        cases.append({"name": f"fuzz-{args.seed}-{number}", "path": "", "source": source, "goal": goal})
    Path(args.out).write_text(json.dumps(cases), encoding="utf-8")
    print(len(cases), "cases")
