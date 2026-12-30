from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''    "LiteralType": "TSLiteralType UnaryExpression",''','''    "LiteralType": "TSLiteralType UnaryExpression", "NullableType": "TSJSDocNullableType", "NonNullableType": "TSJSDocNonNullableType",
    "Class": "ClassDeclaration", "Function": "FunctionDeclaration TSDeclareFunction",''')
r('''ONLY_ENDS = {"Interface",''','''ONLY_ENDS = {"Class", "ClassDeclaration", "Function", "FunctionDeclaration", "TSDeclareFunction", "Interface",''')
r('''"TSImportEqualsDeclaration"}
''','''"TSImportEqualsDeclaration"}
_NO_BRACKET = re.compile(r"(?:[\\w$\\\\\\s]|/\\*[\\s\\S]*?\\*/|//.*)*\\.\\.\\.")
''')
r('''from pathlib import Path
''','''from pathlib import Path
import re
''')
r('''    def decorator(self, modifiers):''','''    def parameter(self, outer_await, certain=True, in_async=0):
        """The reference has no place for the value of a rest parameter."""
        pos, count = self.start, len(self.at_signs)
        result = super().parameter(outer_await, certain, in_async)
        if result is not None:
            if len(self.at_signs) > count:
                pos = max(node.end for node in self.nodes if node.kind == "Decorator" and pos <= node.end <= result.end)
            if _NO_BRACKET.match(self.text, pos):
                self.finish("Dropped value", pos)
        return result

    def decorator(self, modifiers):''')
r('''                types[place(item["type"], *item["range"])].add(item["type"])
''','''                types[place(item["type"], *item["range"])].add(item["type"])
                if item["type"] == "TSImportType" and "source" not in item:
                    dropped.add(tuple(item["range"]))
''')
r('''kind != "Declarator"''','''kind not in {"Declarator", "LiteralType"}''')
f.w()
