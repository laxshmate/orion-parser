from lib import F
f=F("typescript/estree.py"); r=f.r
r('''                self.identifier_starts[span[0]] = kind
''','''                self.identifier_starts[node.get("$start", span[0])] = kind
''')
f.w()
