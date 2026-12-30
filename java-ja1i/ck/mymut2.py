"""my own mutations of the code of JA1f, on the collection of cases (the implementer's harness)"""
import sys; sys.path[:0]=["/home/user/wt/ja1g/tools/conformance","/home/user/wt/ja1g/src"]
import check_java_mutations as C, re
B="java_builder"; src=open("/home/user/wt/ja1g/src/orionparser/graph/java_builder.py").read()
M=[
("all_of: flow scopes that are not certain too","            if scope.certain:\n                out.vars","            if True:\n                out.vars"),
("all_of: without pattern variables","            if scope.certain:\n                out.vars","            if scope.kind != 'flow':\n                out.vars"),
("all_of: stops at func","        while scope.cls is None and scope.parent is not None:\n            if scope.certain:","        while scope.cls is None and scope.parent is not None and scope.kind != 'func':\n            if scope.certain:"),
("all_of: without the type variables of a method","                out.types.update(scope.types)\n            scope = scope.parent","                out.types.update({k: v for k, v in scope.types.items() if v.__class__ is not _TypeParam})\n            scope = scope.parent"),
("all_of: type variables of a class win only for anonymous","scope.cls is not None and scope.cls.local:","scope.cls is not None and scope.cls.nesting == J.N_LOCAL:"),
("of_code: method variables of a local class only","            return found.method\n","            return found.method and found.scope is not None and found.scope.around is not None and found.scope.around.local\n"),
("of_code: always for type variables of anything","            return found.method\n","            return True\n"),
("generic None: treated as generic","            elif generic is None:\n                other","            elif generic is None:\n                near = _ALL\n            elif False:\n                other"),
("generic None: treated as not generic","            elif generic is None:\n                other","            elif False:\n                other"),
("choice: diamond call not","True if ctx.argument[2] else self.choice","self.choice(*ctx.argument[:2]) or ctx.argument[2] and None if ctx.argument[2] else self.choice"),
("choice: only the first class","            self.choices[key] = None if","            self.choices[key] = None if len(possible) != 2 or"),
("choice: contradiction is generic","None if possible[True] == possible[False] else possible[True]","possible[True] if possible[True] or possible[False] else None"),
("choice: both allowed is not generic","None if possible[True] == possible[False] else possible[True]","False if possible[True] and possible[False] else None if possible[True] == possible[False] else possible[True]"),
("choice: near of the branch not empty","False: _Scope(\"header\", inner.scope, around=ctx.cls, near=near)","False: _Scope(\"header\", inner.scope, around=ctx.cls)"),
("choice: generic near without pattern scope","near=self.all_of(inner.scope))}","near=self.all_of(ctx.scope))}"),
("values: else gets then's names",'zip(("then", "else"), self.reach.bindings(item["condition"]) if scope else ((), ()))','zip(("else", "then"), self.reach.bindings(item["condition"]) if scope else ((), ()))'),
("values: near of an outer branch is kept","                    inner, near = scope, _EMPTY\n","                    inner = scope\n"),
("values: cast passes",'            if item["type"] == "ParenthesizedExpression":\n                pending.append((item["expression"]','            if item["type"] in ("ParenthesizedExpression", "CastExpression"):\n                pending.append((item.get("expression", item.get("operand"))'),
("annotation_names: names in a nested annotation as in the branch around",'True if child["type"] in _ANNOTATIONS and kind == "Type" else clause and not','clause and not'),
("annotation_names: condition of ? : is a branch",'kind == "ConditionalExpression" and child is not item["condition"]','kind == "ConditionalExpression"'),
("annotation_names: left operand too",'kind == "BinaryExpression" and child is item["right"]','kind == "BinaryExpression"'),
("annotation_names: cast type too",'kind == "CastExpression" and child is item["operand"]','kind == "CastExpression"'),
("allowed: BLOCKED is no",'        if state is not _FOUND:\n            return True\n        if first','        if state is not _FOUND:\n            return state is _BLOCKED\n        if first'),
("allowed: NOWHERE only","        if state is not _FOUND:\n            return True\n        if first","        if state is _NOWHERE:\n            return False\n        if state is not _FOUND:\n            return True\n        if first"),
("allowed: static around, own field","                and detail is not scope.around and","                and"),
("allowed: static around counts for anonymous","scope.around is not None and scope.around.static \\","scope.around is not None and (scope.around.static or scope.around.nesting == J.N_ANONYMOUS) \\"),
("allowed: static around only member classes","scope.around is not None and scope.around.static \\","scope.around is not None and scope.around.static and scope.around.nesting == J.N_MEMBER \\"),
("allowed: static around only local ones","scope.around is not None and scope.around.static \\","scope.around is not None and scope.around.static and scope.around.nesting == J.N_LOCAL \\"),
("allowed: behind a variable","                if found.__class__ is _Var and self.annotates(found) \\","                if True or found.__class__ is _Var and self.annotates(found) \\"),
("allowed: a field that is private does not stop","                        if what == \"types\" or member.static:\n                            pending.append((member, index + 1, False))\n                        break","                        if what == \"types\" or member.static:\n                            pending.append((member, index + 1, False))\n                            break"),
("allowed: types before fields","(\"types\",) if mode == \"type\" else (\"fields\", \"types\"):","(\"types\",) if mode == \"type\" else (\"types\", \"fields\"):"),
("allowed: open parent is no","                        return True\n                    if state is _FOUND and not","                        return False\n                    if state is _FOUND and not"),
("allowed: private always hidden","not (member.private and (variable or self.top(scope) is not self.top(found.scope)))","not member.private"),
("allowed: bound not found is no","                    if state is not _FOUND:\n                        return True\n                    pending.append((meaning","                    if state is not _FOUND:\n                        return False\n                    pending.append((meaning"),
("annotates: var never",'var.written is None or _names(var.written) == "var" or','var.written is None or'),
("annotates: final needed for var",'_names(var.written) == "var" or','_names(var.written) == "var" and var.final or'),
("annotates: enum constant only constant","var.kind == J.D_ENUM or var.written is None","var.written is None"),
("annotates: everything","self.constant(var) is not None","True"),
("annotates: unknown constant is none","self.constant(var) is not None","self.constant(var) not in (None, K.UNKNOWN)"),
("maybe_capture: any variable","(not ctx.constant or self.annotates(var))","True"),
("maybe_capture: none in annotations","(not ctx.constant or self.annotates(var))","not ctx.constant"),
("maybe_capture: own owner too","var.owner is not None and var.owner is not ctx.owner \\\n                and (","var.owner is not None \\\n                and ("),
("constant ctx kept in a class body","labels=None, entry=None,\n                       near=None, argument=None, constant=False)","labels=None, entry=None,\n                       near=None, argument=None)"),
("resolve: later parts from the generic side","            one, other = parts[index], others[index]\n","            other, one = parts[index], others[index]\n"),
("resolve: same first decides nothing","        if parts[0][2] is others[0][2]:         # (the","        if parts[-1][2] is others[-1][2]:         # (the"),
("resolve: captured only when both","for part in (parts, others) if part[0][2] is not None)","for part in (parts, others) if parts[0][2] is not None and others[0][2] is not None)"),
("space_of: head is a value",'index < len(names) - 1 or mode == "head"','index < len(names) - 1'),
("space_of: type mode first part ambiguous removed",'J.SP_AMBIGUOUS if index < len(names) - 1 or mode == "head" else J.SP_TYPE if mode == "type"','J.SP_TYPE if mode == "type" else J.SP_AMBIGUOUS if index < len(names) - 1 or mode == "head"'),
("bound: with type arguments of a dotted name",'        return _NOWHERE if found is None else _FOUND, found','        return _NOWHERE, found'),
("bound: looked up outside of the header","state, meaning = self.bound(bound, found.scope)","state, meaning = self.bound(bound, found.scope.parent)"),
("method params: scope is not kept",'params = {p["name"]: _TypeParam(p, scope) for p in node.get("typeParameters", ())}\n        scope.types','params = {p["name"]: _TypeParam(p) for p in node.get("typeParameters", ())}\n        scope.types'),
("inherited: private is seen","                    elif not own.private:\n","                    else:\n"),
("written: call with type arguments never late",'                           if item["type"] in _DEFERRED\n','                           if item["type"] in _DEFERRED and not written\n'),
("late: every NewClass with body",'item["type"] == "NewClass" and item.get("diamond") else ctx)','item["type"] == "NewClass" and (item.get("diamond") or "members" in item) else ctx)'),
]
if __name__=="__main__":
    ok=[]
    for n,a,b in M:
        c=src.count(a)
        if c!=1: print("NOT APPLICABLE",c,n)
        else: ok.append((n,B,a,b))
    C.MUTATIONS=ok
    if "-l" not in sys.argv: sys.argv=["x","--jdk",sys.argv[1]]; raise SystemExit(C.main())
