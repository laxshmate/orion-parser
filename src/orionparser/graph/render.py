"""Common figure shape → ``json`` / ``mermaid`` / ``dot`` / ``svg`` (docs/specs/c-property-graph-spec.md §9).

No external program is used: the SVG is laid out here (layered, Sugiyama style: ranks by longest path
after reversing back edges, dummy nodes on long edges, barycenter ordering, non-overlapping rows).
The output is deterministic: the same view gives the same string.

Shapes follow Tri-View spec 2.4 (JIS flowchart vocabulary): start/end = stadium, process = rectangle,
function = predefined process (vertical bars at both ends), decision = diamond, variant = dashed diamond,
io = parallelogram, loop-start = hexagon, ghost = dashed and faded, store = data store.  Call tree boxes
have two tiers (Japanese name above, function name below).  Candidate (function pointer) edges are dashed.
Diff marks use colour and text: added = green frame + 「追加」, removed = red + strike-through + 「削除」,
changed = yellow + 「変更」, with a legend inside the figure (03_dfd §2.2).
"""
from __future__ import annotations

import json
import unicodedata
from xml.sax.saxutils import escape, quoteattr

FORMATS = ("json", "mermaid", "dot", "svg")

CHANGE_TEXT = {"added": "追加", "removed": "削除", "changed": "変更"}
CHANGE_STYLE = {   # (fill, stroke, stroke-width)
    "added": ("#ffffff", "#2e7d32", 3.0),
    "removed": ("#fde0e0", "#c62828", 2.0),
    "changed": ("#fff59d", "#f9a825", 2.0),
}
TYPE_STYLE = {     # (fill, stroke)
    "start": ("#e3f2fd", "#1565c0"), "end": ("#e3f2fd", "#1565c0"), "return": ("#e3f2fd", "#1565c0"),
    "process": ("#ffffff", "#37474f"), "function": ("#ffffff", "#37474f"), "decision": ("#fff8e1", "#ef6c00"),
    "loop-start": ("#fff8e1", "#ef6c00"), "loop-end": ("#fff8e1", "#ef6c00"), "variant": ("#f3e5f5", "#7b1fa2"),
    "io": ("#e8f5e9", "#2e7d32"), "merge": ("#eceff1", "#607d8b"), "store": ("#e0f7fa", "#00838f"),
    "ghost": ("#f5f5f5", "#9e9e9e"), "note": ("#fffde7", "#9e9d24"),
}
EDGE_COLOR = {"true": "#2e7d32", "false": "#c62828", "loop-back": "#6a1b9a", "data-read": "#00838f",
              "data-write": "#ef6c00", "call-indirect": "#616161"}
FONT = "Meiryo, 'Yu Gothic', 'Noto Sans CJK JP', 'Hiragino Sans', sans-serif"
FONT_SIZE = 13
SMALL = 11
LINE = 17
WRAP = 240          # px per text line
MAX_DUMMIES = 4000  # above this many pass-through points, long edges are drawn straight
MAX_LINES = 6


# ----------------------------------------------------------------------------- entry point
def render(view, fmt):
    """``view`` (from ``views.build_view``) as text in ``fmt``: json, mermaid, dot or svg."""
    if fmt == "json":
        return json.dumps(view, ensure_ascii=False, indent=2) + "\n"
    if fmt == "mermaid":
        return to_mermaid(view)
    if fmt == "dot":
        return to_dot(view)
    if fmt == "svg":
        return to_svg(view)
    raise ValueError(f"unknown format {fmt!r} (expected one of {', '.join(FORMATS)})")


def _tiers(view, node, cut_mark=True):
    """The text rows of a box: call tree boxes have two tiers (Japanese name, function name)."""
    label = node["label"] + (" ⋯" if node.get("cut") and cut_mark else "")
    if view["kind"] == "calltree" and node["type"] in ("function", "ghost"):
        return [node.get("detail") or "", label]
    return [label] + ([node["detail"]] if node.get("detail") else [])


# ----------------------------------------------------------------------------- mermaid
_MERMAID_ESCAPE = {'"': "#quot;", "#": "#35;", "<": "#lt;", ">": "#gt;", "&": "#amp;", "|": "#124;",
                   "{": "#123;", "}": "#125;", "[": "#91;", "]": "#93;", "`": "#96;", ";": "#59;", "\\": "#92;"}


