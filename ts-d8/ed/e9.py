from lib import F
f=F("typescript/reader.py"); r=f.r
r('''            node, reported, state, found, nested = known
            if nested:
                self.nested = True
            for error in reported:
                self.report(*error)
''','''            node, reported, state, found, nested, apart = known
            if nested:
                self.nested = True
            if apart:
                self.report(*reported[0])
                self.errors.extend(reported[1:])
                self.reported.extend(reported[1:])
            else:
                for error in reported:
                    self.report(*error)
''')
r('''        found = [record[length:] for record, length in zip(self.records, lengths)]
        self.known[place''','''        found = [record[length:] for record, length in zip(self.records, lengths)]
        reported = found[1]
        apart = bool(reported) and all(one[1] != other[1] for one, other in zip(reported, reported[1:]))    # no two at one place
        self.known[place''')
r('''            node, found[1], (self.tok, self.full, self.start, self.end, self.value, self.bits), found[2:],
            self.nested and not nested)''','''            node, reported, (self.tok, self.full, self.start, self.end, self.value, self.bits), found[2:],
            self.nested and not nested, apart)''')
f.w()
