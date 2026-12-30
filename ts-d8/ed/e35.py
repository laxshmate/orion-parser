from lib import F
f=F("typescript/estree.py"); r=f.r
r('''        node = super().apply_table(node)
        if bodyless_global:''','''        decorators = node.get("decorators")
        node = super().apply_table(node)
        if decorators and not node.get("decorators"):
            note_dropped(self, decorators)      # the reference shows them at classes, their members and parameters only
        if bodyless_global:''')
r('''        node["value"] = None           # the reference drops the initializer of an abstract property
''','''        note_dropped(self, [value])
        node["value"] = None           # the reference drops the initializer of an abstract property
''')
r('''            # `...x = 1` (a parameter): the initializer is dropped
''','''            # `...x = 1` (a parameter): the initializer is dropped
            if initialized is None:
                note_dropped(self, [argument["right"]])
''')
r('''                if part.get("type") == "Identifier" and "range" in part:
                    self''','''                if part.get("type") == "Identifier" and "range" in part and (part is node["property"] or part["range"][0] == span[0]):
                    self''')
f.w()