def mermaid_text(text):
    """Escape one label for a double-quoted Mermaid label (entity codes; newlines become <br/>)."""
    out = "".join(_MERMAID_ESCAPE.get(ch, ch) for ch in str(text).replace("\r", ""))
    return out.replace("\n", "<br/>")


_MERMAID_SHAPE = {
    "start": ('(["', '"])'), "end": ('(["', '"])'), "return": ('(["', '"])'), "process": ('["', '"]'),
    "function": ('[["', '"]]'), "decision": ('{"', '"}'), "variant": ('{"', '"}'), "loop-start": ('{{"', '"}}'),
    "loop-end": ('{{"', '"}}'), "io": ('[/"', '"/]'), "merge": ('(("', '"))'), "store": ('[("', '")]'),
    "ghost": ('["', '"]'), "note": ('>"', '"]'),
}


def to_mermaid(view):
    ids = {node["id"]: f"n{i}" for i, node in enumerate(view["nodes"])}
    lines = ["flowchart TD", f"  %% {_comment(view.get('title', ''))}"]
    classes = {}
    for node in view["nodes"]:
        rows = _tiers(view, node)
        change = node.get("change", "same")
        if change in CHANGE_TEXT:
            rows = [f"【{CHANGE_TEXT[change]}】"] + rows
        text = "<br/>".join(mermaid_text(r) for r in rows if r != "" or view["kind"] == "calltree")
        opening, closing = _MERMAID_SHAPE.get(node["type"], ('["', '"]'))
        lines.append(f"  {ids[node['id']]}{opening}{text}{closing}")
        for name in (node["type"] if node["type"] in ("ghost", "variant") else None,
                     change if change in CHANGE_TEXT else None):
            if name:
                classes.setdefault(name, []).append(ids[node["id"]])
    styles = []
    for index, edge in enumerate(view["edges"]):
        if edge["from"] not in ids or edge["to"] not in ids:
            continue
        label = edge.get("label") or ""
        change = edge.get("change", "same")
        if change in CHANGE_TEXT:
            label = f"{label} 【{CHANGE_TEXT[change]}】".strip()
        arrow = "-.->" if edge["type"] == "call-indirect" else "-->"
        text = f'|"{mermaid_text(label)}"|' if label else ""
        lines.append(f"  {ids[edge['from']]} {arrow}{text} {ids[edge['to']]}")
        if change == "removed":
            styles.append(f"  linkStyle {index} stroke:#c62828,stroke-width:2px")
        elif change == "added":
            styles.append(f"  linkStyle {index} stroke:#2e7d32,stroke-width:3px")
    lines.extend(styles)
    lines.append("  classDef ghost stroke-dasharray:4 3,opacity:0.6")
    lines.append("  classDef variant stroke-dasharray:4 3,stroke:#7b1fa2")
    lines.append("  classDef added stroke:#2e7d32,stroke-width:3px")
    lines.append("  classDef removed fill:#fde0e0,stroke:#c62828,text-decoration:line-through")
    lines.append("  classDef changed fill:#fff59d,stroke:#f9a825")
    for name, members in classes.items():
        lines.append(f"  class {','.join(members)} {name}")
    if any(n.get("change", "same") != "same" for n in view["nodes"]) or "diff" in view:
        lines.append('  subgraph legend["凡例"]')
        lines.append('    lg1["追加 = 緑枠"]:::added')
        lines.append('    lg2["削除 = 赤・取り消し線"]:::removed')
        lines.append('    lg3["変更 = 黄"]:::changed')
        lines.append("  end")
    for warning in view.get("warnings", []):
        lines.append(f"  %% {warning['level']}: {_comment(warning['message'])}")
    return "\n".join(lines) + "\n"


def _comment(text):
    return str(text).replace("\r", " ").replace("\n", " ")


# ----------------------------------------------------------------------------- dot
def dot_text(text):
    """Escape for a double-quoted DOT string (backslash first, then quotes; newlines as \\n)."""
    return str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "\\n")


_DOT_SHAPE = {
    "start": 'shape=box, style="rounded,filled"', "end": 'shape=box, style="rounded,filled"',
    "return": 'shape=box, style="rounded,filled"', "process": 'shape=box, style="filled"',
    "function": 'shape=box, peripheries=2, style="filled"', "decision": 'shape=diamond, style="filled"',
    "variant": 'shape=diamond, style="dashed,filled"', "loop-start": 'shape=hexagon, style="filled"',
    "loop-end": 'shape=hexagon, style="filled"', "io": 'shape=parallelogram, style="filled"',
    "merge": 'shape=circle, style="filled"', "store": 'shape=cylinder, style="filled"',
    "ghost": 'shape=box, style="dashed,filled", fontcolor="#757575"', "note": 'shape=note, style="filled"',
}


