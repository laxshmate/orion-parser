from lib import F
f=F("typescript/estree.py"); r=f.r
r('''    return chained(node) if "range" in node else None
''','''    inner = node
    while inner["type"] == "TSNonNullExpression":
        inner = inner["expression"]
    return chained(node) if inner["type"] == "ChainExpression" and "range" in node else None
''')
f.w()
