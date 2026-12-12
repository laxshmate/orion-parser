"""Reaching definitions of the locals by Clang's CFG (clang -analyze -analyzer-checker=debug.DumpCFG), read through
marker calls, and the same pairs from Orion's dfg (docs/specs/c-property-graph-spec.md §6.3, §12.6, audit9 D9).

The convention of a case: every definition of a marked local ``x`` is an assignment whose right side is a marker
call, ``x = dN_x()`` (``x += dN_x()`` too), or an initialization ``int x = dN_x();``; a read is the argument of a
marker call ``uN_x(x)``; a parameter ``x`` is defined at ENTRY.  Clang's side: the CFG blocks, the marker calls of
each block in element order (a definition follows its call: only the left side's DeclRefExpr comes between); a
definition reaches a read when a path of blocks from the call goes to the read's call without passing another
definition of the variable; only the blocks reachable from ENTRY count (an ``(Unreachable)`` successor is not an
edge).  Orion's side: each dfg edge, its definition named by the marker call on the right of the assignment (the
initializer of the Var) and its read by the marker call it is the argument of.

    clang_pairs(path, flags) -> {function: {(definition marker or "ENTRY", read marker)}}
    orion_pairs(graph)       -> the same from a graph
"""
from __future__ import annotations

import re
import subprocess
from collections import defaultdict

MARK = re.compile(r"^([du])(\d+)_(\w+)$")


def _blocks(text):
    funcs = {}
    cur = blk = None
    in_succs = False
    words = {"int", "char", "void", "long", "short", "unsigned", "signed", "float", "double", "struct", "union",
             "enum", "const", "volatile", "static", "inline", "extern", "_Bool", "restrict"}
    for line in text.splitlines():
        if line and not line.startswith(" ") and re.match(r"^\S.*?\b\w+\s*\)*\s*\(.*[\])]\s*$", line) \
                and not re.match(r"^.*?:\d+:\d+: (warning|error|note)", line):
            name = next((m[1] for m in re.finditer(r"(\w+)\s*\(\s*([^\s])", line)
                         if m[1] not in words and m[2] not in "*("), None)
            cur = funcs.setdefault(name, {"blocks": {}, "entry": None})
            blk = None
            continue
        m = re.match(r"^ \[B(\d+)( \(([A-Z ]+)\))?\]", line)
        if m and cur is not None:
            blk = int(m[1])
            cur["blocks"][blk] = {"elements": [], "succ": []}
            if m[3] == "ENTRY":
                cur["entry"] = blk
            continue
        if blk is None or cur is None:
            continue
        m = re.match(r"^\s+(Succs|Preds) \(\d+\):(.*)$", line)
        cont = re.match(r"^\s+((?:B\d+(?:\(Unreachable\))?\s*)+)$", line)
        if m:
            in_succs = m[1] == "Succs"
        if (m and m[1] == "Succs") or (cont and not m and in_succs):
            for tok in (m[2] if m else cont[1]).split():
                mm = re.match(r"B(\d+)(\(Unreachable\))?$", tok)
                if mm and not mm[2]:
                    cur["blocks"][blk]["succ"].append(int(mm[1]))
            continue
        m = re.match(r"^\s+(\d+): (.*)$", line)
        if m:
            cur["blocks"][blk]["elements"].append((int(m[1]), m[2]))
    out = {}
    for fname, f in funcs.items():
        blocks = f["blocks"]
        names, decayed, marks = {}, {}, defaultdict(list)
        for b, d in blocks.items():
            for idx, text in d["elements"]:
                if MARK.match(text):
                    names[(b, idx)] = text
        for b, d in blocks.items():
            for idx, text in d["elements"]:
                mm = re.match(r"^\[B(\d+)\.(\d+)\] \(ImplicitCastExpr, FunctionToPointerDecay", text)
                if mm and (int(mm[1]), int(mm[2])) in names:
                    decayed[(b, idx)] = names[(int(mm[1]), int(mm[2]))]
        for b, d in blocks.items():
            for idx, text in d["elements"]:
                mm = re.match(r"^\[B(\d+)\.(\d+)\]\(", text)
                if mm and (int(mm[1]), int(mm[2])) in decayed:
                    marks[b].append(decayed[(int(mm[1]), int(mm[2]))])
        out[fname] = (blocks, f["entry"], marks)
    return out


