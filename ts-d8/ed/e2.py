from lib import F
f=F("typescript/decorators.py")
f.r('''        p[0] = p[2]
        p[1]["modifierIndex"] = 0
        p[0].setdefault("decorators", []).insert(0, p[1])

    def p_decorated_expression''','''        p[0] = p[2]
        p[1]["modifierIndex"] = 0
        if p.slice[0].type == "ts_parameter":
            self.keep_parameter_start(p[2])
        p[0].setdefault("decorators", []).insert(0, p[1])

    def p_decorated_expression''')
f.w()
f=F("typescript/declarations.py")
f.r('''    def apply_parameter_modifier(self, parameter, modifier):
''','''    @staticmethod
    def keep_parameter_start(parameter):
        """The range grows over modifiers and decorators, but the parameter inside of a parameter property starts behind them."""
        if "range" in parameter:
            parameter.setdefault("$start", parameter["range"][0])

    def apply_parameter_modifier(self, parameter, modifier):
        self.keep_parameter_start(parameter)
''')
f.w()
f=F("typescript/estree.py")
f.cut('''    # the parameter itself starts after its decorators and modifiers
    position =''','''    param["range"][0] = position
    return wrapper''','''    # the parameter itself starts after its decorators and modifiers
    position = param.pop("$start")
''')
f.cut('''    """`const`, `in` and `out` are part of the parameter's range."""
''','''@handler("TSTypeAnnotation")''','''    """`const`, `in` and `out` are part of the parameter's range."""
    start = node.pop("$start", None)
    if start is not None:
        node["range"][0] = min(node["range"][0], start)


''')
f.w()
f=F("typescript/types.py")
f.r('''        p[0].setdefault("modifiers", []).insert(0, p[1])
''','''        p[0].setdefault("modifiers", []).insert(0, p[1])
        if self.track_spans:
            p[0]["$start"] = p.lexpos(1)
''')
f.w()
