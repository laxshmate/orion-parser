"""Random JavaScript for check_js_graph.py and check_js_lists.py: every construct of §5 inside every other.

    python tools/conformance/js_graph_fuzz.py OUT.json [--count 5000] [--seed 1] [--depth 4]

The programs are put together from the templates below without looking at the context, so some are no JavaScript; the
checks leave out what acorn rejects.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import re

NAMES = ("a", "b", "c", "require", "exports", "module", "Object", "𠮷")
# E expression, S statement, P binding pattern, T assignment target, F function body, K property key, N name,
# C class members, O object members, L literal, M module specifier
EXPRESSIONS = """N|N|L|this|(E)|E.N|E?.N|E?.[E]|E[E]|E(E)|E?.(E)|(E)?.N(E).N|N.N.N(E)|new N(E)|new (E)|[E, , ...E]|{O}|
E + E|E && E|E || E|E ?? E|(E && E)|(E ?? E)|E ? E : E|(E, E)|T = E|(P2 = E)|T += E|T ??= E|T &&= E|++T|T--|typeof E|
delete E.N|delete E?.N.N|void E|!E|-E|`x${E}y${E}`|``|N`x${E}`|E.N`${E}`|function () { F }|function N(P, P = E) { F }|
async (N) => { F }|(P) => E|(P = E, ...P) => { F }|N => E|class { C }|class N extends (E) { C }|import(M)|import(E)|
(await E)|(yield E)|(yield* E)|require(M)|require(E)|exports.N = E|module.exports = E|module.exports = {O}|exports = module.exports = E|
Object.defineProperty(exports, "N", E)|exports[E] = E|/** doc N */ function () { F }|E instanceof E|N in E|new.target|
super.N(E)|super[E]|/N/gu|E.#p|#p in E|(E?.N).N(E)|((E))|import.meta""".replace("\n", "").split("|")
STATEMENTS = """E;|(E);|;|{ S S }|if (E) S else S|if (E) S|if (E) S else if (E) S else S|for (;;) S|for (let P = E; E; E) S|
for (var N = E, N; ; E) { S }|for (E; E; ) S|for (const P of E) S|for (T in E) S|for (P2 of E) S|for (var P in E) S|while (E) S|do S while (E);|
switch (E) { case E: S case E: default: S S }|try { S } catch { S }|try { S } catch (P) { S } finally { S }|try { S } finally { S }|
N: S|N: for (;;) { S break N }|break;|continue;|return E;|return;|throw E;|debugger;|with (E) S|var N;|let N, N = E;|const P = E;|
var P = E, N = E;|/** doc N */ function N(P) { F }|async function* N(P = E, P) { F }|function N(N, N) { F }|/** doc N */ class N { C }|
class N extends E { C }|const P = require(M);|var N = require(M).N;|const P = await import(M);|for await (const N of E) S|
/** doc N */ const N = (P) => E;|'use strict';|N = N || function () { F };|if (E) function N() { F }|var exports = module.exports = {O};|
eval(E);""".replace("\n", "").split("|")
MODULE = """import N from M;|import {N as N, N} from M;|import * as N from M;|import M;|export {N};|export {N as N} from M;|export * from M;|
export * as N from M;|export default E;|export default function () { F }|/** doc */ export default class N { C }|export const P = E, N = E;|
export function N() { F }|export class N { C }""".replace("\n", "").split("|")
MORE = {
    "P": "N|N|N|{N, N: P, [E]: N = E, ...N}|[N, , P = E, ...P]|{N = E}|{}",
    "Q": "{N, N: T, [E]: T = E, ...N}|[T, , T = E, ...T]|{N = E}",
    "T": "N|N|E.N|E[E]|(N)|E.#p",
    "F": "S|S S|'use strict'; S|return E;|",
    "K": "N|\"N s\"|1|[E]|1e3",
    "C": "C C|K(P) { F }|static K() { F }|get K() { F }|static set K(P) { F }|async *K(P = E) { F }|K = E;|static K = E;|K;|#p = E;|#p;|"
         "static { S S }|constructor(P) { F }|/** doc N */ N() { F }||;",
    "O": "N: E|N, K: E|K: E, ...E|N(P) { F }|get K() { F }, N|set K(P) { F }|async K() { F }|*K() { F }|__proto__: E|K: function () { F }|",
    "L": "1|0x1F|10n|1.50|true|null|'s'|\"\\u0041\"|/re/g|'😀'|undefined",
    "M": "\"m\"|'./N'|\"fs\"|\"node:path\"",
}
TABLES = {"E": EXPRESSIONS, "S": STATEMENTS, "D": MODULE, **{k: v.split("|") for k, v in MORE.items()}}
SHORT = {"E": ("N", "1", "'s'", "N.N", "N()"), "S": ("N();", ";", "N = 1;", "break;"), "P": ("N",), "Q": ("[N]",), "T": ("N", "N.N"),
         "F": ("", "return N;"), "K": ("N",), "C": ("",), "O": ("",), "D": ("import M;",)}
HOLE = re.compile(r"P2|(?<![\w$#\\.'\"])[ESPTFKNCOLMD](?![\w$])|(?<=[.])N(?![\w$])")


def fill(kind, depth, rng):
    if kind == "N":
        return rng.choice(NAMES)
    table = SHORT[kind] if depth <= 0 and kind in SHORT else TABLES[kind]
    return HOLE.sub(lambda m: fill("Q" if m[0] == "P2" else m[0], depth - 1, rng), rng.choice(table).strip())


def program(rng, depth):
    goal = rng.choice(("script", "commonjs", "commonjs", "module"))
    parts = [fill("D" if goal == "module" and rng.random() < 0.4 else "S", depth, rng) for _ in range(rng.randint(1, 3))]
    return goal, rng.choice(("\n", " ")).join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    parser.add_argument("--count", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--depth", type=int, default=4)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    cases = []
    for number in range(args.count):
        goal, source = program(rng, args.depth)
        cases.append({"name": f"fuzz{args.seed}-{number}", "path": "", "goal": goal, "source": source})
    Path(args.out).write_text(json.dumps(cases), encoding="utf-8")
    print(len(cases), "programs")


if __name__ == "__main__":
    main()