def to_dot(view):
    lines = ["digraph G {",
             f'  graph [rankdir=TB, charset="UTF-8", label="{dot_text(view.get("title", ""))}", labelloc=t];',
             f'  node [fontname="{dot_text(FONT.split(",")[0])}", fontsize=11];',
             '  edge [fontsize=10];']
    for node in view["nodes"]:
        rows = _tiers(view, node)
        change = node.get("change", "same")
        fill, stroke = TYPE_STYLE.get(node["type"], ("#ffffff", "#37474f"))
        extra = ""
        if change in CHANGE_TEXT:
            rows = [f"【{CHANGE_TEXT[change]}】"] + rows
            fill, stroke, width = CHANGE_STYLE[change]
            extra = f", penwidth={width:g}"
        label = "\n".join(rows)
        shape = _DOT_SHAPE.get(node["type"], 'shape=box, style="filled"')
        lines.append(f'  "{dot_text(node["id"])}" [label="{dot_text(label)}", {shape}, '
                     f'fillcolor="{fill}", color="{stroke}"{extra}];')
    for edge in view["edges"]:
        label = edge.get("label") or ""
        change = edge.get("change", "same")
        if change in CHANGE_TEXT:
            label = f"{label} 【{CHANGE_TEXT[change]}】".strip()
        attrs = [f'label="{dot_text(label)}"'] if label else []
        if edge["type"] == "call-indirect":
            attrs.append("style=dashed")
        color = {"added": "#2e7d32", "removed": "#c62828"}.get(change, EDGE_COLOR.get(edge["type"]))
        if color:
            attrs.append(f'color="{color}"')
        lines.append(f'  "{dot_text(edge["from"])}" -> "{dot_text(edge["to"])}"'
                     + (f" [{', '.join(attrs)}]" if attrs else "") + ";")
    if any(n.get("change", "same") != "same" for n in view["nodes"]) or "diff" in view:
        lines.append('  subgraph cluster_legend { label="凡例";')
        lines.append('    "legend:added" [label="追加 = 緑枠", shape=box, color="#2e7d32", penwidth=3];')
        lines.append('    "legend:removed" [label="削除 = 赤・取り消し線", shape=box, style=filled, '
                     'fillcolor="#fde0e0", color="#c62828"];')
        lines.append('    "legend:changed" [label="変更 = 黄", shape=box, style=filled, fillcolor="#fff59d", '
                     'color="#f9a825"];')
        lines.append("  }")
    for warning in view.get("warnings", []):
        lines.append(f"  // {warning['level']}: {_comment(warning['message'])}")
    lines.append("}")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- text metrics
def text_width(text, size=FONT_SIZE):
    width = 0.0
    for ch in text:
        width += size * (1.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 0.6)
    return width


def wrap(text, size=FONT_SIZE, limit=WRAP):
    """Break one row into lines of at most ``limit`` px (prefer spaces); at most MAX_LINES lines."""
    lines, current = [], ""
    for ch in text:
        if text_width(current + ch, size) > limit and current:
            cut = current.rfind(" ")
            if cut > len(current) // 2:
                lines.append(current[:cut])
                current = current[cut + 1:] + ch
            else:
                lines.append(current)
                current = ch
        else:
            current += ch
    lines.append(current)
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def _num(value):
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


# ----------------------------------------------------------------------------- layout
class Box:
    __slots__ = ("id", "node", "rows", "w", "h", "x", "y", "rank", "dummy", "badge", "two_tier", "pad")

    def __init__(self, node_id, node=None):
        self.id = node_id
        self.node = node
        self.rows = []
        self.w = self.h = 0.0
        self.x = self.y = 0.0
        self.rank = 0
        self.dummy = node is None
        self.badge = 0.0
        self.two_tier = False
        self.pad = (0.0, 0.0)

    @property
    def cx(self):
        return self.x + self.w / 2


