from lib import F
f=F("typescript/reader.py"); r=f.r
r('''"index", "modifier", "bound",''','''"index", "map", "modifier", "name", "bound",''')
r('''``modifier``: a word that is one;
''','''``map``: those
        of a mapped type; ``modifier``: a word that is one; ``name``: a word with a meaning in some places that is only a name here;
''')
r('''    def identifier(self, possible, code=None, private_code=18016):
        if possible:
            pos = self.start if self.bits & STAR else self.full
            value = self.value if self.tok in _WORDS else ""
''','''    def identifier(self, possible, code=None, private_code=18016):
        if possible:
            pos = self.start if self.bits & STAR else self.full
            value = self.value if self.tok in _WORDS else ""
            if self.tok in _CONTEXTUAL:
                self.decisions.append(("name", self.start))
''')
r('''_NOT_RESERVED = frozenset(CONTEXTUAL) | {NAME}
''','''_CONTEXTUAL = frozenset(CONTEXTUAL)
_NOT_RESERVED = _CONTEXTUAL | {NAME}
''')
r('''    def unescaped_word(self):''','''    def keyword(self):
        """A word that can be read as a name, but is not one."""
        known = len(self.decisions)
        word = self.word()
        del self.decisions[known:]
        return word

    def unescaped_word(self):''')
# mapped type
r('''                self.expect("readonly")
        self.expect("[")
        self.word()
''','''                self.expect("readonly")
        self.decisions.append(("map", self.start))
        self.expect("[")
        self.word()
''')
# tuple label
r('''            self.optional("...")
            self.word()
            self.optional("?")
            self.expect(":")''','''            self.optional("...")
            self.keyword()    # the grammar knows it as a label
            self.optional("?")
            self.expect(":")''')
# accessor
r('''        return self.tok == word and self.attempt(self.can_follow_modifier)
''','''        start = self.start
        if self.tok == word and self.attempt(self.can_follow_modifier):
            self.decisions.append(("modifier", start))
            return True
        return False
''')
r('''            self.next()
            self.next()
            name = self.word()
            result = self.finish("MetaProperty", pos, name.flags)''','''            self.next()
            self.next()
            name = self.keyword()
            result = self.finish("MetaProperty", pos, name.flags)''')
r('''return self.finish("MetaProperty", pos, self.word().flags)''','''return self.finish("MetaProperty", pos, self.keyword().flags)''')
# import phases
r('''        self.next()
        name = self.name() if self.is_name() else None
        phase = None
''','''        self.next()
        start, known = self.start, len(self.decisions)
        name = self.name() if self.is_name() else None
        phase = None
''')
r('''            phase = "type"
            name =''','''            phase = "type"
            del self.decisions[known:]
            self.decisions.append(("modifier", start))
            name =''')
r('''            phase = "defer"
            name =''','''            phase = "defer"
            del self.decisions[known:]
            self.decisions.append(("modifier", start))
            name =''')
# specifier
r('''        pos = self.full
        can_export = _WORDS | {STRING}
        name, keyword = self.export_name()
        renamed = False
''','''        pos, start, known = self.full, self.start, len(self.decisions)
        can_export = _WORDS | {STRING}
        name, keyword = self.export_name()
        renamed = type_only = False
''')
r('''                first = self.word()
                if self.tok == "as":
                    second = self.word()
                    renamed = True
                    if self.tok in can_export:
                        name, keyword = self.export_name()
                    else:
                        name = second
                elif self.tok in can_export:
                    renamed = True
                    name, keyword = self.export_name()
                else:
                    name = first
            elif self.tok in can_export:
                name, keyword = self.export_name()
''','''                at = self.start
                first = self.keyword()
                if self.tok == "as":
                    second_at = self.start
                    second = self.keyword()
                    renamed = True
                    if self.tok in can_export:
                        type_only = True
                        self.decisions.append(("name", at))
                        name, keyword = self.export_name()
                    else:
                        self.decisions.append(("name", second_at))
                        name = second
                elif self.tok in can_export:
                    renamed = True
                    name, keyword = self.export_name()
                else:
                    type_only = True
                    self.decisions.append(("name", at))
                    name = first
            elif self.tok in can_export:
                type_only = True
                name, keyword = self.export_name()
            if type_only:
                del self.decisions[known]
                self.decisions.append(("modifier", start))
''')
f.w()


