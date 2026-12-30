from lib import F
f=F("javascript/pipeline.py")
f.r('''    await_context_boundaries = getattr(grammar, "await_context_boundaries", None)
''','')
f.cut('''        if (await_context_boundaries and previous and''','''        if needs_scope:
            token.enclosing_scope''','')
f.w()
