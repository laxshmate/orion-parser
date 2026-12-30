from lib import F
f=F("typescript/declarations.py"); r=f.r
r("                for _, args in clause.elements:","                for _, args, _ in clause.elements:")
r('''            expr, arguments = expr["expression"], expr["typeArguments"]
''','''            expr, arguments = expr["expression"], expr["typeArguments"]
            if self.track_spans and expr["type"] == "ChainExpression":
                expr.setdefault("range", list(expr["expression"]["range"]))
''')
f.w()
f=F("javascript/pipeline.py"); r=f.r
r('''                "LPAREN", "ASSIGN", "SEMICOLON", "RBRACE", "QUESTION", "COLON", "COMMA",
            }):''','''                "LPAREN", "ASSIGN", "SEMICOLON", "RBRACE", "QUESTION", "COLON", "COMMA",
            } or modifier == "CLASS_ACCESSOR" and buffered.type == "MULTIPLY"):''')
f.w()