f=F("typescript/pipeline.py"); r=f.r
f.cut('''        following = peek()
        if following is None:
            return False
        if word == "const" and not class_member:''','''    def can_follow_declaration_of''','''        return token.lexpos in self.decisions["modifier"]

''')
r('''    def member_modifier_follows(self, word, token, peek, *, class_member=False):
''','''    def is_modifier(self, token):
''')
f.cut('''    @staticmethod
    def default_modifier_follows(''','''    def is_modifier(''','')
r('''self.member_modifier_follows(word, token, peek)''','''self.is_modifier(token)''')
r('''self.member_modifier_follows("async", token, peek)''','''self.is_modifier(token)''')
r('''self.member_modifier_follows(token.value, token, peek)''','''self.is_modifier(token)''',2)
r('''self.member_modifier_follows(token.value, token, peek, class_member=True)''','''self.is_modifier(token)''',3)
r('''                if token.lexpos in self.decisions["modifier"]:''','''                if self.is_modifier(token):''')
r('''        elif (token.type == "LBRACKET" and accepts_lookahead(parser, "MAP_OPEN") and peek()
              and peek().type in {"IDENTIFIER", "LET"} and peek(2) and peek(2).type == "IN"):
''','''        elif token.type == "LBRACKET" and token.lexpos in self.decisions["map"] and accepts_lookahead(parser, "MAP_OPEN"):
''')
r('''                if peek() and peek().type == "LBRACKET" and peek(2) and peek(2).type in {"IDENTIFIER", "LET"} and peek(3) and peek(3).type == "IN":
''','''                if peek() and peek().type == "LBRACKET" and peek().lexpos in self.decisions["map"]:
''')
r('''        if word == "readonly" and following.type == "LBRACKET" and peek(3) and peek(3).type == "IN":
            if accepts_lookahead(parser, "MAPPED_READONLY"):
                return False
''','')
f.cut('''                following = peek()
                if following and following.type not in {"COMMA", "RBRACE"}:
                    if following.value != "as" or''','''            if token.value == "type" and accepts_lookahead(parser, "TYPE_IMPORT"):''','''                if self.is_modifier(token):
                    token.type = "SPEC_TYPE"
                    return
''')
f.cut('''                following = peek()
                if following and (following.type in {"MULTIPLY", "LBRACE"} or
                                  (''','''        if token.type in {"FUNCTION", "RESERVED"} and token.value == "function" and accepts_lookahead(parser, "DOC_FUNCTION_NAME"):''','''                if self.is_modifier(token):
                    token.type = "TYPE_IMPORT"
                    return
''')
r('''                if (accepts_lookahead(parser, "DEFER_IMPORT") and following and
                        following.type not in {"COMMA", "ASSIGN"} and
                        not (following.value == "from" and peek(2) and peek(2).type == "STRING")):
''','''                if accepts_lookahead(parser, "DEFER_IMPORT") and following and self.is_modifier(token):
''')
r('''    def dialect_token(self, parser, token, previous, peek, upcoming):
        self.source_lookahead = token
''','''    def dialect_token(self, parser, token, previous, peek, upcoming):
        if token.lexpos not in self.decisions["name"] or hasattr(token, "missing_identifier"):
            self.classify_token(parser, token, previous, peek, upcoming)
            return
        # The reader has taken the word for a name, whatever else it can mean here and however it is spelled.
        token.is_name = True
        try:
            self.classify_token(parser, token, previous, peek, upcoming)
        except SourceSyntaxError:
            if not accepts_lookahead(parser, "IDENTIFIER"):
                raise
            token.type = "IDENTIFIER"
        if token.type not in _NAME_KINDS and accepts_lookahead(parser, "IDENTIFIER"):
            token.type = "IDENTIFIER"

    def classify_token(self, parser, token, previous, peek, upcoming):
        self.source_lookahead = token
''')
r('''_IDENTIFIER_EXCLUDED_SCOPES = {''','''# What a name can be for the grammar.
_NAME_KINDS = frozenset({"IDENTIFIER", "TYPE_NAME", "TUPLE_LABEL", "JSX_NAME"})

_IDENTIFIER_EXCLUDED_SCOPES = {''')
f.w()
f=F("javascript/pipeline.py")
f.r('''        if async_method_candidate and accepts_lookahead(parser, "ASYNC_METHOD"):''','''        if async_method_candidate and not hasattr(token, "is_name") and accepts_lookahead(parser, "ASYNC_METHOD"):''')
f.w()
