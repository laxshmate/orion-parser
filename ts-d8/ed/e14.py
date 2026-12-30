from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''    "ThisType": "TSTypePredicate TSThisType",''','''    "LiteralType": "TSLiteralType UnaryExpression", "ThisType": "TSTypePredicate TSThisType",''')
r('''UNCHECKED = frozenset("JSXMemberExpression TSThisType ''','''UNCHECKED = frozenset("JSXMemberExpression TSThisType TSLiteralType ''')
r('''    def decorator(self, modifiers):''','''    def field(self, pos, modifiers, name, question):
        """The reference drops the value of an abstract property."""
        start = self.full
        result = super().field(pos, modifiers, name, question)
        if modifiers is not None and "abstract" in modifiers.kinds:
            self.finish("Dropped value", start)
        return result

    def initializer(self):
        start = self.full
        result = super().initializer()
        if result is not None:
            self.finish("Value", start)
        return result

    def decorator(self, modifiers):''')
r('''    def place(kind, start, end):
''','''    # The tree counts in units of UTF-16.
    wide = [offset for offset, char in enumerate(source) if ord(char) > 0xffff]
    values, abstract = [], []

    def place(kind, start, end):
''')
r('''            start = min(first.after_trivia(node.pos), node.end)
''','''            start, end = min(first.after_trivia(node.pos), node.end), node.end
            text = source[start:end]
            if wide:
                start, end = start + bisect_left(wide, start), end + bisect_left(wide, end)
''')
r('''                decorators.add((start, node.end))
''','''                decorators.add((start, end))
''')
r('''                dropped.add((start, node.end))
            elif node.kind in KINDS and source[start:node.end] not in {"import", "import.defer"}:
                nodes.add((node.kind, *place(node.kind, start, node.end)))
''','''                dropped.add((start, end))
            elif node.kind == "Value":
                values.append((start, end))
            elif node.kind == "Dropped value":
                abstract.append((start, end))
            elif node.kind in KINDS and text not in {"import", "import.defer"}:
                nodes.add((node.kind, *place(node.kind, start, end)))
''')
r('''    dropped |= decorators''','''    for start, end in abstract:
        dropped.update(max([value for value in values if start <= value[0] and value[1] <= end], key=lambda value: value[1] - value[0], default=())
                       and [max([value for value in values if start <= value[0] and value[1] <= end], key=lambda value: value[1] - value[0])])
    dropped |= decorators''')
r('''import argparse
''','''import argparse
from bisect import bisect_left
''')
r('''print(f"{what}: {kind} {start}-{end} {source[start:end][:60]!r} in {name} {source[:200]!r}")''','''print(f"{what}: {kind} {start}-{end} {source[start:end][:60]!r} in {name} {source[:options.length]!r}")''')
r('''    options = arguments.parse_args()
''','''    arguments.add_argument("--length", type=int, default=200, help="how much of a source is shown")
    options = arguments.parse_args()
''')
s=f.s
i=s.index("    for start, end in abstract:"); j=s.index("    dropped |= decorators")
f.s=s[:i]+'''    for start, end in abstract:
        inside = [value for value in values if start <= value[0] and value[1] <= end]
        dropped.update(sorted(inside, key=lambda value: value[0] - value[1])[:1])
'''+s[j:]
f.w()
