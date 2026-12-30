from lib import F
f=F("typescript/pipeline.py")
f.cut('''    def await_context_boundaries(self, parser, token, previous, scope):''','''    def declaration_decorator_scope(self,''','')
f.w()
