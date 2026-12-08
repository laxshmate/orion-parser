"""Final form of a parse: ESTree-shaped tree with UTF-16 `range` and `loc`, `tokens` and `comments`.

The grammar builds an internal tree whose nodes carry a code-point `range`.  `finish_tree` runs over that
tree once: a language's shape fixers (type name, attributes, nesting) rewrite each node into the form of the
reference parser (acorn for JavaScript, typescript-estree for TypeScript), ranges are converted to UTF-16
code units, and `loc` is derived from the range.  `--ast-shape legacy` skips the fixers and keeps the
internal tree (with `range`/`loc` added).
"""
from bisect import bisect_right
import copy
import re

_BREAK = re.compile(r"\r\n|[\n\r  ]")


class Positions:
    """Code-point offsets to UTF-16 offsets and to (line, column)."""

    def __init__(self, source):
        self.astral = [i for i, c in enumerate(source) if c > "￿"] if not source.isascii() else []
        starts = [0]
        for m in _BREAK.finditer(source):
            starts.append(m.end())
        self.line_starts = starts
        self.line_starts16 = [self.u16(s) for s in starts] if self.astral else starts

    def u16(self, offset):
        astral = self.astral
        return offset + bisect_right(astral, offset - 1) if astral else offset

    def loc(self, offset16):
        starts = self.line_starts16
        line = bisect_right(starts, offset16) - 1
        return {"line": line + 1, "column": offset16 - starts[line]}


def unshare(root):
    """Give every place a node object is used (shorthand key and value, ...) its own copy."""
    seen = set()
    stack = [(None, None, root)]
    while stack:
        container, key, node = stack.pop()
        if node.__class__ is dict:
            if "type" in node:
                if id(node) in seen:
                    node = copy.deepcopy(node)
                    container[key] = node
                seen.add(id(node))
            for child_key, child in node.items():
                if child.__class__ in (dict, list):
                    stack.append((node, child_key, child))
        elif node.__class__ is list:
            for index, child in enumerate(node):
                if child.__class__ in (dict, list):
                    stack.append((node, index, child))


def finish_tree(root, source, shaper, collected, comments):
    """Rewrite `root` in place (and return it).  `shaper.fix(node)` returns the node's reference form."""
    positions = Positions(source)
    u16 = positions.u16
    loc = positions.loc
    unshare(root)
    stack = [(None, None, root)]
    while stack:
        container, key, node = stack.pop()
        if node.__class__ is dict:
            if "type" not in node:
                for child_key, child in node.items():
                    if child.__class__ in (dict, list):
                        stack.append((node, child_key, child))
                continue
            shaper.note(node)
            replacement = shaper.fix(node)
            if replacement is not node:
                node = replacement
                if container is not None:
                    container[key] = node
            span = node.get("range")
            if span is not None:
                start, end = u16(span[0]), u16(span[1])
                node["range"] = [start, end]
                node["loc"] = {"start": loc(start), "end": loc(end)}
            for child_key, child in node.items():
                if child.__class__ in (dict, list):
                    stack.append((node, child_key, child))
        elif node.__class__ is list:
            for index, child in enumerate(node):
                if child.__class__ in (dict, list):
                    stack.append((node, index, child))
    root["tokens"] = [_with_loc(t, u16, loc) for t in shaper.make_tokens(collected)]
    root["comments"] = [_with_loc(c, u16, loc) for c in comments]
    return root


def _with_loc(item, u16, loc):
    start, end = u16(item["range"][0]), u16(item["range"][1])
    item["range"] = [start, end]
    item["loc"] = {"start": loc(start), "end": loc(end)}
    return item


def strip_ranges(root):
    """The internal tree without the `range` the grammar records (the legacy output)."""
    stack = [root]
    while stack:
        node = stack.pop()
        if node.__class__ is dict:
            node.pop("range", None)
            for key in [k for k in node if k.__class__ is str and k.startswith("$")]:
                del node[key]
            stack.extend(v for v in node.values() if v.__class__ in (dict, list))
        else:
            stack.extend(v for v in node if v.__class__ in (dict, list))
    return root
