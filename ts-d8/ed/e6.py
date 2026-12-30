import re
from lib import F
f=F("typescript/reader.py"); r=f.r
r('''    def within(self, added, removed, read, *arguments):
        """Read with some contexts added and others removed."""
        kept = self.context
        self.context = kept & ~removed | added
        result = read(*arguments)
        self.context = kept
        return result
''','''    def within(self, added, removed, read):
        """Read with some contexts added and others removed."""
        kept = self.context
        self.context = kept & ~removed | added
        result = read()
        self.context = kept
        return result

    def within_with(self, added, removed, read, argument):
        """The same with an argument.  ``read(*arguments)`` would take space on the stack of C, see deep_calls."""
        kept = self.context
        self.context = kept & ~removed | added
        result = read(argument)
        self.context = kept
        return result

    def list_within(self, added, removed, kind, element):
        """separated_items with some contexts added and others removed."""
        kept = self.context
        self.context = kept & ~removed | added
        result = self.separated_items(kind, element)
        self.context = kept
        return result
''')
s=f.s
s=re.sub(r'self\.within\((.*), self\.separated_items, ',r'self.list_within(\1, ',s)
s=re.sub(r'self\.within\((.*), (self\.\w+), (\w+)\)',r'self.within_with(\1, \2, \3)',s)
f.s=s
r('''        flags = self.separated_items(*((NOTATION_PARAMETERS, self.notation_parameter) if notation else (PARAMETERS, lambda: self.parameter(outer, certain, function & ASYNC))))
''','''        if notation:
            flags = self.separated_items(NOTATION_PARAMETERS, self.notation_parameter)
        else:
            flags = self.separated_items(PARAMETERS, lambda: self.parameter(outer, certain, function & ASYNC))
''')
f.w()
