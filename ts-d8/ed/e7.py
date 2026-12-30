from lib import F
f=F("typescript/estree.py")
f.r('''    return self.fix(node["typeAnnotation"])
''','''    inner = node["typeAnnotation"]
    while inner["type"] == "TSParenthesizedType":
        inner = inner["typeAnnotation"]
    return self.fix(inner)
''')
f.w()
