from lib import F
f=F("typescript/reader.py"); r=f.r
r('''                self.next()
                self.decisions.append(("declaration", self.start))
                self.expect("namespace")
''','''                self.next()
                if self.tok == "namespace":
                    self.decisions.append(("declaration", self.start))
                self.expect("namespace")
''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
r('''    def is_declaration(self, token):
        return token.lexpos in self.decisions["declaration"]
''','''    def is_declaration(self, token):
        return token.lexpos in self.decisions["declaration"] or hasattr(token, "missing_identifier")
''')
r('''        elif token.type == "LBRACKET" and token.lexpos in self.decisions["map"] and accepts_lookahead(parser, "MAP_OPEN"):
''','''        elif (token.type == "LBRACKET" and (token.lexpos in self.decisions["map"] or hasattr(token, "missing_identifier"))
              and accepts_lookahead(parser, "MAP_OPEN")):
''')
r('''                if peek() and peek().type == "LBRACKET" and peek().lexpos in self.decisions["map"]:
''','''                if peek() and peek().type == "LBRACKET" and (peek().lexpos in self.decisions["map"] or hasattr(peek(), "missing_identifier")):
''')
f.w()
