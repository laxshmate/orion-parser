from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''                nodes.add((node.kind, *place(node.kind, start, end)))
''','''                nodes.add((node.kind, start, end, node.end))
''')
r('''    for kind, start, end in nodes:
        if kind == "Binary" and end < sequences.get(start, 0) and source[first.after_trivia(end):][:1] == ",":''','''    for kind, start, end, own_end in sorted(nodes):
        if kind == "Binary" and end < sequences.get(start, 0) and source[first.after_trivia(own_end):][:1] == ",":''')
r('''        if (not KINDS[kind] & types[start, end] and''','''        if (not KINDS[kind] & types.get(place(kind, start, end), frozenset()) and''')
r('''    for kind, start, end in nodes:
        at[start, end].add(kind)
''','''    for kind, start, end, _ in nodes:
        at[place(kind, start, end)].add(kind)
''')
f.w()
