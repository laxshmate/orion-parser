"""updates of the mutations whose text is gone (name -> (module, old, new)) and new ones"""
B,T,N,U,K="java_builder","java_types","java_typenames","java_untyped","java_constant"
UPD={
"a constant from elsewhere is none for an annotation":(B,'        if not var.untyped and self.constant(var) is None:\n            return False\n','        if not var.untyped and self.constant(var) in (None, K.UNKNOWN):\n            return False\n'),
"every variable can be captured by an annotation":(B,'        if not var.untyped and self.constant(var) is None:\n            return False\n','        return True\n'),
"the captured variable's value is not looked at":(B,'            known = self.standing[key] = self.all_suit(self.annotation_values(place.annotation, place.scope), mean)\n','            known = self.standing[key] = True\n'),
"a name beside a variable without a type is captured only when it fits":(B,'                return _PERHAPS if self.untyped_name(node, scope) else K.UNKNOWN\n','                return K.UNKNOWN\n'),
"a variable without a type is the constant of an enum from elsewhere":("java_builder","",""),
"everything with an unknown parent around is open":(B,'''                if opened and blocked is None and name != self.sure:
                    blocked = opened
            scope = scope.parent
        return (_NOWHERE, None, ()) if blocked''','''                if blocked is None and name != self.sure:
                    blocked = opened or ((cls,) if cls.nesting == J.N_LOCAL else None)
            scope = scope.parent
        return (_NOWHERE, None, ()) if blocked'''),
"a written type argument does not decide where the class is looked at":(B,'argument=None if written else (item, ctx, node)','argument=(item, ctx, node)'),
"an argument never waits for its method":(B,'argument=None if written else (item, ctx, node))','argument=None)'),
"the constructor of new C<>() is a choice":(B,'generic = True if ctx.argument[2].get("diamond") else self.choice(*ctx.argument)','generic = self.choice(*ctx.argument)'),
"every constructor infers type arguments":(B,'generic = True if ctx.argument[2].get("diamond") else','generic = True if ctx.argument[2]["type"] == "NewClass" else'),
"a method in a diamond infers type arguments":(B,'generic = True if ctx.argument[2].get("diamond") else','generic = True if ctx.argument[2].get("diamond") or ctx.argument[1].argument and ctx.argument[1].argument[2].get("diamond") else'),
"a value of every type is allowed":(B,'item in K.PRIMITIVE and K.assignable(constant, item, not sampled)','True'),
"a value from elsewhere is not looked at":(B,'''                    loose.used = True
                    return sample
            return constant
''','''                    unknown[id(node)] = None
            return constant
'''),
"a value from elsewhere is the sample":(B,'K.assignable(constant, item, not sampled)','K.assignable(constant, item)'),
"a division by a value from elsewhere is one by the sample":(B,'if constant is None and loose.used and K.run(','if False and K.run('),
"what is no constant is allowed":(B,'if constant is None and loose.used and K.run(K.evaluate(value, named, zero)) is not None:','if constant is None:'),
"only the first value of an array is looked at":(B,'''(value["values"] if value["type"] == "ElementValueArrayInitializer"
                                                          else [value])]''','''(value["values"][:1] if value["type"] == "ElementValueArrayInitializer"
                                                          else [value])]'''),
"an annotation is no value of an element":(B,'return not kind or not kind.isdisjoint(types)','return False'),
"a class literal is no value of an element":(B,'        if kind is CLASS or kind.__class__ is _Type:\n            return kind in types\n','        if kind is CLASS:\n            return False\n        if kind.__class__ is _Type:\n            return kind in types\n'),
"the constant of an enum is a value of every element":(B,'            return kind in types\n','            return kind is not CLASS or kind in types\n'),
"the constant of an enum is a value of every enum":(B,'            return kind in types\n','            return kind in types or kind is not CLASS and any(item.__class__ is _Type for item in types)\n'),
"the constant of an enum is no value":(B,'            return kind in types\n','            return kind is CLASS and kind in types\n'),
"a variable without a type is the constant of an enum":(B,'return any(item in K.PRIMITIVE or item in (STRING, CLASS) for item in types)','return True'),
"the dimensions of an element's type are not looked at":(B,'self.names.of(name, cls.scope), dims > 0','self.names.of(name, cls.scope), False'),
"String is a type from elsewhere":(N,'            out.add(jdk(name))\n','            if name != "String":\n                out.add(jdk(name))\n'),
"java.lang.String is a type from elsewhere":(N,'            return jdk(name),\n','            return ("elsewhere", name),\n'),
"the type of an element is looked up around the annotation interface":(B,'self.names.of(name, cls.scope), dims','self.names.of(name, cls.scope.parent), dims'),
"an annotation from elsewhere takes values of all types":(B,'                if len(families) > 1:','                if False:'),
"the elements of an annotation from elsewhere have one type":(B,'(annotation["name"], name, state is _NOWHERE or scope)','(annotation["name"], state is _NOWHERE or scope)'),
"an own enum does not stand behind an import":(N,'        if name in self.single: ','        if name in self.single and name not in LANG: '),
"an own annotation interface does not stand behind an import":(B,'            return self.names.of(value["name"], scope)\n','            return {("elsewhere", value["name"].rsplit(".", 1)[-1])}\n'),
"only a String can be an own enum":(N,'        if name in self.single: ','        if name in self.single and name != "Class": '),
"every switch with a value without a type has none":(U,'        kinds = []\n        for (value, _), answer','        return True\n        kinds = []\n        for (value, _), answer'),
"the first value of a switch does not count":(U,'self.types.top(kinds, answers.index(True)) is None','self.types.top(kinds, len(kinds)) is None'),
"null is the type of a switch":(T,'            elif above is not NULL and (above == Type(OBJECT) or','            elif (above is NULL or above == Type(OBJECT) or'),
"the types of the values of a switch are one":(U,'self.types.top(kinds, answers.index(True)) is None','False'),
"a switch with two known types has one":(U,'return self.types.top(kinds, answers.index(True)) is None','return None in kinds'),
"a class is no known type of a value":(T,'        if kind == "NewClass":\n            return self.new(node)\n',''),
"a cast to a class is no known type of a value":(T,'            return self.valued(node, found.what) if primitive(found) else found\n        if kind == "NewClass"','            return self.valued(node, found.what) if primitive(found) else None\n        if kind == "NewClass"'),
"a variable is no known type of a value":(T,'self.variable(var) if var else','None if var else'),
"an element of a type from elsewhere takes everything":(B,'        if kind is None or kind is K.UNKNOWN or not types:','        if kind is None or kind is K.UNKNOWN or not types or not types <= K.PRIMITIVE | {STRING, CLASS}:'),
"an own enum does not stand behind the name of its package":(N,'        if where == self.package and name in self.tops:\n            return self.tops[name],\n',''),
"a java.lang.String from elsewhere is not looked at":(B,'var.text = name.rsplit(".", 1)[-1] == "String" and','var.text = name == "String" and'),
"a remainder by a value from elsewhere is one by the sample":(K,'return (kind, 1) if loose is not None and loose.zero else None','return (kind, 1) if loose is not None and loose.zero and operator == "/" else None'),
"java.lang.String is an own enum too":(B,'targets == ["java.lang.annotation.Target"]','False'),
"java.lang.String is never an own enum":(N,'        if name in self.single: ','        if name in self.single and name != "java": '),
}
NEW=[
# what a type as written can be
("every annotation of java.lang.annotation says that java is the package",B,'''                   and item["name"].rsplit(".", 1)[-1] == "Target"]
        if targets == ["java.lang.annotation.Target"]''','''                   and item["name"].startswith("java.lang.annotation.")]
        if targets'''),
("a String that no scope has is always the one of the JDK",N,'        out |= {("elsewhere", name), ("package", name)}\n','        out |= {("package", name)} if name in LANG else {("elsewhere", name), ("package", name)}\n'),
("java is always the package",N,'        out |= {("elsewhere", name), ("package", name)}\n','        out |= {("package", name)} if name == "java" else {("elsewhere", name), ("package", name)}\n'),
("a static import of a type of the file decides nothing",N,'if len(options) == 1 and options <= self.own:','if False:'),
("a static import always brings a type",N,'if len(options) == 1 and options <= self.own:','if options & self.own or True and options:'),
("an import on demand brings no type of the file",N,'            out |= options\n','            pass\n'),
("an import on demand is stronger than java.lang",N,'''            out.add(jdk(name))
            return out
''','''            out.add(jdk(name))
'''),
("a type of an import on demand leaves the package java",N,'                out.discard(("package", name))  # a type is','                pass  # a type is'),
("a member from elsewhere is none of the file",N,'return {("elsewhere", name)} | self.members.get(name, set())','return {("elsewhere", name)}'),
("a type that may be inherited is the one that stands further out",N,'            if state != "nowhere":\n                options = options | self.inherited(names[0])\n',''),
("the type further out is none that is inherited",N,'options = {found} if found is not None else self.outside(names[0])','options = ({found} if found is not None else self.outside(names[0])) if state == "nowhere" else set()'),
("nothing else in the file says what String is",N,'if len(out) > 1 and name in self.facts():','if False:'),
("null says that a type is one of the JDK",N,'                if node["raw"] != "null":\n                    return True\n','                return True\n'),
("the literals in a switch are not looked at",N,'            elif kind == "SwitchExpression":\n                for entry','            elif False:\n                for entry'),
("a method that returns a literal says nothing of its type",N,'                        found.append(node["returnType"])\n','                        pass\n'),
("a variable with a literal says nothing of its type",N,'                            found.append(node["fieldType" if kind == "FieldDeclaration" else "variableType"])\n','                            pass\n'),
("the default of an element says nothing of its type",N,'                    found.append(written)       # (only','                    pass       # (only'),
("type arguments say nothing of the type of an element",N,'''if written.__class__ is dict and any(part["arguments"] for part in written.get("segments", ())) \\
                        or value is not None''','if value is not None'),
("a parent java.lang.Object may have members",B,'or not self.names.is_object(written, cls.header))','or True)'),
("every parent Object is the one of the JDK",N,'return dotted(written).rsplit(".", 1)[-1] == "Object" and self.of(dotted(written), scope) == {OBJECT}','return dotted(written).rsplit(".", 1)[-1] == "Object"'),
("a String of the file makes constants",B,'"String" and STRING in self.names.of(name, var.scope)','"String"'),
# fields that a type from elsewhere may give
("a name that may be inherited is never decided",B,'        if state is not _BLOCKED or found.__class__ is not _Var or self.can_inherit(','        if True or self.can_inherit('),
("a name that may be inherited is always decided",B,'or self.can_inherit(names[0], found, ctx.constant, ctx.scope):','or False:'),
("a constant may stand behind an inherited field",B,'return sample if len(names) == 1 else None','return sample'),
("an inherited field is a number",B,'            for sample in _SAMPLES.values():\n                if self.all_suit','            for sample in (_SAMPLES["int"],):\n                if self.all_suit'),
("an inherited field is no String",B,'            for sample in _SAMPLES.values():\n                if self.all_suit','            for sample in (value for kind, value in _SAMPLES.items() if kind != "String"):\n                if self.all_suit'),
("only one value of the annotation counts for an inherited field",B,'                if self.all_suit(values, mean):\n                    known = True','                if self.all_suit(values[:1], mean):\n                    known = True'),
("the values of the annotations in an annotation are not looked at",B,'''                    if part["type"] in _ANNOTATIONS:
                        pending.append(part)
        return out''','''        return out'''),
("a variable without a type can be behind a cast",B,'alone = _ERRONEOUS if var.untyped else var','alone = _PERHAPS if var.untyped else var'),
("a constant may stand behind a variable that may be inherited",B,'        if first.__class__ is _Var and len(names) > 1:\n            return None','        if False:\n            return None'),
("only one name of an annotation counts for what is captured",B,'                if node["name"].split(".", 1)[0] == name:\n                    return alone','                if node is place.name:\n                    return alone'),
# values that are not decided
("the condition of a value has to be known",K,'        if values[0] is UNKNOWN and loose is not None:','        if False:'),
("a value with a condition from elsewhere is the first one",K,'            loose.used = True\n            values[0] = "boolean", True','            values[0] = "boolean", True'),
("an unknown name has a value of every type",B,'        return self.any_type(value, named, chosen, unknown)\n\n    @staticmethod\n    def any_type','        return K.UNKNOWN\n\n    @staticmethod\n    def any_type'),
("the name of an enum constant from elsewhere is a number or text",B,'            return constant                     # it can be the constant of an enum\n','            return self.any_type(value, named, chosen, unknown)\n'),
("the type of var with a value from elsewhere is not looked at",B,'                    unknown[id(node)] = self.sampled(found)\n','                    unknown[id(node)] = None\n'),
("a name that is a condition can be a number",B,'if name in self.conditions and self.find_field(name, scope)[0] is _NOWHERE \\','if False \\'),
("a condition of the same name is the same variable",B,'if name in self.conditions and self.find_field(name, scope)[0] is _NOWHERE \\','if name in self.conditions \\'),
# other calls
("another call of the same method says nothing",B,'            if same is not None:\n                known','            if False:\n                known'),
("a later call says nothing",B,'                    self.again = True           # an earlier','                    pass           # an earlier'),
("the arguments of another call are not compared",B,'            out.append(frozenset(shapes))\n','            out.append(None)\n'),
("the names of other methods are not compared",B,'        out = [node["type"], head]\n','        out = [node["type"], ("m",)]\n'),
("a call with null for the other value is another call",B,'            if len(shapes) > 1:\n                shapes.discard(None)','            if False:\n                shapes.discard(None)'),
("a method of the class is another one at each call",B,'            head = ctx.cls.ast["range"][0], node["name"]\n','            head = None, node["name"]\n'),
("a type that may be inherited is another one at each call",B,'            return name, ctx.cls.ast["range"][0], found.ast["range"][0] if found is not None else None\n','            return None\n'),
("the same name in another class is the same method",B,'            head = ctx.cls.ast["range"][0], node["name"]\n','            head = 0, node["name"]\n'),
# the types of the values of a switch
("type arguments of other types make no other type",T,'            return not kind.dimensions and not above.dimensions and self.extends(kind, above)\n','            pass\n'),
("the type arguments of a parent are not looked at",T,'            return not kind.dimensions and not above.dimensions and self.extends(kind, above)\n','            return False\n'),
("a value of a type from elsewhere is a subtype of nothing",T,'(above == Type(OBJECT) or all(','(all('),
("a call has no type",T,'if kind == "MethodInvocation" and node["receiver"] is None and id(node) in self.places:','if False:'),
("the first of two methods of one name counts",T,'                    if found is not None:\n                        return None\n                    found = member, cls','                    found = member, cls'),
("the type variables of a method are types",T,'found is None or found[0]["typeParameters"] or','found is None or'),
("a method that may be inherited is not looked at",T,'            if cls is None or name in cls.implicit:\n                return None\n','            if cls is None:\n                continue\n            if name in cls.implicit:\n                return None\n'),
("values() is what an enum declares",T,'if cls is None or name in cls.implicit:','if cls is None:'),
("a subclass is no subtype",T,'                pending += self.supers(current)\n        return False','        return False'),
("a superclass is a subtype",T,'            if current is above.what:\n                return True\n','            if current is above.what or hasattr(current, "members") and current.category == above.what.category if hasattr(above.what, "members") else False:\n                return True\n'),
("equal type arguments are not looked at",T,'or kind == above and None not in (kind.arguments, above.arguments):\n            return True','or False:\n            return True'),
("null can be assigned to nothing",T,'        if kind is NULL or above == Type(OBJECT) or','        if kind is NULL:\n            return False\n        if above == Type(OBJECT) or'),
("a class without type arguments is not assignable",T,'''        if kind.what == above.what and kind.dimensions == above.dimensions and kind.arguments == ():
            return True ''','''        if False:
            return True '''),
("a box is no Number",T,'{jdk("Number"), jdk("Comparable")} for kind in K.NUMERIC','set() for kind in K.NUMERIC'),
("arrays are assignable like their elements when these are primitive",T,'above.what not in K.PRIMITIVE and (','(True or '),
("an array is no Object[]",T,'        if above.dimensions:                    # (a','        if above.dimensions:\n            return False\n        if above.dimensions:                    # (a'),
("the type of a sum is that of its left side",T,'        return self.valued(node, K._binary_type(one, other)) if','        return self.valued(node, one) if'),
("a byte stays a byte behind a minus",T,'name if name == "boolean" else K.promote(name)','name'),
("a shift has the wider type",T,'            return self.valued(node, K.promote(one))\n','            return self.valued(node, K._binary_type(one, other))\n'),
("a sum with a String is a number",T,'        if operator == "+" and (self.text(left) or self.text(right)):\n            return Type(STRING)\n',''),
("a comparison has the type of its operands",T,'        if operator in _TESTS:\n            return Type("boolean")\n',''),
("the values of ? : have the type of the first",T,'            found = self.common([then, other])\n','            found = then\n'),
("a constant does not get smaller in ? :",T,'                    if small in ("byte", "short", "char"):\n','                    if False:\n'),
("a number that is not constant gets smaller in ? :",T,'if all(kind.what == "int" and kind.value is not None for kind in rest):','if all(kind.what == "int" for kind in rest):\n                            return Type(small)\n                        if all(kind.what == "int" and kind.value is not None for kind in rest):'),
("char and short have the type short",T,'"char": {"int", "long", "float", "double"}','"char": {"short", "int", "long", "float", "double"}'),
("two types have the least upper bound Object",T,'        return self.top(kinds, len(kinds)) or Type(Bound(kinds))','        return self.top(kinds, len(kinds)) or Type(OBJECT)'),
("two types that share nothing have no known type",T,'or Type(OBJECT)      # a type','or Type(object())      # a type'),
("an anonymous class is the class",T,'or found == Type(OBJECT) else Type(Anonymous(found))','or True else Type(Anonymous(found))'),
("new C<>() has no type arguments to infer",T,'                found = found._replace(arguments=None)\n' if False else '            found = found._replace(arguments=None)\n','            pass\n'),
("a type that is declared behind a variable is its type",T,'                    return None                 # a local type that','                    pass                 # a local type that'),
("a type of the package is another one at each place",T,'what = ("outside", name) if self.names.find(name.split(".", 1)[0], scope)[0] == "nowhere" else object()','what = object()'),
("a type that may be inherited is one type",T,'what = ("outside", name) if self.names.find(name.split(".", 1)[0], scope)[0] == "nowhere" else object()','what = ("outside", name)'),
("the class of this is not known",T,'return Type(cls, None if cls.params else ()) if cls is not None else None','return None'),
("this has no type arguments",T,'return Type(cls, None if cls.params else ()) if','return Type(cls) if'),
("class literals have one type",T,'return Type(CLASS, (boxed(what),) if what else None)','return Type(CLASS)'),
("an element of an array has the type of the array",T,'array._replace(dimensions=array.dimensions - 1)','array'),
("a field behind a variable has no known type",T,'self.behind(node) if kind == "NameExpression" else None','None'),
("the length of an array is not known",T,'Type("int") if name == "length" else None','None'),
("a variable with var has no known type",T,'            return self.inferred.get(var)\n','            return None\n'),
("the value of a cast from a number is not known to be a box",T,'                found = Type(jdk(found.what[1].rsplit(".", 1)[-1]))','                pass'),
("an assignment in a switch has the type of its right side",T,'            found = yield self.of(node["left"])\n            return found and found._replace(value=None)','            found = yield self.of(node["right"])\n            return found and found._replace(value=None)'),
# yield (Checker JA1h)
("a yield in a try is not seen",U,'"SwitchStatement", "SwitchBlock", "SwitchGroup", "SwitchRule", "SynchronizedStatement", "TryStatement", "CatchClause"))','"SwitchStatement", "SwitchBlock", "SwitchGroup", "SwitchRule", "SynchronizedStatement"))'),
("a yield in a loop is not seen",U,'"Block", "IfStatement", "WhileStatement", "DoWhileStatement", "ForStatement", "EnhancedForStatement", "LabeledStatement",','"Block", "IfStatement", "LabeledStatement",'),
]
