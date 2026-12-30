from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''"TSArrayType TSIndexedAccessType",''','''"TSArrayType TSIndexedAccessType TSOptionalType TSJSDocNullableType TSJSDocNonNullableType",''')
r('''"ImportType": "TSImportType",''','''"ImportType": "TSImportType TSTypeQuery",''')
r('''OTHER = {name: kind for kind, types in KINDS.items() for name in types}
''','''# The reader has no nodes of its own for these, or has them with another range.
UNCHECKED = frozenset("FunctionExpression TemplateLiteral TSTypeParameter AssignmentPattern ObjectPattern ArrayPattern TSImportType".split())
OTHER = {name for types in KINDS.values() for name in types}
# With "export" before them they start at different places.
ONLY_ENDS = {"Interface", "TypeAlias", "Enum", "TSInterfaceDeclaration", "TSTypeAliasDeclaration", "TSEnumDeclaration", "ImportEquals", "TSImportEqualsDeclaration"}
''')
r('''    def statement(self):
        RecordingReader.active = self
        return super().statement()
''','''    def statement(self):
        RecordingReader.active = self
        return super().statement()

    def decorator(self, modifiers):
        pos = self.full
        found = super().decorator(modifiers)
        if found:
            self.finish("Decorator", pos)
        return found
''')
r('''    nodes = collections.Counter()
    for node in readings.nodes(parts):
        if node.kind in KINDS and node.pos >= 0:
            nodes[node.kind, min(first.after_trivia(node.pos), node.end), node.end] += 1
    types = collections.defaultdict(collections.Counter)
''','''    nodes, types, decorators, shown = set(), collections.defaultdict(set), set(), set()

    def place(kind, start, end):
        return (-1 if kind in ONLY_ENDS else start), end

    for node in readings.nodes(parts):
        if node.pos >= 0:
            start = min(first.after_trivia(node.pos), node.end)
            if node.kind == "Decorator":
                decorators.add((start, node.end))
            elif node.kind in KINDS and source[start:node.end] not in {"import", "import.defer"}:
                nodes.add((node.kind, *place(node.kind, start, node.end)))
''')
r('''            if "range" in item and item.get("type") in OTHER:
                types[tuple(item["range"])][item["type"]] += 1
''','''            if item.get("type") in OTHER:
                types[place(item["type"], *item["range"])].add(item["type"])
            elif item.get("type") == "Decorator":
                shown.add(tuple(item["range"]))
''')
f.cut('''    for (kind, start, end), _ in nodes.items():''','''    at = collections''','''    dropped = decorators - shown    # the reference has no place for them in its tree
    for kind, start, end in nodes:
        if (not KINDS[kind] & types[start, end] and (kind != "Declarator" or source[:start].rstrip()[-1:] != "(")
                and not any(outer[0] <= start and end <= outer[1] for outer in dropped)):
            found.append(("not in the tree", kind, start, end))
''')
r('''            if not any(name in''','''            if name not in UNCHECKED and not any(name in''')
f.w()