def _size(view, node):
    box = Box(node["id"], node)
    kind = view["kind"]
    box.two_tier = kind == "calltree" and node["type"] in ("function", "ghost")
    rows = []
    for index, row in enumerate(_tiers(view, node, cut_mark=False)):
        small = (box.two_tier and index == 0) or (not box.two_tier and index > 0)
        size = SMALL if small else FONT_SIZE
        rows.append((wrap(row, size) if row else [""], size, index))
    box.rows = rows
    text_w = max(text_width(line, size) for lines, size, _ in rows for line in lines)
    text_h = sum(len(lines) * (size + 4) for lines, size, _ in rows)
    node_type = node["type"]
    pad_x, pad_y = 14.0, 10.0
    if node_type in ("decision", "variant"):
        w, h = text_w * 1.5 + 30, text_h * 1.7 + 24
    elif node_type in ("loop-start", "loop-end"):
        w, h = text_w + 50, text_h + 2 * pad_y
    elif node_type == "io":
        w, h = text_w + 50, text_h + 2 * pad_y
    elif node_type in ("start", "end", "return"):
        h = text_h + 2 * pad_y
        w = text_w + h + 10
    elif node_type == "function":
        w, h = text_w + 2 * pad_x + 16, text_h + 2 * pad_y
    elif node_type == "merge":
        w, h = max(text_w + 24, 40), max(text_h + 12, 30)
    else:
        w, h = text_w + 2 * pad_x, text_h + 2 * pad_y
    if box.two_tier:
        h += 6
    if node.get("cut"):
        w += 10
    box.w, box.h = max(w, 60.0), max(h, 30.0)
    if node.get("change", "same") in CHANGE_TEXT:
        box.badge = 16.0
    return box


