"""Random Java files for check_java_names.py: few names, used in many places and name spaces.

    python tools/conformance/java_scope_fuzz.py --jdk "$ORION_JDK" [--seed 1] [--count 500] [--kind names|types|supers|assign|constants]

Five kinds: ``names`` (scopes, inheritance, pattern variables, types), ``types`` (type variables, member types and local
types of one name, in static and other places, in headers), ``supers`` (``X.super`` beside other types called X),
``assign`` (effectively final) and ``constants`` (constant expressions).  Files javac rejects are counted and left out; for the others the graph must agree with javac.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import random
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "src"), str(HERE)]

import check_java_names as names  # noqa: E402
from orionparser.languages.java.pipeline import JavaPipeline  # noqa: E402

VARS = "abcd"
TYPES = ("X", "Y", "Z", "Entry")
OUTSIDE = ("java.util.AbstractMap<Object, Object>", "java.util.HashMap", "java.util.AbstractList<Object>", "Thread")


class Names:
    """Every name is declared in the outermost class, so that a use always means something."""

    def __init__(self, rng):
        self.rng = rng
        self.number = 0
        self.fuel = 150                 # what is made after that is simple

    def spent(self):
        self.fuel -= 1
        return self.fuel < 0

    def fresh(self, prefix="n"):
        self.number += 1
        return f"{prefix}{self.number}"

    def var(self):
        return self.rng.choice(VARS)

    def type(self):
        return self.rng.choice(TYPES)

    def file(self):
        members = [f"Object {v};" for v in VARS] + [f"class {t} {{ {self.members(1)} }}" for t in TYPES]
        self.rng.shuffle(members)
        return ("class P { Object a; private Object b; class X { Object c; } private class Y { } }\nclass Q extends P { Object b; class Z { } }\n"
                "interface I { Object d = null; class X { } default void m() { } }\n"
                f"class A {{ Object o; void u(Object... x) {{ }} boolean t(Object... x) {{ return true; }}\n {' '.join(members)}\n {self.members(0)} }}\n")

    def members(self, depth):
        return "\n".join(self.member(depth) for _ in range(self.rng.randrange(1, 4)))

    def member(self, depth):
        rng = self.rng
        if self.spent():
            return ""
        what = rng.randrange(8)
        if what == 0:
            return f"Object {self.fresh('f')} = {self.expression(depth)};"
        if what == 1 and depth < 3:
            v = self.var()
            return f"Object {v} = {self.expression(depth)};" if depth else ""
        if what == 2 and depth < 3:
            return self.nested(depth, self.fresh("C") if depth == 0 or rng.random() < 0.5 else self.type())
        if what == 3:
            return f"{{ {self.statements(depth, set())} }}"
        if what == 4:
            return f"{self.type()} {self.fresh('g')};"
        return self.method(depth)

    def nested(self, depth, name):
        rng = self.rng
        head = rng.choice(["", "", f" extends {self.type()}", " extends P", " extends Q", f" extends {rng.choice(OUTSIDE)}", " implements I",
                           " extends P implements I", f" extends java.util.ArrayList<{self.type()}>"])
        params = rng.choice(["", "", "", "<X>", "<Y extends Object>", f"<{self.fresh('T')} extends {self.type()}>"])
        return f"abstract class {name}{params}{head} {{ {self.members(depth + 1)} }}"

    def method(self, depth):
        rng = self.rng
        taken = set()
        params = []
        for _ in range(rng.randrange(3)):
            v = self.var()
            if v not in taken:
                taken.add(v)
                params.append(f"Object {v}")
        generic = rng.choice(["", "", "", "<X> ", "<Entry> ", "<Z extends Object> "])
        return f"{generic}void {self.fresh('m')}({', '.join(params)}) {{ {self.statements(depth, taken)} }}"

    def statements(self, depth, taken, inside=()):
        return " ".join(self.statement(depth, taken, inside) for _ in range(self.rng.randrange(1, 5)))

    def condition(self, depth, taken, level=0):
        rng = self.rng
        what = 0 if self.spent() else rng.randrange(8 if level < 3 else 4)
        if what in (0, 1, 2):
            free = [v for v in VARS if v not in taken]
            if not free:
                return f"t({self.var()})"
            v = rng.choice(free)
            taken.add(v)
            return f"o instanceof {rng.choice(['String', 'Integer', 'CharSequence'])} {v}"
        if what == 3:
            return f"t({self.expression(depth, taken)})"
        if what == 4:
            return f"!({self.condition(depth, taken, level + 1)})"
        if what == 5:
            return f"({self.condition(depth, taken, level + 1)} ? {self.condition(depth, taken, level + 1)} : {self.condition(depth, taken, level + 1)})"
        return f"({self.condition(depth, taken, level + 1)} {rng.choice(['&&', '||'])} {self.condition(depth, taken, level + 1)})"

    def end(self, inside):
        ends = ["return;", "throw null;", "{ return; }", "{ u(o); return; }", "try { return; } finally { }", "while (true) { }",
                "{ if (t()) return; else throw null; }", "switch (1) { default: return; }", "synchronized (this) { return; }"]
        if "loop" in inside:
            ends += ["break;", "continue;", "{ break; }"]
        return self.rng.choice(ends)

    def statement(self, depth, taken, inside=()):
        rng = self.rng
        what = 0 if self.spent() else rng.randrange(20)
        sub = lambda *more: self.statements(depth, set(taken), (*inside, *more))  # noqa: E731
        if what < 4:
            return f"u({self.expression(depth, taken)}, {self.var()});"
        if what == 4:
            v = self.var()
            if v in taken:
                return f"u({v});"
            taken.add(v)
            return rng.choice([f"Object {v} = {self.expression(depth, taken)};", f"var {v} = new Object();", f"final Object {v} = {self.var()};"])
        if what == 5:
            return f"{{ {sub()} }}"
        if what in (6, 7):
            return f"if ({self.condition(depth, taken)}) {{ {sub()} }}" + rng.choice(["", f" else {{ {sub()} }}", f" else {self.end(inside)}"])
        if what in (8, 9, 10):
            return f"if ({self.condition(depth, taken)}) {self.end(inside)}" + rng.choice(["", f" else {{ {sub()} }}"])
        if what == 11:
            return f"while ({self.condition(depth, taken)}) {{ {sub('loop')} {rng.choice(['', 'if (t()) break;'])} }}"
        if what == 12:
            return f"do {{ {sub('loop')} }} while ({self.condition(depth, taken)});"
        if what == 13:
            v = self.rng.choice([v for v in VARS if v not in taken] or ["e2"])
            return rng.choice([f"for (Object {v} : new Object[] {{ {self.var()} }}) {{ {sub('loop')} }}",
                               f"for (; {self.condition(depth, taken)}; u({self.var()})) {{ {sub('loop')} }}",
                               f"for (Object {v} = {self.var()}; t({self.var()}); u({self.var()})) u({self.var()});"])
        if what == 14 and depth < 3:
            return self.nested(depth, self.type())
        if what == 15:
            return f"{self.type()} {self.fresh()} = null;"
        if what == 16:
            return f"try {{ {sub()} }} catch (RuntimeException {self.fresh('x')}) {{ {sub()} }}" + rng.choice(["", f" finally {{ {sub()} }}"])
        if what == 17:
            if rng.random() < 0.5:
                return f"switch (o.hashCode()) {{ case 1: {sub()} case 2: {sub()} break; default: {sub()} }}"
            v = self.rng.choice([v for v in VARS if v not in taken] or ["e1"])
            return (f"switch (o) {{ case String {v} when {self.condition(depth, taken)} -> {{ {sub()} }} case Integer {self.fresh('y')} -> u({self.var()}); "
                    f"default -> {{ {sub()} }} }}")
        if what == 18:
            label = self.fresh("L")
            return f"{label}: {self.statement(depth, taken, inside)}"
        return f"u({self.expression(depth, taken)});"

    def expression(self, depth, taken=()):
        taken = set(taken)
        rng = self.rng
        what = 0 if self.spent() else rng.randrange(16)
        if what < 7:
            return self.var()
        if what == 7:
            return f"this.{self.var()}"
        if what == 8 and depth < 3:
            return f"new {rng.choice(['P', 'Q', 'I', 'Object', 'Thread', 'java.util.AbstractMap.SimpleEntry<Object, Object>'])}({''}) {{ {self.members(depth + 1)} }}"
        if what == 9 and depth < 3:
            v = self.rng.choice([v for v in VARS if v not in taken] or ["e3"])
            return f"(java.util.function.UnaryOperator<Object>) {v} -> {{ {self.statements(depth, {*taken, v})} return {self.var()}; }}"
        if what == 10:
            return f"(java.util.function.UnaryOperator<Object>) {self.rng.choice([v for v in VARS if v not in taken] or ["e4"])} -> {self.var()}"
        if what == 11:
            return f"({self.condition(depth, taken)} ? {self.var()} : {self.var()})"
        if what == 12:
            return f"{self.type()}.class"
        if what == 13:
            return f"(o instanceof {self.type()})"
        if what == 14:
            return f"A.this.{self.var()}"
        return self.var()


class Assign:
    """Local variables that are only assigned: every order javac accepts tells whether they are effectively final."""

    def __init__(self, rng):
        self.rng = rng
        self.labels = 0

    def file(self):
        return ("class A { static final boolean Y = true, N = false; boolean p, q; boolean t(int x) { return p; }\n" +
                "\n".join(f"void m{i}(int k) {{ int a, b, c, d = 0, e = 0; {self.statements(0, ())} }}" for i in range(3)) + "\n}\n")

    def assign(self):
        if self.rng.random() < 0.25:
            return self.rng.choice(["d++", "e--", "d += 1", "e = d", "d = e = 1", "k++", "k = 2"])
        return f"{self.rng.choice('abc')} = {self.rng.choice(['1', 'k', '(' + self.rng.choice('abc') + ' = 2)'])}"

    def condition(self, level=0):
        rng = self.rng
        what = rng.randrange(10 if level < 3 else 5)
        if what < 2:
            return rng.choice("pq")
        if what == 2:
            return rng.choice(["Y", "N", "true", "false", "!N"])
        if what < 5:
            return f"t({self.assign()})"
        if what == 5:
            return f"!({self.condition(level + 1)})"
        if what == 6:
            return f"({self.condition(level + 1)} ? {self.condition(level + 1)} : {self.condition(level + 1)})"
        return f"({self.condition(level + 1)} {rng.choice(['&&', '||', '&&', '||', '|'])} {self.condition(level + 1)})"

    def loop(self):
        """A condition that is not constant, so that the loop can end."""
        first = f"t({self.rng.choice([self.assign(), 'k'])})"
        return self.rng.choice([first, f"!{first}", f"({first} && {self.condition(1)})", f"({first} || {self.condition(1)})",
                                f"!({first} || {self.condition(1)})", f"({first} ? {self.condition(1)} : {self.condition(1)})"])

    def statements(self, depth, jumps, end=0.0):
        out = [self.statement(depth, jumps) for _ in range(self.rng.randrange(1, 5))]
        if self.rng.random() < end:             # what stands behind it would not be reachable
            out.append(self.rng.choice([*jumps, *jumps, "return;", "throw null;"]))
        return " ".join(out)

    def statement(self, depth, jumps):
        rng = self.rng
        what = rng.randrange(22)
        if what >= 18 and depth <= 3:
            return self.special(what, depth, jumps)
        if depth > 3 or what < 5 or what >= 18:
            return f"{self.assign()};"
        body = lambda *more, end=0.0: f"{{ {self.statements(depth + 1, (*jumps, *more), end)} }}"  # noqa: E731
        both = ("break;", "continue;")
        if what < 8:
            return f"if ({self.condition()}) {body(end=0.4)}" + rng.choice(["", f" else {body()}"])
        if what == 8:
            return f"while ({self.loop()}) {body(*both, end=0.4)}"
        if what == 9:
            return f"do {body(*both)} while ({self.loop()});"
        if what == 10:
            if rng.random() < 0.3:
                return f"for (;; {rng.choice(['', self.assign()])}) {{ if (p) {{ {self.statements(depth + 1, ())} break; }} {self.statements(depth + 1, (*jumps, *both), 0.4)} }}"
            return f"for ({rng.choice(['', self.assign()])}; {self.loop()}; {rng.choice(['', self.assign()])}) {body(*both, end=0.4)}"
        if what == 11:
            return f"for (int i{depth} : new int[{rng.choice(['k', '(' + self.assign() + ')'])}]) {body(*both, end=0.4)}"
        if what == 12:
            return f"try {body(end=0.3)} catch (RuntimeException x{depth}) {body()}" + rng.choice(["", f" finally {body()}"])
        if what == 13:
            return f"try {body()} finally {body()}"
        if what == 14:
            self.labels += 1
            label = f"L{self.labels}"
            if rng.random() < 0.5:
                return f"{label}: {{ {self.statements(depth + 1, (*jumps, f'break {label};'))} if ({self.condition()}) {{ {self.assign()}; break {label}; }} {self.statements(depth + 1, jumps)} }}"
            return f"{label}: while ({self.loop()}) {body(f'break {label};', f'continue {label};', *both, end=0.5)}"
        if what == 15:
            if rng.random() < 0.5:
                groups = " ".join(f"case {i}: {self.statements(depth + 1, (*jumps, 'break;'), 0.5)}" for i in range(rng.randrange(1, 4)))
                return f"switch (k) {{ {groups} {rng.choice(['', 'default: ' + self.statements(depth + 1, jumps)])} }}"
            rules = " ".join(f"case {i} -> {body('break;', end=0.4)}" for i in range(rng.randrange(1, 3)))
            return f"switch (k) {{ {rules} {rng.choice(['', 'default -> ' + body()])} }}"
        if what == 16:
            return (f"k = switch (k) {{ case 1 -> {{ {self.assign()}; if ({self.condition()}) {{ {self.assign()}; yield 4; }} {self.assign()}; yield 1; }} "
                    f"case 2 -> {rng.choice(['3', '(' + self.assign() + ')'])}; "
                    f"default -> {{ while ({self.loop()}) {{ {self.assign()}; if (p) yield 5; else break; }} yield 2; }} }};")
        return f"assert {self.condition()};" if rng.random() < 0.5 else f"synchronized (this) {body()}"


    def special(self, what, depth, jumps):
        """Variables that their own initializer assigns, and assignments no way leads to."""
        rng = self.rng
        self.labels += 1
        v = f"v{self.labels}"
        if what == 18:
            first = rng.choice([f"({v} = 1) + 1", f"({v} = 1)", f"{rng.choice(['p', 'N', 'Y'])} ? ({v} = 1) : 2", f"t({v} = 3) ? {v} : k",
                                f"({rng.choice(['p', 'N', 'Y'])} && t({v} = 1)) ? 1 : 2", "1"])
            return f"int {v} = {first}{rng.choice(['', '', f', {v}b = ({v}b = 1)'])};" + rng.choice(["", "", f" {v} = 2;", f" if (N) {v} = 2;"])
        body = lambda: f"{{ {self.statements(depth + 1, jumps)} }}"  # noqa: E731
        never = rng.choice([f"if (N) {{ {self.assign()}; }}", f"if (N) {body()}", f"if (!Y) {self.assign()};",
                            f"if (N) {{ try {body()} catch (RuntimeException {v}) {body()} finally {body()} }}",
                            f"if (N) {{ try {{ }} catch (RuntimeException {v}) {{ {self.assign()}; }} finally {{ {self.assign()}; }} }}",
                            f"if (switch (k) {{ case 1 -> N; default -> {rng.choice(['N', 'false', 'p'])}; }}) {{ {self.assign()}; }}"])
        if what == 19:
            return never
        after = rng.choice(["", f" {self.assign()};"])
        inner = f"{{ {never} {rng.choice(['', '', 'if (p) break;', 'if (p) continue;'])} }}"
        return rng.choice([f"while (t(k)) {inner}", f"for (; t(k); ) {inner}", f"do {inner} while (t(k));", f"for (int {v} : new int[k]) {inner}",
                           f"while (t(k)) {{ while (p) {inner} }}", f"{{ int {v}; while (p) {{ if (N) {v} = 1; }} {v} = 2; }}"]) + after


class TypeNames:
    """``T`` and ``U`` as type variables, member types and local types; used only where all of them can stand."""

    def __init__(self, rng):
        self.rng = rng
        self.number = 0
        self.fuel = 40

    def fresh(self):
        self.number += 1
        return f"n{self.number}"

    def type(self):
        return self.rng.choice("TTU")

    def variables(self, owned):
        """Type variables; nearly always only of names that the class declares as member types too, because javac rejects
        a static use of the others."""
        found = self.rng.choice(["", "", "<T>", "<U>", "<T, U>", "<T extends U, U>", f"<V{self.fresh()} extends T>"])
        return found if self.rng.random() < 0.04 or all(name in owned for name in "TU" if name in found) else ""

    def header(self, kind):
        """What follows the name: the uses in it are of the header."""
        of = self.rng.choice([f"{self.type()}", f"java.util.List<{self.type()}>", f"{self.type()}[]"])
        if self.rng.random() < 0.4:
            return ""
        if kind == "class":
            return self.rng.choice([f" extends java.util.ArrayList<{of}>", " extends P", f" extends G<{of}>", f" implements I<{of}>"])
        return f" extends I<{of}>" if kind == "interface" else f" implements I<{of}>"

    def file(self):
        own = self.own(0.95)
        return ("class P { static class T { } } class G<X> { } interface I<X> { }\n"
                f"class A{self.variables(own)} {{ {own} {self.members(0, True, own)} }}\n"
                + self.rng.choice(["", "class T { } class U { }\n", "class U { }\n"]))

    def own(self, chance):
        """The member types that a class declares itself."""
        return " ".join(f"{self.rng.choice(['static ', 'static ', 'static ', ''])}class {name} {{ }}" for name in "TU" if self.rng.random() < chance)

    def members(self, depth, instance, owned):
        return " ".join(self.member(depth, instance, owned) for _ in range(self.rng.randrange(1, 5)))

    def member(self, depth, instance, owned):
        rng = self.rng
        self.fuel -= 1
        static = rng.choice(["", "", "static "]) if instance else "static "
        what = rng.randrange(9) if self.fuel > 0 and depth < 4 else rng.randrange(2)
        if what == 0:
            return f"{static}{self.type()} {self.fresh()};"
        if what == 1:
            return f"{static}Object {self.fresh()} = ({self.type()}) null;"
        if what in (2, 3):
            return f"{static}{self.variables(owned)} {self.type()} {self.fresh()}({self.type()} a) {{ {self.code(depth + 1)} return null; }}"
        if what == 4:
            return f"{static}{{ {self.code(depth + 1)} }}"
        if what == 5:
            return f"Object {self.fresh()} = {self.expression(depth + 1)};"
        return self.declaration(depth, rng.choice(["static ", ""]) if instance else "")

    def declaration(self, depth, static=""):
        rng = self.rng
        kind = rng.choice(["class", "class", "class", "class", "interface", "record", "enum"])
        name = f"C{self.fresh()}"
        own = self.own(rng.choice([0, 0.5, 0.9, 1]))
        if kind == "class":
            return f"{static}class {name}{self.variables(own)}{self.header(kind)} {{ {own} {self.members(depth + 1, True, own)} }}"
        if kind == "interface":
            return f"interface {name}{self.variables(own)}{self.header(kind)} {{ {own} {self.type()} {self.fresh()}(); }}"
        if kind == "record":
            return f"record {name}{self.variables(own)}({self.type()} a){self.header(kind)} {{ {own} {self.members(depth + 1, False, own)} }}"
        return f"enum {name}{self.header(kind)} {{ X; {own} {self.members(depth + 1, True, own)} }}"

    def code(self, depth):
        return " ".join(self.statement(depth) for _ in range(self.rng.randrange(1, 4)))

    def statement(self, depth):
        rng = self.rng
        self.fuel -= 1
        what = rng.randrange(8) if self.fuel > 0 and depth < 5 else 0
        if what < 2:
            return f"{self.type()} {self.fresh()} = null;"
        if what < 5:
            return self.declaration(depth)
        if what == 5:
            return f"class {rng.choice('TU')} {{ }}" if rng.random() < 0.3 else f"{{ {self.code(depth + 1)} }}"
        return f"Object {self.fresh()} = {self.expression(depth + 1)};"

    def expression(self, depth):
        what = self.rng.randrange(4) if self.fuel > 0 and depth < 5 else 3
        if what == 0:
            return f"new {self.rng.choice(['Object', 'P', f'G<{self.type()}>', f'I<{self.type()}>'])}() {{ {self.members(depth + 1, True, "")} }}"
        if what == 1:
            return f"(Runnable) () -> {{ {self.code(depth + 1)} }}"
        if what == 2:
            return f"switch (1) {{ default -> {{ {self.code(depth + 1)} yield 1; }} }}"
        return f"({self.type()}) null"


class Supers:
    """``X.super`` in a class inside of X, with other types of the same simple name around."""

    NAMES = {"J": ("K.J", "L.J", "M.J"), "Runnable": ("java.lang.Runnable", "K.Runnable"), "Cloneable": ("java.lang.Cloneable", "K.Cloneable")}

    def __init__(self, rng):
        self.rng = rng
        self.number = 0

    def file(self):
        rng = self.rng
        name = self.name = rng.choice(["J", "J", "J", "Runnable", "Cloneable"])
        default = "default void m() { }"
        run = " default void run() { }" if name == "Runnable" else ""
        holder = rng.choice(["class", "interface"])
        one = (f"{holder} K {{ interface {name} {{ int q = 1; {default}{run} }} }} interface L extends K_ {{ }} class M extends N {{ }} "
               f"interface K_ {{ interface {name} {{ {default}{run} }} }} class N {{ interface {name} {{ {default}{run} }} interface Other {{ {default} }} }}\n")
        base = "class Base { int q; void m() { } public void run() { } }\n"
        head = rng.choice(["", " implements N.Other"])
        top = f"class {name} extends Base{head} {{ {rng.choice(['int q;', ''])} public void m() {{ }} {self.members(0, "")} }}\n"
        if rng.random() < 0.3:
            top = f"class Out {{ static {top} }}"
        return one + base + top

    def fresh(self):
        self.number += 1
        return f"n{self.number}"

    def members(self, depth, interface):
        return " ".join(self.member(depth, interface) for _ in range(self.rng.randrange(1, 4)))

    def member(self, depth, own):
        """``own``: the interface of the class."""
        rng = self.rng
        if depth < 3 and rng.random() < 0.75:
            parent = rng.choice(["", "", "", "", " extends Base", " extends Base", " extends N", " extends java.util.ArrayList<Object>", " extends M"])
            interface = rng.choice(["", " implements N.Other", " implements java.io.Serializable", *(f" implements {i}" for i in self.NAMES[self.name])])
            if rng.random() < 0.3 and interface:
                return f"Object {self.fresh()} = new {interface.split()[1]}() {{ public void run() {{ }} {self.members(depth + 1, interface.split()[1])} }};"
            return f"class {self.fresh()}{parent}{interface} {{ public void run() {{ }} public void m() {{ }} {self.members(depth + 1, interface[12:])} }}"
        return f"void {self.fresh()}() {{ {' '.join(self.use(own) for _ in range(rng.randrange(1, 3)))} }}"

    def use(self, own):
        rng = self.rng
        if own in self.NAMES[self.name] and rng.random() < 0.3:
            return f"{own}.super.{'toString' if own.startswith('java') else 'm'}();"
        name = self.name
        use = rng.choice([f"int {self.fresh()} = {name}.super.q;", f"{name}.super.m();", f"{name}.super.q = 3;", f"Runnable_ {self.fresh()} = {name}.super::m;",
                          f"int {self.fresh()} = {name}.this.q;", f"{name}.super.toString();", f"Runnable_ {self.fresh()} = () -> {name}.super.m();"])
        return use.replace("Runnable_", "java.lang.Runnable")


class Constants:
    def __init__(self, rng):
        self.rng = rng

    LITERALS = {
        "int": ["0", "1", "2", "7", "31", "33", "255", "65535", "0x7fffffff", "2147483647", "0x80000000", "017", "0b1011", "1_000"],
        "long": ["0L", "1L", "3L", "40L", "0x7fffffffffffffffL", "9007199254740993L", "123456789012345678L"],
        "char": ["'a'", "'0'", "'\\n'", "'\\uffff'", "'\\0'", "'\\101'"],
        "float": ["0f", "1f", "0.1f", "3.4028235e38f", "1.4e-45f", "16777217f", "1e10f", "0x1.8p3f", "1e-3f", "9.999999e6f"],
        "double": ["0.0", "1.0", "0.1", "1e7", "1e-3", "123456789.123", "4.9e-324", "1.7976931348623157e308", "2e23", ".5", "0x1p-3", "9999999.999999999"],
        "boolean": ["true", "false"], "String": ['"a"', '""', '"\\t\\u0041"', '"𠮷"'],
    }
    NUMBERS = ("int", "long", "char", "float", "double")

    def file(self):
        rows = []
        for i in range(12):
            kind = self.rng.choice(("byte", "short", "char", "int", "long", "float", "double", "boolean", "String", "String", "var"))
            value = self.make(kind if kind in ("boolean", "String") else self.rng.choice(self.NUMBERS), 0)
            if kind in ("byte", "short", "char", "int", "long", "float"):
                value = f"({kind}) ({value})"
            rows.append(f"void m{i}() {{ final {kind} x = {value}; }}" if kind == "var" else f"static final {kind} c{i} = {value};")
        return "class A { " + "\n".join(rows) + "\n}\n"

    def make(self, kind, depth):
        rng = self.rng
        if depth > 3 or rng.random() < 0.25:
            return rng.choice(self.LITERALS[kind])
        sub = lambda k=None: self.make(k or rng.choice(self.NUMBERS), depth + 1)  # noqa: E731
        what = rng.randrange(3)
        if kind == "boolean":
            return rng.choice([lambda: f"({sub()} {rng.choice(['<', '>', '<=', '>=', '==', '!='])} {sub()})", lambda: f"!{sub('boolean')}",
                               lambda: f"({sub('boolean')} {rng.choice(['&&', '||', '&', '|', '^', '==', '!='])} {sub('boolean')})",
                               lambda: f"({sub('String')} == {sub('String')})"])()
        if kind == "String":
            other = rng.choice((*self.NUMBERS, "boolean", "String"))
            return rng.choice([lambda: f"({sub('String')} + {sub(other)})", lambda: f"({sub(other)} + {sub('String')})",
                               lambda: f"({sub('boolean')} ? {sub('String')} : {sub('String')})", lambda: f"(String) {sub('String')}",
                               lambda: f'("" + ({sub("boolean")} ? {sub()} : {sub()}))'])()
        if what == 0:
            return f"({rng.choice(['byte', 'short', 'char', 'int', 'long', 'float', 'double'])}) ({sub()})"
        if what == 1:
            return f"{rng.choice(['-', '+'])}({sub()})"
        if what == 2:
            return f"({sub('boolean')} ? {sub()} : {sub()})"
        if what == 3:
            whole = ("int", "long", "char")
            return f"(({rng.choice(whole)}) ({sub()}) {rng.choice(['<<', '>>', '>>>', '&', '|', '^'])} {rng.choice(['', '~'])}({self.whole(depth)}))"
        return f"({sub()} {rng.choice(['+', '-', '*', '/', '%'])} {sub()})"

    def whole(self, depth):
        return f"({self.rng.choice(['int', 'long', 'char', 'byte'])}) ({self.make(self.rng.choice(self.NUMBERS), depth + 1)})"


KINDS = {"names": Names, "types": TypeNames, "supers": Supers, "assign": Assign, "constants": Constants}


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--jdk", type=Path, required=True)
    cli.add_argument("--seed", type=int, default=1)
    cli.add_argument("--count", type=int, default=500)
    cli.add_argument("--kind", choices=KINDS, action="append")
    cli.add_argument("--save", type=Path, help="keep the files that differ here")
    cli.add_argument("--show-rejections", action="store_true")
    args = cli.parse_args()
    failed = 0
    pipeline = JavaPipeline()
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        names.compile_oracle(args.jdk.resolve(), stage / "classes")
        for kind in args.kind or KINDS:
            paths = {}
            for i in range(args.count):
                path = stage / kind / f"{i}" / "A.java"
                path.parent.mkdir(parents=True)
                path.write_text(KINDS[kind](random.Random(f"{kind}/{args.seed}/{i}")).file(), encoding="utf-8")
                paths[f"{kind}/{i}/A.java"] = path
            listing = stage / "list"
            listing.write_text("\n".join(paths))
            names.oracle(args.jdk.resolve(), stage / "classes", ["--release", "--separate", f"@{listing}"], stage / "answers",
                         memory="1500m", cwd=stage)
            spans, errors = names.blocks(stage / "answers")
            counts, wrong = Counter(), []
            for name, span in spans.items():
                if span is None:
                    counts["rejected"] += 1
                    continue
                found, more, _ = names.check_file("A.java", paths[name].read_bytes(), names.lines_of(stage / "answers", span), pipeline)
                counts["accepted"] += 1
                counts["uses"] += sum(n for key, n in more.items() if key.startswith("use\t"))
                counts["bound"] += sum(n for key, n in more.items() if key.endswith("\tagrees"))
                counts["constants"] += more["constant"]
                counts["variables without final"] += more["declared\tLOCAL_VARIABLE"]
                if found:
                    wrong.append(name)
                    if len(wrong) <= 5:
                        print(name, *found[:4], sep="\n    ")
                    if args.save:
                        args.save.mkdir(exist_ok=True)
                        (args.save / f"{kind}_{args.seed}_{name.split('/')[1]}.java").write_bytes(paths[name].read_bytes())
            print(f"{kind}, seed {args.seed}: {dict(counts)}, {len(wrong)} files differ", flush=True)
            if args.show_rejections:
                print(Counter(error[2] for error in errors).most_common(12))
            failed += len(wrong)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
