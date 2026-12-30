from lib import F
f=F("typescript/reader.py"); r=f.r
r('''"signature", "global", "parameter",
''','''"signature", "declaration", "asserts", "parameter",
''')
r('''``signature``: the parameters of a type; ``global``: the word
        before the declarations of all files;
''','''``signature``: the parameters of a type;
        ``declaration``: the word that tells what a declaration declares; ``asserts``: the word at the start of a type predicate;
''')
r('''            self.next()
            if self.tok == "this":
                self.next()
            else:
                self.name()
            if self.optional("is"):''','''            self.decisions.append(("asserts", self.start))
            self.next()
            if self.tok == "this":
                self.next()
            else:
                self.name()
            if self.optional("is"):''')
r('''    def declarators(self, in_loop):
''','''    def declarators(self, in_loop):
        self.decisions.append(("declaration", self.start))
''')
for n in ("interface","type_alias","enum"):
    r(f'''    def {n}(self, pos):
''',f'''    def {n}(self, pos):
        self.decisions.append(("declaration", self.start))
''')
r('''        tok = self.tok
        if tok == "global":
            self.decisions.append(("global", self.start))
''','''        tok = self.tok
        self.decisions.append(("declaration", self.start))
        if tok == "global":
''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
# helper funcs
f.cut('''    @staticmethod
    def global_declaration_follows(token):''','''    @staticmethod
    def in_decorated_declaration(parser):''','')
f.cut('''    def type_declaration_name(self, head, name, scope):''','''    @staticmethod
    def class_prefix_symbols(parser):''','')
r('''                and accepts_lookahead(parser, "DECL_MODIFIER") and (
                    self.starts_modified_declaration(token, peek)
                    or (not accepts_lookahead(parser, "IDENTIFIER") and self.in_decorated_declaration(parser)
                        and self.is_modifier(token))
                )):''','''                and accepts_lookahead(parser, "DECL_MODIFIER") and self.is_modifier(token)):''')
f.cut('''            using = peek()
            if using and using.value == "using" and self.resource_binding_follows(using, peek(2)):''','''        if token.type == "IDENTIFIER" and token.value == "using" and accepts_lookahead(parser, "USING"):''','''            if self.is_declaration(token):
                token.type = "AWAIT_USING"
                return
''')
f.cut('''            binding = peek()
            decorated = not''','''        if (token.type in {"IDENTIFIER", "RESERVED"} and token.value == "interface"''','''            if self.is_declaration(token) or previous and previous.type == "AWAIT_USING":
                token.type = "USING"
                return
''')
r('''                and not getattr(token, "escaped", False) and accepts_lookahead(parser, "DEFAULT_INTERFACE")):
            self.require_type_declaration_name(token, peek())
''','''                and self.is_declaration(token) and accepts_lookahead(parser, "DEFAULT_INTERFACE")):
''')
r('''(not getattr(token, "escaped", False) or token.lexpos in self.decisions["global"]):''','''(not getattr(token, "escaped", False) or self.is_declaration(token)):''')
f.cut('''                if peek() and peek().lineno == token.lineno and peek().type in {"IDENTIFIER", "THIS"} and not (''','''            if token.value == "readonly" and accepts_lookahead(parser, "MAPPED_READONLY"):''','''                if token.lexpos in self.decisions["asserts"]:
                    token.type = "ASSERTS"
                    return
''')
f.cut('''                following = peek()
                name_follows = following and (following.type in {"IDENTIFIER", "LET"} or
                                              following.value in STRICT_IDENTIFIERS or following.value == "await")
                if candidate in''','''        if token.value in {"await", "yield"} and token.type in {"IDENTIFIER", "RESERVED"}:
            operator''','''                if self.is_modifier(token) if candidate == "DECLARE" else self.is_declaration(token):
                    token.type = candidate
                    return
''')
r('''    def is_modifier(self, token):
''','''    def is_declaration(self, token):
        return token.lexpos in self.decisions["declaration"]

    def is_modifier(self, token):
''')
r('''        if token.lexpos not in self.decisions["name"] or hasattr(token, "missing_identifier"):
            self.classify_token(parser, token, previous, peek, upcoming)
            return
''','''        if token.lexpos not in self.decisions["name"] or hasattr(token, "missing_identifier"):
            self.classify_token(parser, token, previous, peek, upcoming)
            if token.type in {"IDENTIFIER", "RESERVED"} and token.value in {"await", "yield"} and not hasattr(token, "missing_identifier"):
                # It is an operator, although the names of a declaration file or of a script can be spelled like this.
                following = peek()
                kind = token.value.upper() if token.value == "await" or following and following.lineno == token.lineno else "BARE_YIELD"
                if accepts_lookahead(parser, kind):
                    token.type = kind
            return
''')
f.w()
f=F("javascript/pipeline.py")
