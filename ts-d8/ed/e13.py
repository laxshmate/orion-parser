from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''"MemberExpression MetaProperty",''','''"MemberExpression MetaProperty JSXMemberExpression",''')
r('''    "Predicate": "TSTypePredicate",''','''    "ThisType": "TSTypePredicate TSThisType", "Predicate": "TSTypePredicate",''')
r('''UNCHECKED = frozenset("''','''UNCHECKED = frozenset("JSXMemberExpression TSThisType ''')
r('''    def decorator(self, modifiers):''','''    def heritage_type(self):
        """The reference keeps only the first base of a class."""
        pos, before = self.full, self.previous_kind()
        result = super().heritage_type()
        if self.bases and before == ",":
            self.finish("Dropped", pos)
        return result

    def heritage_clause(self):
        self.bases, kept = self.tok == "extends" and self.in_class, self.bases
        result = super().heritage_clause()
        self.bases = kept
        return result
''' if 0 else '''    def class_like(self, pos, modifiers, kind):
        kept, self.bases = self.bases, []
        result = super().class_like(pos, modifiers, kind)
        self.bases = kept
        return result

    def interface(self, pos):
        kept, self.bases = self.bases, None
        result = super().interface(pos)
        self.bases = kept
        return result

    def heritage_clause(self):
        self.clause = self.tok
        return super().heritage_clause()

    def heritage_type(self):
        """The reference keeps the first base of a class, the first list of interfaces, and the bases of an interface."""
        clause, bases, pos = self.clause, self.bases, self.full
        result = super().heritage_type()
        self.clause, self.bases = clause, bases
        if clause == "implements" and bases is None or clause == "extends" and bases:
            self.finish("Dropped", pos)
        if clause == "extends" and bases is not None:
            bases.append(pos)
        return result

    def decorator(self, modifiers):''')
r('''        self.nodes = []
''','''        self.nodes, self.bases, self.clause = [], None, None
''')
r('''    nodes, types, decorators, shown = set(), collections.defaultdict(set), set(), set()
''','''    nodes, types, decorators, shown, dropped = set(), collections.defaultdict(set), set(), set(), set()
''')
r('''                decorators.add((start, node.end))
''','''                decorators.add((start, node.end))
            elif node.kind == "Dropped":
                dropped.add((start, node.end))
''')
r('''            pending.extend(value for key, value in item.items() if key not in {"range", "loc"})
''','''            pending.extend(value for key, value in item.items() if key not in {"range", "loc"} and (key != "options" or item["type"] != "TSImportType"))
''')
r('''    dropped = decorators - shown    # the reference has no place for them in its tree
''','''    dropped |= decorators - shown    # the reference has no place for them in its tree
''')
r('''(kind != "Declarator" or source[:start].rstrip()[-1:] != "(")''','''kind != "Declarator"''')
f.w()
