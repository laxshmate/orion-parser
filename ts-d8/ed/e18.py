from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''"NullableType": "TSJSDocNullableType",''','''"NullableType": "TSJSDocNullableType TSJSDocUnknownType",''')
f.cut('''        pos, count = self.start, len(self.at_signs)
''','''    def decorator(self, modifiers):''','''        outer, self.behind = self.behind, None
        result = super().parameter(outer_await, certain, in_async)
        self.behind, pos = outer, self.behind
        if result is not None and pos is not None and _NO_BRACKET.match(self.text, pos):
            self.finish("Dropped value", pos)
        return result

    def modifiers(self, *arguments, **options):
        kept = self.behind
        result = super().modifiers(*arguments, **options)
        self.behind = self.start if kept is None else kept
        return result

''')
r('''        self.nodes, self.bases,''','''        self.behind = -1    # where the name of the parameter starts, or its "..."
        self.nodes, self.bases,''')
r('''    dropped |= decorators - shown    # the reference has no place for them in its tree
    for kind, start, end in nodes:
''','''    dropped |= decorators - shown    # the reference has no place for them in its tree
    sequences = {start: end for (start, end), names in types.items() if "SequenceExpression" in names}
    for kind, start, end in nodes:
        if kind == "Binary" and end < sequences.get(start, 0) and source[first.after_trivia(end):][:1] == ",":
            continue    # the first expressions of a longer sequence
''')
r('''    print(dict(counts))
''','''    if options.different:
        options.different.write_text("".join(different), encoding="utf-8")
    print(dict(counts))
''')
r('''        for what, kind, start, end in found or ():''','''        if found:
            different.append(json.dumps({"name": name, "source": source}) + "\\n")
        for what, kind, start, end in found or ():''')
r('''    counts, shown =''','''    different = []
    counts, shown =''')
r('''    arguments.add_argument("--length",''','''    arguments.add_argument("--different", type=Path, help="write the files with differences there, as --cases reads them")
    arguments.add_argument("--length",''')
f.w()
