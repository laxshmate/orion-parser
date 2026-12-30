from lib import F
f=F("typescript/reader.py"); r=f.r
r('''        self.known = {}              # see once
''','''        self.known = {}              # see once
        self.far = 0                 # how far a reading that was taken back has come: before that something can be known
''')
f.cut('''    def once(self, read):''','''    def within(self, added''','''    def once(self, read, argument=None):
        """What ``read`` gives here, which the attempts around it ask for again and again when they are nested.

        It depends on the place, on the context, and after an error on the lists around it.
        """
        place = read.__name__, self.full, self.start, self.context, self.nested, argument
        known = self.known.get(place)
        if known is None:
            known = self.known.get((*place, self.lists))
            if known is not None:
                self.recoveries += 1    # what is read around it depends on the lists as well
        if known is not None:
            node, reported, state, found, nested = known
            if nested:
                self.nested = True
            for error in reported:
                self.report(*error)
            self.tok, self.full, self.start, self.end, self.value, self.bits = state
            for record, added in zip(self.records[2:], found):
                record.extend(added)
            return node
        recoveries, lengths, nested = self.recoveries, [len(record) for record in self.records], self.nested
        self.fresh = True
        node = read() if argument is None else read(argument)
        self.fresh = False
        found = [record[length:] for record, length in zip(self.records, lengths)]
        self.known[place if self.recoveries == recoveries else (*place, self.lists)] = (
            node, found[1], (self.tok, self.full, self.start, self.end, self.value, self.bits), found[2:],
            self.nested and not nested)
        return node

''')
r('''        return self.once(self.whole_type) if self.attempts and not self.stars else self.whole_type()
''','''        return self.once(self.whole_type) if (self.attempts or self.start < self.far) and not self.stars else self.whole_type()
''')
r('''        return (tok == "<" or tok == "new" or tok == "(" and self.ahead(self.certainly_function_type)
''','''        return (tok == "<" or tok == "new" or tok == "(" and self.starts_parameters_of_type()
''')
r('''    def certainly_function_type(self):
''','''    def starts_parameters_of_type(self):
        """The answer of certainly_function_type, for which a pattern with expressions in it can have to be read."""
        if self.stars:
            return self.ahead(self.certainly_function_type)
        errors = self.errors
        place = "(", self.start, self.context, self.lists, bool(errors) and errors[-1][1] >= self.start and errors[-1][1]
        known = self.known.get(place)
        if known is None:
            nested = self.nested
            self.attempts += 1
            answer = self.ahead(self.certainly_function_type)
            self.attempts -= 1
            known = self.known[place] = answer, self.nested and not nested
        elif known[1]:
            self.nested = True
        return known[0]

    def certainly_function_type(self):
''')
r('''        if self.is_name() or self.tok == "this":
            self.next()
            return True
        if self.tok in {"[", "{"}:
            errors = len(self.errors)
            self.pattern()
            return''','''        if self.is_name() or self.tok == "this":
            self.next()
            return True
        if self.tok in {"[", "{"}:
            errors = len(self.errors)
            self.pattern()
            self.far = max(self.far, self.start)
            return''')
r('''        if tok in {"(", "<", "async", "=>"}:
            arrow = self.arrow_function(typed_arrows)
            if arrow is not None:
                return arrow
''','''        if tok in {"(", "<", "async", "=>"}:
            if tok in {"<", "async"} and (self.attempts or self.start < self.far) and not self.stars:
                return self.once(self.assignment_with_arrow, typed_arrows)
            arrow = self.arrow_function(typed_arrows)
            if arrow is not None:
                return arrow
        return self.assignment_without_arrow(typed_arrows)

    def assignment_with_arrow(self, typed_arrows):
        arrow = self.arrow_function(typed_arrows)
        return arrow if arrow is not None else self.assignment_without_arrow(typed_arrows)

    def assignment_without_arrow(self, typed_arrows):
''')
r('''        if arrow is None:
            self.no_arrows[at] = None
''','''        if arrow is None:
            self.far = max(self.far, self.start)
            self.no_arrows[at] = None
''')
r('''        if last in {"=>", "{"}:
            self.arrow_body(is_async, typed_arrows)
''','''        if last in {"=>", "{"}:
            # What follows the body can show that this is no arrow function.  Then the body is read again.
            self.arrow_body(is_async, typed_arrows, not certain and not typed_arrows and colon)
''')
r('''    def arrow_body(self, is_async, typed_arrows):
''','''    def arrow_body(self, is_async, typed_arrows, uncertain=False):
        uncertain = (uncertain or self.start < self.far) and not self.stars
''')
r('''            self.within_with(AWAIT if is_async else 0, YIELD if is_async else YIELD | AWAIT, self.assignment, typed_arrows)
            self.nested = nested
''','''            kept = self.context
            self.context = kept & ~(YIELD | AWAIT) | (AWAIT if is_async else 0)
            self.once(self.assignment, typed_arrows) if uncertain else self.assignment(typed_arrows)
            self.context = kept
            self.nested = nested
''')
r('''        if tok == "{":
            self.function_block(function)
''','''        if tok == "{":
            self.function_block(function, uncertain=uncertain)
''')
r('''    def function_block(self, function, code=1005):
''','''    def function_block(self, function, code=1005, uncertain=False):
''')
r('''        self.block(bool(function & NO_BRACE), code)
        self.nested = nested
''','''        self.once(self.block, False) if uncertain else self.block(bool(function & NO_BRACE), code)
        self.nested = nested
''')
r('''    def block_statement(self):
        return self.block(False)
''','''    def block_statement(self):
        return self.once(self.block, False) if self.start < self.far and self.nested and not self.stars else self.block(False)
''')
f.w()
