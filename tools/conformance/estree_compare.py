"""Whole-tree comparison of an Orion ESTree with a reference ESTree (acorn / typescript-estree).

Shared by check_ts_ast.py and check_js_ast.py.  Everything the reference tree has is compared:
node type, every attribute, `range`, and `loc` (derived from the range by an implementation that is
independent of the parser's), plus `tokens` and `comments`.

Attributes left out of the comparison: none.  Conventions of representation (not exclusions):
  * a regular-expression Literal has `value` null on the Orion side; the reference holds a RegExp
    object (or null when V8 cannot build it) which JSON cannot carry (the oracle tags it {"$regexp": true});
  * BigInt values are Python ints on both sides ({"$bigint": "..."} in the oracle's JSON);
  * non-finite numbers are {"$number": "Infinity"} in the oracle and float('inf') in Orion.
Extra attributes on Orion's side are mismatches, except these root-only metadata keys of Program:
ROOT_EXTRA (file kind and `/// <reference>` directives, kept from the earlier JSON).
"""
from __future__ import annotations

import re

ROOT_EXTRA = frozenset({"scriptKind", "declarationFile", "references"})
_BREAK = re.compile(r"\r\n|[\n\r  ]")


def _utf16_length(text, start, end):
    chunk = text[start:end]
    return len(chunk) if chunk.isascii() else len(chunk.encode("utf-16-le", "surrogatepass")) // 2


class LineTable:
    """Line/column of UTF-16 offsets, for loc derivation."""

    def __init__(self, source: str):
        self.source = source
        starts = [0]
        units = 0
        previous = 0
        for m in _BREAK.finditer(source):
            units += _utf16_length(source, previous, m.end())
            previous = m.end()
            starts.append(units)
        self.starts = starts

    def loc(self, offset: int):
        lo, hi = 0, len(self.starts) - 1
        starts = self.starts
        while lo < hi:
            mid = (lo + hi + 1) >> 1
            if starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return {"line": lo + 1, "column": offset - starts[lo]}


def revive(value):
    """Rebuild the tagged JSON values written by estree_oracle.cjs."""
    if isinstance(value, dict):
        if len(value) == 1:
            if "$bigint" in value:
                return int(value["$bigint"])
            if "$number" in value:
                return float(value["$number"])
            if "$regexp" in value:
                return None
        return {k: revive(v) for k, v in value.items()}
    if isinstance(value, list):
        return [revive(v) for v in value]
    return value


def _path(chain):
    parts = []
    while chain:
        chain, key = chain
        parts.append(key)
    out = ""
    for key in reversed(parts):
        out += f"[{key}]" if isinstance(key, int) else f".{key}"
    return out.lstrip(".")


class Diffs:
    def __init__(self, limit=12):
        self.limit = limit
        self.items = []
        self.count = 0
        self.nodes = 0

    def add(self, kind, node_type, key, chain, orion=None, oracle=None):
        self.count += 1
        if len(self.items) < self.limit:
            self.items.append({"kind": kind, "type": node_type, "key": key, "path": _path(chain),
                               "orion": _short(orion), "oracle": _short(oracle)})


def _snip(table, span):
    if not span:
        return span
    text = table.source[span[0]:span[1]]
    text = text if len(text) <= 50 else text[:24] + " ... " + text[-24:]
    return f"{span}{text!r}"


def _short(value):
    text = repr(value)
    return text if len(text) <= 160 else text[:157] + "..."


def _equal_scalar(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, float) and isinstance(b, float) and a != a and b != b:
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not (isinstance(a, int) and isinstance(b, int)):
        # a JSON integer beyond 2**53 stands for the double that prints as it
        try:
            return float(a) == float(b)
        except OverflowError:
            return False
    return a == b


def compare_tree(orion, oracle, diffs: Diffs, table: LineTable, *, root_extra=ROOT_EXTRA):
    """Compare two trees iteratively.  `orion` carries `range` and `loc` on every node."""
    stack = [(orion, oracle, None, None, True)]
    while stack:
        o, r, chain, owner, is_root = stack.pop()
        if isinstance(r, dict):
            if not isinstance(o, dict):
                diffs.add("shape", owner, "node", chain, o, r)
                continue
            diffs.nodes += 1
            rtype = r.get("type")
            if o.get("type") != rtype:
                diffs.add("type", rtype, "type", chain, o.get("type"), rtype)
                continue
            if "range" in r or "range" in o:
                if o.get("range") != r.get("range"):
                    diffs.add("range", rtype, "range", chain, _snip(table, o.get("range")), _snip(table, r.get("range")))
                loc = o.get("loc")
                orange = o.get("range")
                if orange is not None:
                    expected = {"start": table.loc(orange[0]), "end": table.loc(orange[1])}
                    if loc != expected:
                        diffs.add("loc", rtype, "loc", chain, loc, expected)
                elif loc is not None:
                    diffs.add("loc", rtype, "loc", chain, loc, None)
            for key, rv in r.items():
                if key == "range":
                    continue
                if key not in o:
                    diffs.add("missing", rtype, key, chain, None, rv)
                    continue
                ov = o[key]
                if isinstance(rv, (dict, list)):
                    stack.append((ov, rv, (chain, key), rtype, False))
                elif not _equal_scalar(ov, rv):
                    diffs.add("value", rtype, key, chain, ov, rv)
            for key in o:
                if key in ("range", "loc") or key in r:
                    continue
                if is_root and key in root_extra:
                    continue
                diffs.add("extra", rtype, key, chain, o[key], None)
        elif isinstance(r, list):
            if not isinstance(o, list):
                diffs.add("shape", owner, "list", chain, o, r)
                continue
            if len(o) != len(r):
                diffs.add("length", owner, "list", chain, len(o), len(r))
                continue
            for index in range(len(r) - 1, -1, -1):
                item = r[index]
                if isinstance(item, (dict, list)):
                    stack.append((o[index], item, (chain, index), owner, False))
                elif not _equal_scalar(o[index], item):
                    diffs.add("value", owner, "item", (chain, index), o[index], item)
        else:
            if not _equal_scalar(o, r):
                diffs.add("value", owner, "value", chain, o, r)


def compare_flat(kind, orion_items, oracle_items, diffs: Diffs, table: LineTable):
    """Tokens or comments: [{type, value, range, loc}] in order."""
    if len(orion_items) != len(oracle_items):
        diffs.add(kind + "-count", kind, "list", None, len(orion_items), len(oracle_items))
        # locate the first divergence to make the report useful
        limit = min(len(orion_items), len(oracle_items))
    else:
        limit = len(oracle_items)
    for index in range(limit):
        o, r = orion_items[index], oracle_items[index]
        for key in ("type", "value", "range"):
            if o.get(key) != r.get(key):
                diffs.add(kind, r.get("type"), key, (None, index), o.get(key), r.get(key))
                break
        else:
            expected = {"start": table.loc(r["range"][0]), "end": table.loc(r["range"][1])}
            if o.get("loc") != expected:
                diffs.add(kind + "-loc", r.get("type"), "loc", (None, index), o.get("loc"), expected)
        diffs.nodes += 0
