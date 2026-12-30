from lib import F
f=F("typescript/declarations.py"); r=f.r
r('''        super().p_binding_object(p)
        p.slice[0].name_end''','''        super().p_binding_object(p)
        p[0]["$binding"] = True
        p.slice[0].name_end''')
f.w()
f=F("typescript/estree.py"); r=f.r
r('''    if kind == "ArrayPattern" and not node.get("$binding"):
        for element in node.get("elements") or ():
''','''    if kind in {"ArrayPattern", "ObjectPattern"} and not node.get("$binding"):
        for element in node.get("elements" if kind == "ArrayPattern" else "properties") or ():
''')
f.w()
