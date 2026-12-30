from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''        self.heritage_word = self.tok
        return super().heritage_clause()
''','''        self.heritage_word, pos, bases = self.tok, self.full, self.bases
        if bases is None:
            return super().heritage_clause()
        repeated = self.tok in bases
        result = super().heritage_clause()
        if repeated and (self.text[self.after_trivia(pos)] == "i" or any(kind == "extends" for kind in bases[:-1])):
            self.finish("Dropped", pos)
        bases.append(self.heritage_word)
        return result
''')
r('''item["range"][0] != item["range"][1]:''','''item["name"] != "constructor" and item["range"][0] < item["range"][1]:''')
f.w()
