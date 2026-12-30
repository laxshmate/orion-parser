from lib import F
f=F("typescript/reader.py"); r=f.r
r('''NO_DECISIONS = dict.fromkeys(("arrow", "type arguments", "bound", "signature", "global", "parameter", "nested parameter", "await"), frozenset())''',
'''NO_DECISIONS = dict.fromkeys(("arrow", "type arguments", "base arguments", "index", "modifier", "bound", "signature", "global", "parameter",
                              "nested parameter", "await"), frozenset())''')
r('''        ``arrow``: the parameters of an arrow function; ``type arguments``: those of a call; ``bound``: the word "extends" before
        the bound of an inferred type; ``signature``: the parameters of a type; ``global``: the word before the declarations of all files;
''','''        ``arrow``: the parameters of an arrow function; ``type arguments``: those of an expression; ``base arguments``: those behind
        the expression of a base class or an interface; ``index``: the brackets of an index signature; ``modifier``: a word that is one;
        ``bound``: the word "extends" before the bound of an inferred type; ``signature``: the parameters of a type; ``global``: the word
        before the declarations of all files;
''')
r('''        if self.tok in {"<", "<<"}:
            self.decisions.append(("type arguments", self.start))
        self.optional_type_arguments()
''','''        if self.tok == "<":
            self.decisions.append(("base arguments", self.start))
        self.optional_type_arguments()
''')
r('''    def index_signature(self, pos):
''','''    def index_signature(self, pos):
        self.decisions.append(("index", self.start))
''')
r('''            pos, tok = self.full, self.tok
            if tok == "const" and constants:''','''            pos, tok, start = self.full, self.tok, self.start
            if tok == "const" and constants:''')
r('''                return
            found.add(tok, 0, pos, self.full)
''','''                return
            self.decisions.append(("modifier", start))
            found.add(tok, 0, pos, self.full)
''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
r('''            elif (same_line or token.lexpos in self.decisions["type arguments"]) and accepts_lookahead(parser, "TYPE_LT"):''',
'''            elif (same_line or token.lexpos in self.decisions["base arguments"]) and accepts_lookahead(parser, "TYPE_LT"):''')
f.cut('''            first = peek()
            if first and first.type in {"ELLIPSIS", "RBRACKET"}:
                token.type = "TS_INDEX_OPEN"''','''        elif token.type == "LBRACE" and accepts_lookahead(parser, "TS_OBJECT"):''','''            if token.lexpos in self.decisions["index"] or hasattr(token, "missing_identifier"):
                token.type = "TS_INDEX_OPEN"
''')
r('''                if self.parameter_modifier_before(token, peek):''','''                if token.lexpos in self.decisions["modifier"]:''')
f.w()
