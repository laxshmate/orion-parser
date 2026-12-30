"""my mutations of the code of JA1h + those of the last time where the text is still there"""
import sys; sys.path[:0]=["/home/user/wt/ckja1h/tools/conformance","/home/user/wt/ckja1h/src","/home/user/ckja1h/new6","/home/user/ckja1h/new7"]
import check_java_mutations as C, mymut2, mymut7
S="/home/user/wt/ckja1h/src/orionparser/graph/"; src={k:open(S+k+".py").read() for k in("java_builder","java_constant","model","java_untyped")}
B,U="java_builder","java_untyped"
N=[
("array access typed",U,'"ArrayAccess": "array",\n','\n'),
("binary: right side not",U,'                if (yield self.expression(node["right"], head, early)):\n                    return True\n',''),
("operands: receiver of new inner not",U,'if node.get("receiver") is not None or node.get("qualifier") is not None:','if node.get("receiver") is not None:'),
("operands: a parenthesised argument is typed",U,'            while item["type"] == "ParenthesizedExpression":\n                item = item["expression"]\n            if item["type"] == "MethodReference"','            if item["type"] == "MethodReference"'),
("operands: method reference typed",U,'                item = item["qualifier"]\n            elif','                continue\n            elif'),
("operands: conditional argument counts",U,'elif item["type"] in ("ConditionalExpression", "SwitchExpression") \\','elif item["type"] in ("SwitchExpression",) \\'),
("operands: switch argument counts",U,'elif item["type"] in ("ConditionalExpression", "SwitchExpression") \\','elif item["type"] in ("ConditionalExpression",) \\'),
("operands: new C(j) has none",U,'                    or node["type"] == "NewClass" and not node.get("diamond") and not inner:','                    or False:'),
("operands: new C(j, lambda) typed inside",U,'and not node.get("diamond") and not inner:','and not node.get("diamond"):'),
("switch: early value blocks typed",U,'            return True                         # (a value can use what is declared in the switch)','            return False'),
("switch: null first is a type",U,'if all(kind == "null" for kind in kinds[:answers.index(True)]):','if answers.index(True) == 0:'),
("switch: typed of one kind is open",U,'return len(typed) > 1 and (None in typed or len(set(typed)) > 1)','return len(typed) > 1'),
("switch: several unknown typed",U,'return len(typed) > 1 and (None in typed or len(set(typed)) > 1)','return len(typed) > 1 and len(set(typed)) > 1'),
("switch: null counts as typed",U,'if not answer and kind != "null"]','if not answer]'),
("values: throw gives a value",U,'elif body["type"] != "ThrowStatement":','else:'),
("kind: class name in statement",U,'else ("class", name) if rule else None','else ("class", name)'),
("kind: new in statement",U,'if value["type"] == "NewClass" and rule and','if value["type"] == "NewClass" and'),
("kind: anonymous class is the class",U,'and "members" not in value \\','\\'),
("kind: array cast is the primitive",U,'if target.get("dimensions") or name','if name'),
("enter_call: ? : not",U,'            elif kind == "ConditionalExpression":\n                pending += (node["then"], node["else"])\n',''),
("enter_call: then only",U,'pending += (node["then"], node["else"])','pending += (node["then"],)'),
("enter_call: diamond not",U,'elif kind == "NewClass" and node.get("diamond"):','elif False:'),
("enter_call: every new",U,'elif kind == "NewClass" and node.get("diamond"):','elif kind == "NewClass":'),
("parameter: the innermost call only",U,"        while self.met and id(node) in self.passed:","        if self.met and id(node) in self.passed:"),
("parameter: false is remembered as true",U,"        return False\n\n    def enter_call","        self.early.update(dict.fromkeys(asked, False))\n        return False\n\n    def enter_call"),
("of_value: any expression",U,'                return False\n            if node.get("operator")','                pass\n            if node.get("operator")'),
("of_value: ++",U,'            if node.get("operator") in ("++", "--"):\n                return False\n',''),
("results: labels not",U,'"LabeledStatement",\n','\n'),
("results: try not",U,'"SynchronizedStatement", "TryStatement", "CatchClause"','"SynchronizedStatement"'),
("results: loops not",U,'"IfStatement", "WhileStatement", "DoWhileStatement"','"IfStatement"'),
("var after its initializer typed",B,"        var.untyped = self.untyped.of(source)","        var.untyped = False"),
("var stays untyped",B,"        var.untyped = self.untyped.of(source)","        var.untyped = var.untyped or self.untyped.of(source)"),
("for each never",B,'            items.append((_Builder.on_for_each_type, node, inner))\n','            pass\n'),
("met only in class initializer",B,"var.untyped = self.untyped.met = True","var.untyped = True"),
("lambda parameter var typed",B,"self.on_parameter(node, ctx, J.D_LAMBDA, untyped)","self.on_parameter(node, ctx, J.D_LAMBDA)"),
("lambda parameter typed",B,"            var.untyped = untyped\n            self.declare(var, node, ctx, init=True)\n\n","            self.declare(var, node, ctx, init=True)\n\n"),
("head: perhaps not",B,"(detail[2] if state is not _FOUND and len(detail) > 2 else (found,))","(found,)"),
("head: other scope not",B,"for around in (scope, scope.other) if around is not None","for around in (scope,)"),
("meaning: only blocked",B,"if state is not _FOUND and len(names) > 1:","if state is _BLOCKED and len(names) > 1:"),
("element: java.lang decided always",B,'_names(written).startswith("java.lang.") and any(','_names(written).startswith("java.lang.") or any('),
("element: annotation Target only by any",B,'item["name"].startswith("java.lang.annotation.")','item["name"].startswith("java.lang.")'),
("element: other never",B,"or other and target == kind.name and","or False and target == kind.name and"),
("element: other any name",B,'or other and target == kind.name and target in ("String", "Class")','or other and target in ("String", "Class")'),
("kind: annotation String",B,'return K.UNKNOWN if value["name"].rsplit(".", 1)[-1] in ("String", "Class") else "annotation"','return "annotation"'),
("kind: ? : of an untyped",B,'if self.untyped.met and value["type"] != "ConditionalExpression":','if self.untyped.met:'),
("kind: perhaps not",B,"mean(node) in (_ERRONEOUS, _PERHAPS)","mean(node) is _ERRONEOUS"),
("can_stand: untyped beside",B,"else _PERHAPS if self.untyped_name(item, scope) else K.UNKNOWN","else K.UNKNOWN"),
("primitive: array variable",B,"if var.__class__ is not _Var or var.dims or var.written is None:","if var.__class__ is not _Var or var.written is None:"),
("primitive: any type",B,"return name if name in K.PRIMITIVE and not (","return name if not ("),
]
if __name__=="__main__":
    ok=[]
    for n,m,a,b in N+mymut7.N+[(k,B,a,b) for k,a,b in mymut2.M]:
        c=src[m].count(a)
        if c!=1: print("NOT APPLICABLE",c,n)
        else: ok.append((n,m,a,b))
    C.MUTATIONS=ok; print(len(ok),"applicable",flush=True)
    if "-l" not in sys.argv: sys.argv=["x","--jdk",sys.argv[1]]; raise SystemExit(C.main())