def _pairs(blocks, entry, marks, params):
    pairs = set()
    reach, stack = set(), [entry]
    while stack:
        b = stack.pop()
        if b is None or b in reach:
            continue
        reach.add(b)
        stack.extend(blocks[b]["succ"])

    def walk(start_block, start, var, source):
        stack = [(start_block, start)]
        seen = set()
        while stack:
            b, at = stack.pop()
            stopped = False
            for mark in marks[b][at:]:
                m = MARK.match(mark)
                if m[3] != var:
                    continue
                if m[1] == "u":
                    pairs.add((source, mark))
                else:
                    stopped = True
                    break
            if stopped:
                continue
            for s in blocks[b]["succ"]:
                if s not in seen:
                    seen.add(s)
                    stack.append((s, 0))

    for b in reach:
        for i, mark in enumerate(marks[b]):
            if mark.startswith("d"):
                walk(b, i + 1, MARK.match(mark)[3], mark)
    for var in params:
        walk(entry, 0, var, "ENTRY")
    return pairs


def clang_pairs(path, flags, triple="x86_64-linux-gnu", params=()):
    """{function: pairs} by clang's CFG; ``params``: the marked parameters (defined at ENTRY)."""
    run = subprocess.run(["clang", "-cc1", "-triple", triple, *flags, "-analyze",
                          "-analyzer-checker=debug.DumpCFG", str(path)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    return {name: _pairs(*found, params) for name, found in _blocks(run.stdout + run.stderr).items()
            if name is not None}


def orion_pairs(g):
    """{function: pairs} from the dfg edges of graph ``g`` (only the definitions and reads the convention marks)."""
    from orionparser.graph import model as M

    def ast_children(n):
        return {e["role"]: v for _, v, e in g.out_edges(n, data=True) if e["layer"] == M.AST}

    def ast_parent(n):
        for u, _, e in g.in_edges(n, data=True):
            if e["layer"] == M.AST:
                return u, e["role"]
        return None, None

    def marker(call):
        if call is None or g.nodes[call]["kind"] != M.CALL:
            return None
        name = g.nodes[call].get("callee_name") or ""
        return name if MARK.match(name) else None

    out = defaultdict(set)
    for u, w, e in g.edges(data=True):
        if e["layer"] != M.DFG:
            continue
        du, dw = g.nodes[u], g.nodes[w]
        if du["kind"] == M.VAR and du.get("role") == "param":
            source = "ENTRY"
        elif du["kind"] == M.VAR:
            source = marker(ast_children(u).get("init"))
        else:
            parent, role = ast_parent(u)
            source = marker(ast_children(parent).get("rhs")) if parent is not None and role == "lhs" else None
        parent, role = ast_parent(w)
        read = marker(parent) if role == "arg" else None
        if source is None or read is None or not read.startswith("u"):
            continue
        out[u.split("::", 1)[1].split("#")[0]].add((source, read))
    return out


# -- generated shapes (audit9 D9) ----------------------------------------------------------------------------
_ATOMS = ["c()", "c()", "p", "q", "0", "1", "K0", "K1", "!c()", "p * 0", "(p * 0)", "(p < 2 && p > 5)",
          "(p > 5 || p < 9)", "(c(), 0)", "(c(), 1)", "(0, c())", "!(p && 0)", "(p || 1)", "(p && 0)", "p == p",
          "(K1 ? c() : 0)", "(0 ? 1 : c())", "(c() ? 0 : 0)", "sizeof(int)"]
_GNU_ATOMS = ["(1 ?: c())", "(0 ?: c())"]


class Shapes:
    """A random function over the locals ``x``, ``y`` and the parameter ``w``: definitions and reads inside
    conditions (`&&`, `||`, `?:`, GNU `?:`, `!`, `,`, comparisons, operands Clang folds, GNU statement expressions
    in their operands and arms), statements (`if`,
    loops, `do`, `switch`, GNU statement expressions, early `return`, a noreturn call in an arm of `?:`), call
    arguments, compound assignments, `for` declarations."""

    def __init__(self, rnd, depth=3, gnu=True):
        self.r, self.depth, self.gnu = rnd, depth, gnu
        self.atoms = _ATOMS + (_GNU_ATOMS if gnu else [])
        self.nd = self.nu = 0
        self.nest = 0           # statement expressions open in a condition (audit9 N: at most two deep)
        self.decl = set()

    def d(self, v="x"):
        self.nd += 1
        self.decl.add(f"int d{self.nd}_{v}(void);")
        return f"({v} = d{self.nd}_{v}())"

    def u(self, v="x"):
        self.nu += 1
        self.decl.add(f"int u{self.nu}_{v}(int);")
        return f"u{self.nu}_{v}({v})"

    def var(self):
        return self.r.choice("xxyw")

    def cond(self, depth=0):
        if depth > self.depth or self.r.random() < 0.25:
            return self.r.choice([self.r.choice(self.atoms), self.d(self.var()), f"({self.u(self.var())}, c())",
                                  self.r.choice(self.atoms)])
        a, b = self.cond(depth + 1), self.cond(depth + 1)
        k = self.r.randrange((9 if self.nest < 2 else 8) if self.gnu else 7)
        if k == 8:
            # (audit9 N) a GNU statement expression as an operand: in an arm of `?:`, on the right of `&&` / `||`,
            # in a loop condition — its statements run on the paths through it only
            self.nest += 1
            inner = f"({{ {self.stmt(self.r.randrange(1, 3))} {b}; }})"
            self.nest -= 1
            return self.r.choice([f"({a} ? {inner} : {self.cond(depth + 1)})", f"({a} && {inner})",
                                  f"({a} || {inner})", f"({a} ? {self.cond(depth + 1)} : {inner})",
                                  f"({a} ?: {inner})", f"({inner}, {a})"])
        if k == 0:
            return f"({a} && {b})"
        if k == 1:
            return f"({a} || {b})"
        if k == 2:
            return f"({a} ? {b} : {self.cond(depth + 1)})"
        if k == 3:
            return f"!({a} && {b})"
        if k == 4:
            return f"({a}, {b})"
        if k == 5:
            return f"({a} + {self.u(self.var())})"
        if k == 6:
            return f"({a} == {b})"
        return f"({a} ?: {b})"

    def stmt(self, depth=0):
        k = self.r.randrange((14 if self.gnu else 13) if depth < 2 else 4)
        if k == 0:
            self.nd += 1
            compound = self.nd
            self.decl.add(f"int d{compound}_x(void);")
            return self.r.choice([f"{self.d(self.var())};", f"x += d{compound}_x();",
                                  f"for (int z = 0; {self.cond()}; z++) {{ {self.u()}; }}"])
        if k in (1, 3):
            return f"{self.u(self.var())};"
        if k == 2:
            return f"{self.cond()};"
        if k == 4:
            return f"if ({self.cond()}) {{ {self.stmt(depth + 1)} }} else {{ {self.stmt(depth + 1)} }}"
        if k == 5:
            return f"if ({self.cond()}) {self.stmt(depth + 1)}"
        if k == 6:
            return f"while ({self.cond()}) {{ {self.stmt(depth + 1)} if (c()) break; }}"
        if k == 7:
            return f"do {{ {self.stmt(depth + 1)} }} while ({self.cond()});"
        if k == 8:
            return f"for (; {self.cond()}; {self.cond()}) {{ {self.stmt(depth + 1)} }}"
        if k == 9:
            return f"switch (c()) {{ case 1: {self.stmt(depth + 1)} case 2: {self.stmt(depth + 1)} break; " \
                   f"default: {self.stmt(depth + 1)} }}"
        if k == 10:
            return f"r += g2({self.cond()}, {self.u(self.var())});"
        if k == 11:
            return f"if (c()) {{ {self.stmt(depth + 1)} return r; }}"
        if k == 12:
            return f"{self.cond()} ? die() : {self.cond()};"
        return f"({{ {self.stmt(depth + 1)} {self.cond()}; }});"

    def program(self, statements):
        body = [self.stmt() for _ in range(statements)]
        body.append(f"{self.u()}; {self.u('y')}; {self.u('w')};")
        noreturn = "__attribute__((noreturn)) " if self.gnu else "_Noreturn "
        return ("int d0_x(void); int d0_y(void); int c(void); int g2(int, int); " + noreturn + "int die(void);\n"
                "enum { K0, K1 };\n" + "\n".join(sorted(self.decl)) + "\n"
                "int t(int p, int q, int w) {\n  int r = 0;\n  int x = d0_x();\n  int y = d0_y();\n  "
                + "\n  ".join(body) + "\n  return r;\n}\n")


def generated(seed, index, gnu=True):
    """The C text of generated case ``index`` of ``seed``."""
    import random
    rnd = random.Random(seed * 100003 + index)
    shapes = Shapes(rnd, depth=rnd.randrange(0, 4), gnu=gnu)
    return shapes.program(rnd.randrange(1, 7))


def compare_text(text, work, gnu=True):
    """(clang's pairs, Orion's pairs) of function ``t`` of C text ``text`` (written to ``work``/t.c)."""
    from pathlib import Path
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    path = Path(work) / "t.c"
    path.write_text(text, encoding="utf-8")
    clang = clang_pairs(path, ["-std=c17", "-fgnu-keywords"] if gnu else ["-std=c17"], params=("w",))
    g = build_c_graph(analyze_c_unit(path, include_dirs=[path.parent], root=path.parent, gnu_extensions=gnu),
                      root=path.parent)
    return clang.get("t", set()), orion_pairs(g).get("t", set())
