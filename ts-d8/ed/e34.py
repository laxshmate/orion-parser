from lib import F
f=F("typescript/reader.py"); r=f.r
r('''        self.decisions.append(("map", self.start))
        self.expect("[")
        self.word()
''','''        self.decisions.append(("map", self.start))
        self.expect("[")
        if self.tok in _RESERVED:
            self.decisions.append(("name", self.start))
        self.word()
''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
r('''                    has_clause = (following.type in {"IDENTIFIER", "LET", "LBRACE", "MULTIPLY"}
                                  or''','''                    has_clause = (following.type in {"IDENTIFIER", "LET", "LBRACE", "MULTIPLY"} and following.value != ""
                                  or''')
f.w()
f=F("typescript/estree.py"); r=f.r
r('''    extends = next((c for c in clauses if c["kind"] == "extends" and c["types"]), None)
''','''    extends = next((c for c in clauses if c["kind"] == "extends"), None)
''')
r('''    if extends is not None:
        first = extends["types"][0]''','''    if extends is not None and extends["types"]:
        first = extends["types"][0]''')
f.w()
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''        if clause == "extends" and bases is not None:
            if "extends" in bases:
                self.finish("Dropped", pos)
            bases.add("extends")
        return result
''','''        if clause == "extends" and bases is not None:
            if "extends" in bases:
                self.finish("Dropped", pos)
            bases.add("extends")    # also before a second clause
        return result
''')
r('''        self.heritage_word, pos, bases = self.tok, self.full, self.bases
        result = super().heritage_clause()
''','''        self.heritage_word, pos, bases = self.tok, self.full, self.bases
        result = super().heritage_clause()
        if bases is not None and self.text.startswith("extends", self.after_trivia(pos)):
            bases.add("extends")
''')
f.w()