def layout(view):
    """Positions of every node: {id: Box}, the edge routes [(edge, [(x, y), …])] and the canvas size."""
    boxes = {}
    order = []
    for node in view["nodes"]:
        if node["id"] in boxes:
            continue
        boxes[node["id"]] = _size(view, node)
        order.append(node["id"])
    edges = [e for e in view["edges"] if e["from"] in boxes and e["to"] in boxes]
    succ = {n: [] for n in order}
    for edge in edges:
        if edge["from"] != edge["to"]:
            succ[edge["from"]].append(edge["to"])
    # back edges by DFS in view order
    state, back = {}, set()
    for root in order:
        if root in state:
            continue
        stack = [(root, iter(succ[root]))]
        state[root] = 1
        while stack:
            node, children = stack[-1]
            advanced = False
            for child in children:
                if state.get(child) == 1:
                    back.add((node, child))
                elif child not in state:
                    state[child] = 1
                    stack.append((child, iter(succ[child])))
                    advanced = True
                    break
            if not advanced:
                state[node] = 2
                stack.pop()
    dag = {n: [] for n in order}
    for edge in edges:
        u, v = edge["from"], edge["to"]
        if u == v:
            continue
        if (u, v) in back:
            u, v = v, u
        if v not in dag[u]:
            dag[u].append(v)
    indeg = {n: 0 for n in order}
    for u in order:
        for v in dag[u]:
            indeg[v] += 1
    rank = {n: 0 for n in order}
    queue = [n for n in order if indeg[n] == 0]
    seen = 0
    while seen < len(queue):
        u = queue[seen]
        seen += 1
        for v in dag[u]:
            rank[v] = max(rank[v], rank[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    for n in order:
        boxes[n].rank = rank[n]
    # chains with dummy nodes for edges spanning more than one rank
    routes = []
    dummies = 0
    ranks = {}
    for n in order:
        ranks.setdefault(rank[n], []).append(n)
    links = []          # (upper, lower) pairs between adjacent ranks, for ordering
    notes = []
    span = sum(max(0, abs(rank[e["from"]] - rank[e["to"]]) - 1) for e in edges if e["from"] != e["to"])
    routed = span <= MAX_DUMMIES
    if not routed:
        notes.append(f"辺が多い(長い辺の通過点 {span} > {MAX_DUMMIES})ため、長い辺と戻りの辺は直線で描いた"
                     "(箱を横切ることがある)")
    for edge in edges:
        u, v = edge["from"], edge["to"]
        if u == v:
            routes.append((edge, [u], "self"))
            continue
        reverse = (u, v) in back
        top, bottom = (v, u) if reverse else (u, v)
        chain = [top]
        for r in range(rank[top] + 1, rank[bottom]) if routed else ():
            dummies += 1
            dummy = f"\0dummy{dummies}"
            boxes[dummy] = Box(dummy)
            boxes[dummy].w, boxes[dummy].h, boxes[dummy].rank = 12.0, 1.0, r
            ranks.setdefault(r, []).append(dummy)
            chain.append(dummy)
        chain.append(bottom)
        for a, b in zip(chain, chain[1:]):
            links.append((a, b))
        routes.append((edge, chain, ("back" if reverse else "forward") if routed else
                       ("straight-back" if reverse else "straight")))
    # ordering: barycenter sweeps, stable
    levels = sorted(ranks)
    position = {}
    for r in levels:
        for i, n in enumerate(ranks[r]):
            position[n] = i
    ups, downs = {}, {}
    for a, b in links:
        downs.setdefault(a, []).append(b)
        ups.setdefault(b, []).append(a)
    for _ in range(4):
        for r in levels[1:]:
            _reorder(ranks[r], ups, position)
        for r in reversed(levels[:-1]):
            _reorder(ranks[r], downs, position)
    # y by rank rows
    margin = 20.0
    gap_x, gap_y = 28.0, 46.0
    top = 0.0
    row_y = {}
    for r in levels:
        height = max(boxes[n].h + boxes[n].badge for n in ranks[r])
        row_y[r] = (top, height)
        top += height + gap_y
    # x: pack, then pull toward neighbours (keeping order and gaps)
    for r in levels:
        x = 0.0
        for n in ranks[r]:
            boxes[n].x = x
            x += boxes[n].w + gap_x
    for _ in range(3):
        for r in levels[1:]:
            _align(ranks[r], ups, boxes, gap_x)
        for r in reversed(levels[:-1]):
            _align(ranks[r], downs, boxes, gap_x)
    left = min((boxes[n].x for n in boxes), default=0.0)
    for box in boxes.values():
        box.x = round(box.x - left + margin, 1)
        y0, height = row_y[box.rank]
        if box.dummy:       # a long edge passes the whole row vertically, beside the boxes
            box.y, box.h = y0, height
        else:
            box.y = round(y0 + box.badge + (height - box.h - box.badge) / 2, 1)
    width = max((b.x + b.w for b in boxes.values()), default=0.0) + margin
    height = (top - gap_y if levels else 0.0)
    # routes as point lists
    paths = []
    side = max((b.x + b.w for b in boxes.values() if not b.dummy), default=0.0)
    back_count = 0
    for edge, chain, how in routes:
        if how == "self":
            b = boxes[chain[0]]
            right, cy = b.x + b.w, b.y + b.h / 2
            points = [(right, cy - 6), (right + 18, cy - 6), (right + 18, cy + 6), (right, cy + 6)]
        elif how.startswith("straight"):
            upper, lower = boxes[chain[0]], boxes[chain[-1]]
            points = [(upper.cx, upper.y + upper.h), (lower.cx, lower.y)]
            if how == "straight-back":
                points.reverse()
        elif how == "back" and len(chain) == 2:
            back_count += 1
            upper, lower = boxes[chain[0]], boxes[chain[1]]
            x = max(upper.x + upper.w, lower.x + lower.w) + 14 + 10 * back_count
            side = max(side, x)
            points = [(lower.x + lower.w, lower.y + lower.h / 2), (x, lower.y + lower.h / 2),
                      (x, upper.y + upper.h / 2), (upper.x + upper.w, upper.y + upper.h / 2)]
        else:
            # vertical inside the rows, slanted only in the gaps between rows: no box is crossed
            first, last = boxes[chain[0]], boxes[chain[-1]]
            first_bottom = row_y[first.rank][0] + row_y[first.rank][1]
            points = [(first.cx, first.y + first.h), (first.cx, first_bottom)]
            for dummy in chain[1:-1]:
                d = boxes[dummy]
                points.append((d.cx, d.y))
                points.append((d.cx, d.y + d.h))
            points.append((last.cx, row_y[last.rank][0]))
            points.append((last.cx, last.y))
            if how == "back":
                points.reverse()
        cleaned = []
        for point in ((round(x, 1), round(y, 1)) for x, y in points):
            if not cleaned or cleaned[-1] != point:
                cleaned.append(point)
        paths.append((edge, cleaned))
    width = max(width, side + margin + 10)
    real = {k: b for k, b in boxes.items() if not b.dummy}
    return real, paths, width, height, notes


def _reorder(row, neighbours, position):
    def key(item):
        index, node = item
        near = [position[n] for n in neighbours.get(node, ()) if n in position]
        return (sum(near) / len(near) if near else index, index)

    ordered = [node for _, node in sorted(enumerate(row), key=key)]
    row[:] = ordered
    for i, node in enumerate(row):
        position[node] = i


def _align(row, neighbours, boxes, gap):
    """Move boxes toward the mean centre of their neighbours, keeping the order and the gaps.

    The desired positions are packed once from the left and once from the right; the mean of the two
    is then made non-overlapping by a last pass from the left.
    """
    if not row:
        return
    widths = [boxes[n].w for n in row]
    desired = []
    for node in row:
        box = boxes[node]
        near = [boxes[n].cx for n in neighbours.get(node, ())]
        desired.append((sum(near) / len(near) - box.w / 2) if near else box.x)
    from_left, edge = [], None
    for x, w in zip(desired, widths):
        x = x if edge is None else max(x, edge + gap)
        from_left.append(x)
        edge = x + w
    from_right, edge = [0.0] * len(row), None
    for i in range(len(row) - 1, -1, -1):
        x = desired[i] if edge is None else min(desired[i], edge - gap - widths[i])
        from_right[i] = x
        edge = x
    edge = None
    for i, node in enumerate(row):
        x = (from_left[i] + from_right[i]) / 2
        x = x if edge is None else max(x, edge + gap)
        boxes[node].x = x
        edge = x + widths[i]


# ----------------------------------------------------------------------------- svg
def _text(x, y, text, size=FONT_SIZE, anchor="middle", fill="#212121", weight=None, extra=""):
    attrs = f'x="{_num(x)}" y="{_num(y)}" font-size="{size}" text-anchor="{anchor}" fill="{fill}"'
    if weight:
        attrs += f' font-weight="{weight}"'
    return f"<text {attrs}{extra}>{escape(text)}</text>"


def _shape(box, fill, stroke, width, dashed):
    x, y, w, h = box.x, box.y, box.w, box.h
    node_type = box.node["type"]
    dash = ' stroke-dasharray="5 3"' if dashed else ""
    style = f'fill="{fill}" stroke="{stroke}" stroke-width="{_num(width)}"{dash}'
    if node_type in ("decision", "variant"):
        pts = [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
        return [f'<polygon points="{_pts(pts)}" {style}/>']
    if node_type in ("loop-start", "loop-end"):
        d = 18
        pts = [(x + d, y), (x + w - d, y), (x + w, y + h / 2), (x + w - d, y + h), (x + d, y + h), (x, y + h / 2)]
        return [f'<polygon points="{_pts(pts)}" {style}/>']
    if node_type == "io":
        d = 16
        pts = [(x + d, y), (x + w, y), (x + w - d, y + h), (x, y + h)]
        return [f'<polygon points="{_pts(pts)}" {style}/>']
    if node_type in ("start", "end", "return"):
        return [f'<rect x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}" rx="{_num(h / 2)}" {style}/>']
    if node_type == "function":
        return [f'<rect x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}" rx="2" {style}/>',
                f'<line x1="{_num(x + 8)}" y1="{_num(y)}" x2="{_num(x + 8)}" y2="{_num(y + h)}" stroke="{stroke}"/>',
                f'<line x1="{_num(x + w - 8)}" y1="{_num(y)}" x2="{_num(x + w - 8)}" y2="{_num(y + h)}" '
                f'stroke="{stroke}"/>']
    if node_type == "merge":
        return [f'<ellipse cx="{_num(x + w / 2)}" cy="{_num(y + h / 2)}" rx="{_num(w / 2)}" ry="{_num(h / 2)}" '
                f'{style}/>']
    if node_type == "store":
        return [f'<rect x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}" {style}/>',
                f'<line x1="{_num(x + 10)}" y1="{_num(y)}" x2="{_num(x + 10)}" y2="{_num(y + h)}" stroke="{stroke}"/>']
    return [f'<rect x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}" rx="4" {style}/>']


def _pts(points):
    return " ".join(f"{_num(x)},{_num(y)}" for x, y in points)


def _node_svg(view, box):
    node = box.node
    change = node.get("change", "same")
    fill, stroke = TYPE_STYLE.get(node["type"], ("#ffffff", "#37474f"))
    width = 1.4
    if change in CHANGE_STYLE:
        fill, stroke, width = CHANGE_STYLE[change]
    dashed = node["type"] in ("ghost", "variant")
    attrs = (f'class="node" data-id={quoteattr(node["id"])} data-type="{node["type"]}" '
             f'data-change="{change}" data-bbox="{_num(box.x)} {_num(box.y)} {_num(box.w)} {_num(box.h)}"')
    if node["type"] == "ghost":
        attrs += ' opacity="0.75"'
    parts = [f"<g {attrs}>"]
    title = node["label"] if not node.get("detail") else f"{node['detail']} / {node['label']}"
    location = node.get("location")
    if location:
        title += f" ({location['file']}:{location['line']})"
    parts.append(f"<title>{escape(title)}</title>")
    parts.extend(_shape(box, fill, stroke, width, dashed))
    lines = []
    for row_lines, size, index in box.rows:
        for line in row_lines:
            lines.append((line, size, index))
    total = sum(size + 4 for _, size, _ in lines)
    cx = box.x + box.w / 2
    if box.two_tier:
        upper = len(box.rows[0][0]) * (SMALL + 4) + 8
        divider = box.y + upper
        parts.append(f'<line x1="{_num(box.x)}" y1="{_num(divider)}" x2="{_num(box.x + box.w)}" y2="{_num(divider)}" '
                     f'stroke="{stroke}" stroke-width="0.8"/>')
        y = box.y + 4
        for line, size, index in lines:
            y += size + 4
            if index == 1 and y < divider + size + 4:
                y = divider + size + 6
            if line:
                parts.append(_line(cx, y - 4, line, size, index, change, two_tier=True))
    else:
        y = box.y + (box.h - total) / 2
        for line, size, index in lines:
            y += size + 4
            if line:
                parts.append(_line(cx, y - 4, line, size, index, change))
    if change in CHANGE_TEXT:
        badge_w = text_width(CHANGE_TEXT[change], SMALL) + 8
        parts.append(f'<rect x="{_num(box.x)}" y="{_num(box.y - 15)}" width="{_num(badge_w)}" height="14" rx="2" '
                     f'fill="{CHANGE_STYLE[change][1]}"/>')
        parts.append(_text(box.x + 4, box.y - 4, CHANGE_TEXT[change], SMALL, "start", "#ffffff", "bold"))
    if node.get("cut"):
        parts.append(_text(box.x + box.w - 6, box.y + box.h - 4, "⋯", FONT_SIZE, "end", "#c62828", "bold"))
    parts.append("</g>")
    return "".join(parts)


def _line(cx, y, line, size, index, change, two_tier=False):
    main = (index == 1) if two_tier else (index == 0)
    color = "#212121" if main else "#546e7a"
    weight = "bold" if main and two_tier else None
    text = line
    extra = ' text-decoration="line-through"' if change == "removed" else ""
    out = _text(cx, y, text, size, "middle", color, weight, extra)
    if change == "removed" and text:
        half = text_width(text, size) / 2
        out += (f'<line x1="{_num(cx - half)}" y1="{_num(y - size / 3)}" x2="{_num(cx + half)}" '
                f'y2="{_num(y - size / 3)}" stroke="#c62828" stroke-width="1.2"/>')
    return out


def _edge_svg(edge, points):
    change = edge.get("change", "same")
    color = {"added": "#2e7d32", "removed": "#c62828"}.get(change, EDGE_COLOR.get(edge["type"], "#455a64"))
    dashed = edge["type"] == "call-indirect" or edge.get("certainty") == "candidate"
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    marker = {"#2e7d32": "arrow-green", "#c62828": "arrow-red"}.get(color, "arrow")
    attrs = (f'class="edge" data-from={quoteattr(edge["from"])} data-to={quoteattr(edge["to"])} '
             f'data-type="{edge["type"]}" data-change="{change}"'
             + (' data-certainty="candidate"' if dashed else ""))
    parts = [f"<g {attrs}>",
             f'<polyline points="{_pts(points)}" fill="none" stroke="{color}" stroke-width="1.4"{dash} '
             f'marker-end="url(#{marker})"/>']
    label = edge.get("label") or ""
    if change in CHANGE_TEXT:
        label = f"{label} 【{CHANGE_TEXT[change]}】".strip()
    if label:
        (x1, y1), (x2, y2) = points[0], points[1]
        lx, ly = x1 + (x2 - x1) * 0.45, y1 + (y2 - y1) * 0.45
        parts.append(_text(lx + 4, ly + 4, label, SMALL, "start", color, None,
                           ' stroke="#ffffff" stroke-width="3" paint-order="stroke"'))
    parts.append("</g>")
    return "".join(parts)


def to_svg(view):
    boxes, paths, graph_w, graph_h, notes = layout(view)
    title = view.get("title", "")
    diff = any(n.get("change", "same") != "same" for n in view["nodes"]) or "diff" in view
    candidates = any(e["type"] == "call-indirect" for e in view["edges"])
    header = 40.0
    legend_rows = []
    if diff:
        legend_rows.append("diff")
    if candidates or view["kind"] == "calltree":
        legend_rows.append("calls")
    legend_h = 30.0 * len(legend_rows)
    offset_y = header + legend_h + 10
    warnings = list(view.get("warnings", [])) + [{"level": "info", "message": n} for n in notes]
    warn_lines = []
    for warning in warnings:
        text = f"[{warning['level']}] {warning['message']}"
        location = warning.get("location")
        if location:
            text += f" ({location['file']}:{location['line']})"
        warn_lines.extend(wrap(text, SMALL, 900))
    warn_h = (len(warn_lines) * (SMALL + 5) + 30) if warn_lines else 0.0
    width = max(graph_w, 560.0, max((text_width(l, SMALL) + 40 for l in warn_lines), default=0.0))
    height = offset_y + graph_h + 30 + warn_h
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{_num(width)}" height="{_num(height)}" '
           f'viewBox="0 0 {_num(width)} {_num(height)}" font-family={quoteattr(FONT)} '
           f'data-kind="{view["kind"]}">',
           f"<title>{escape(title)}</title>",
           "<defs>"]
    for name, color in (("arrow", "#455a64"), ("arrow-green", "#2e7d32"), ("arrow-red", "#c62828")):
        out.append(f'<marker id="{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker>')
    out.append("</defs>")
    out.append(f'<rect x="0" y="0" width="{_num(width)}" height="{_num(height)}" fill="#ffffff"/>')
    out.append(_text(20, 26, title, 16, "start", "#212121", "bold"))
    y = header
    for row in legend_rows:
        out.append(f'<g class="legend" transform="translate(20,{_num(y)})">')
        if row == "diff":
            out.append(_text(0, 16, "凡例", SMALL, "start", "#212121", "bold"))
            x = 40.0
            for change, text in (("added", "追加 = 緑枠"), ("removed", "削除 = 赤・取り消し線"), ("changed", "変更 = 黄")):
                fill, stroke, sw = CHANGE_STYLE[change]
                out.append(f'<rect x="{_num(x)}" y="3" width="18" height="16" fill="{fill}" stroke="{stroke}" '
                           f'stroke-width="{_num(sw)}"/>')
                out.append(_text(x + 24, 16, text, SMALL, "start", "#212121"))
                x += 24 + text_width(text, SMALL) + 24
        else:
            out.append(_text(0, 16, "線", SMALL, "start", "#212121", "bold"))
            out.append('<line x1="40" y1="11" x2="80" y2="11" stroke="#455a64" stroke-width="1.4"/>')
            out.append(_text(86, 16, "確定の呼び出し", SMALL, "start", "#212121"))
            out.append('<line x1="200" y1="11" x2="240" y2="11" stroke="#616161" stroke-width="1.4" '
                       'stroke-dasharray="6 4"/>')
            out.append(_text(246, 16, "候補(関数ポインタ経由)", SMALL, "start", "#212121"))
        out.append("</g>")
        y += 30
    out.append(f'<g class="graph" transform="translate(0,{_num(offset_y)})">')
    out.append('<g class="edges">')
    for edge, points in paths:
        out.append(_edge_svg(edge, points))
    out.append("</g>")
    out.append('<g class="nodes">')
    for box in boxes.values():
        out.append(_node_svg(view, box))
    out.append("</g></g>")
    if warn_lines:
        y = offset_y + graph_h + 30
        out.append(f'<g class="warnings" transform="translate(20,{_num(y)})">')
        out.append(_text(0, 14, "注意", SMALL + 1, "start", "#bf360c", "bold"))
        for i, line in enumerate(warn_lines):
            out.append(_text(0, 14 + (i + 1) * (SMALL + 5), line, SMALL, "start", "#4e342e"))
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"
