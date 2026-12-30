from lib import F
f=F("typescript/reader_scanner.py"); r=f.r
r('''        self.reported = []       # the same with those at the place of the one before a remembered reading, see Reader.once
        self.fresh = False       # whether such a reading has just begun
''','')
i=f.s.index("        errors, reported = self.errors, self.reported"); j=f.s.index("    def report_found",i)
f.s=f.s[:i]+'''        """The compiler keeps only one diagnostic at a place.  That makes no difference for the first one."""
        self.errors.append((code, start, length, argument))

'''+f.s[j:]
f.w()
f=F("typescript/reader.py"); r=f.r
r("self.records = self.errors, self.reported, self.absent, self.ignored, self.imports_meta,","self.records = self.errors, self.absent, self.imports_meta,")
r('''        self.ignored = []            # the tokens that a list has skipped: (start, end)
''','')
r('''        self.ignored.append((self.start, self.end))
''','')
r('''            node, reported, state, found, nested, apart = known
''','''            node, state, found, nested = known
''')
f.cut('''            if apart:
''','''            self.tok, self.full, self.start, self.end, self.value, self.bits = state
            for record, added in zip(self.records[2:]''','')
r('''            for record, added in zip(self.records[2:], found):''','''            for record, added in zip(self.records, found):''')
r('''        self.fresh = True
        node = read() if''','''        node = read() if''')
r('''        self.fresh = False
''','')
f.cut('''        reported = found[1]
        apart''','''        self.known[place''','')
r('''            node, reported, (self.tok, self.full, self.start, self.end, self.value, self.bits), found[2:],
            self.nested and not nested, apart)''','''            node, (self.tok, self.full, self.start, self.end, self.value, self.bits), found, self.nested and not nested)''')
r("pos, reported, at_signs = self.full, len(self.reported), len(self.at_signs)","pos, errors, at_signs = self.full, len(self.errors), len(self.at_signs)")
r("initializer is None and len(self.reported) == reported)","initializer is None and len(self.errors) == errors)")
r('''            errors = len(self.errors)
            self.pattern()
            self.far = max(self.far, self.start)
            return errors == len(self.errors)
''','''            errors = self.errors
            known, place = len(errors), errors[-1][1] if errors else -1
            self.pattern()
            self.far = max(self.far, self.start)
            return all(error[1] == place for error in errors[known:])    # the compiler does not see a second one at a place
''')
r('''                absent, ignored = len(reader.absent), len(reader.ignored)
''','''                absent = len(reader.absent)
''')
r('''                if absent < len(reader.absent) or ignored < len(reader.ignored):
                    self.gaps[len(self.rows)] = reader.absent[absent:], reader.ignored[ignored:]
''','''                if absent < len(reader.absent):
                    self.gaps[len(self.rows)] = reader.absent[absent:]
''')
r('''what is missing in it, and the tokens that its lists have skipped
''','''what is missing in it
''')
f.w()
f=F("typescript/missing_parts.py"); r=f.r
r('''    ignored = ()     # (start, end)
''','')
r('''        """The raw tokens with those that are missing, and without those that were skipped."""
        waiting, ignored = list(self.absent), {start for start, _ in self.ignored}
''','''        """The raw tokens with those that are missing."""
        waiting = list(self.absent)
''')
r('''            if token.lexpos not in ignored:
                yield token
''','''            yield token
''')
r('''is missing and where, and which tokens a list has skipped.  This makes the same statement complete for the grammar.
''','''is missing and where.  This makes the same statement complete for the grammar.
''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
r("absent=None, ignored=(), decisions","absent=None, decisions")
r("        grammar.absent, grammar.ignored = absent, ignored\n","        grammar.absent = absent\n")
f.cut('''            if gaps.get("ignored"):''','''            segments.append(''','')
r('''        def add(goal, start, end, again=False, **gaps):''','''        def add(goal, start, end, again=False, absent=None):''')
r('''                                          decisions=decisions[again], **gaps)''','''                                          decisions=decisions[again], absent=absent)''')
r('''                    absent, ignored = readings.gaps.get(index, ((), ()))
''','''                    absent = readings.gaps.get(index, ())
''')
r("rows[index].end, absent=absent, ignored=ignored)","rows[index].end, absent=absent)",2)
f.w()
