from lib import F
f=F("typescript/pipeline.py"); r=f.r
r('''    widen_left = frozenset({"CLASS_MODIFIER", "CLASS_STATIC", ''','''    widen_left = frozenset({"CLASS_MODIFIER", "CLASS_STATIC", "ASYNC_METHOD", "async_class_prefix", ''')
r('''            elif accepts_lookahead(parser, "DECL_AT"):
                token.type = "DECL_AT"
            elif not accepts_lookahead(parser, "AT")''','''            elif accepts_lookahead(parser, "DECL_AT"):
                token.type = "DECL_AT"
            elif not (previous and previous.type == "RETURN_STMT" and not same_line) and not accepts_lookahead(parser, "AT")''')
f.w()
f=F("typescript/estree.py"); r=f.r
r('''    node["source"] = node.pop("argument")
    if node["source"].get("type") != "Literal":
        del node["source"]            # import(T): the reference keeps no source
''','''    argument = node.pop("argument")
    if argument["type"] == "TSTemplateLiteralType" and not argument["types"]:
        argument = template_literal_type(self, argument)
    if argument["type"] == "TSLiteralType":
        argument = argument["literal"]
    if argument["type"].startswith("TS"):
        note_dropped(self, [argument])       # import(T): the reference keeps no source
    else:
        node["source"] = argument
''')
f.cut('''    for item in items:
        span = item.get("range")''','''        if item["type"] == "TSTypeReference":
            item["type"] = kind''','''    for item in items:
''')
r('''    if kind == "RestElement":
        argument = node.get("argument")
''','''    if kind == "RestElement":
        argument = node.get("argument")
        initialized = node.pop("$initialized", None)
        if initialized is not None:
            node["value"] = {"type": "AssignmentPattern", "left": dict(argument["left"]), "right": argument["right"], "range": list(argument["range"])}
''')
r('''    if node.get("shorthand"):
        node["value"] = as_pattern(node.get("value"))      # `{ a = 1 }` outside a pattern (a recovered error)
''','''    if node.get("shorthand"):
        node["value"] = as_pattern(node.get("value"))      # `{ a = 1 }` outside a pattern (a recovered error)
        if node["value"]["type"] == "AssignmentPattern" and "range" in node:
            node["value"]["range"] = list(node["range"])   # with its modifiers
''')
r('''@handler("StaticBlock"''','',0)
r('''@handler("TSExportAssignment", "StaticBlock")
def modifier_start(self, node):
    widen_over_modifiers(self, node)
''','''@handler("TSExportAssignment", "StaticBlock")
def modifier_start(self, node):
    widen_over_modifiers(self, node)
    if node["type"] == "StaticBlock":
        self.directives(node["body"])
''')
f.w()
f=F("typescript/estree_table.py"); r=f.r
r("'TSMethodSignature': frozenset(('computed',","'TSMethodSignature': frozenset(('accessibility', 'computed',")
r("'RestElement': frozenset(('argument', 'decorators', 'optional', 'typeAnnotation')),","'RestElement': frozenset(('argument', 'decorators', 'optional', 'typeAnnotation', 'value')),")
f.w()
f=F("typescript/types.py"); r=f.r
r('''            info["accessibility"] = modifier
''','''            info.setdefault("accessibility", modifier)
''')
f.w()
f=F("typescript/declarations.py"); r=f.r
r('''        p[0] = {"type": "RestElement", "argument": prop["value"]}
        if not prop["shorthand"]:
            p[0].update(propertyName=prop["key"], computed=prop["computed"])
''','''        p[0] = {"type": "RestElement", "argument": prop["value"]}
        if not prop["shorthand"]:
            p[0].update(propertyName=prop["key"], computed=prop["computed"])
        elif self.track_spans and prop["value"]["type"] == "AssignmentPattern":
            p[0]["$initialized"] = True
''')
r('''            raise self.error(self.private_offsets[id(leading)], "private identifier at start of heritage clause")
        p[0] = expr, arguments

    def heritage_reference(self, expr, arguments):
''','''            raise self.error(self.private_offsets[id(leading)], "private identifier at start of heritage clause")
        p[0] = expr, arguments, self.span_of(p, 1, len(p) - 1) if self.track_spans else None

    def heritage_reference(self, expr, arguments, span):
''')
r('''        if self.track_spans and "range" in expr and "range" in (arguments or expr):
            node["range"] = [expr["range"][0], (arguments or expr)["range"][1]]
''','''        if span is not None:
            node["range"] = span
''')
r('''[self.heritage_reference(expr, args) for expr, args in clause.elements]''','''[self.heritage_reference(*element) for element in clause.elements]''',2)
r('''fields["superClass"], fields["superTypeArguments"] = clause.elements[0]
''','''fields["superClass"], fields["superTypeArguments"], _ = clause.elements[0]
''')
f.w()
