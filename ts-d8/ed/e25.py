from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
f.cut('''    def heritage_clause(self):''','''    def field(self, pos, modifiers, name, question):''','''    def heritage_clause(self):
        """The reference keeps the first base of a class, the first list of interfaces, and the bases of an interface."""
        self.heritage_word, pos, bases = self.tok, self.full, self.bases
        result = super().heritage_clause()
        if bases is None:
            dropped = self.text.startswith("implements", self.after_trivia(pos))
        else:
            dropped = self.text.startswith("implements", self.after_trivia(pos)) and "implements" in bases
            bases.add("implements" if self.text.startswith("implements", self.after_trivia(pos)) else None)
        if dropped:
            self.finish("Dropped", pos)
        return result

    def heritage_type(self):
        clause, bases, pos = self.heritage_word, self.bases, self.full
        result = super().heritage_type()
        self.heritage_word, self.bases = clause, bases
        if clause == "extends" and bases is not None:
            if "extends" in bases:
                self.finish("Dropped", pos)
            bases.add("extends")
        return result

''')
r("kept, self.bases = self.bases, []","kept, self.bases = self.bases, set()")
s=f.s
s=s.replace('''        if bases is None:
            dropped = self.text.startswith("implements", self.after_trivia(pos))
        else:
            dropped = self.text.startswith("implements", self.after_trivia(pos)) and "implements" in bases
            bases.add("implements" if self.text.startswith("implements", self.after_trivia(pos)) else None)
        if dropped:
            self.finish("Dropped", pos)
''','''        if self.text.startswith("implements", self.after_trivia(pos)):
            if bases is None or "implements" in bases:
                self.finish("Dropped", pos)
            else:
                bases.add("implements")
''')
f.s=s; f.w()
