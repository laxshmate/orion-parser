"""Break the Java graph builder on purpose and check that the cases notice (spec §15.1).

    python tools/conformance/check_java_mutations.py --jdk "$ORION_JDK" [--mutation NAME ...] [--list]

A mutation replaces one text in a copy of the modules (no file of the repository is touched).  The copy builds the graphs
of tests/conformance/java_scope_cases and check_java_names.py compares them with javac's answers: a mutation is detected
when a case differs or fails.  Without a mutation nothing may differ.  Exit code 1 when a mutation is not detected.
"""
from __future__ import annotations

import argparse
import importlib
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "src"), str(HERE)]

import check_java_names as names  # noqa: E402
from java_scope_cases import read_cases  # noqa: E402
from orionparser.languages.java.pipeline import JavaPipeline  # noqa: E402

FILES = ("java_builder", "java_constant", "java_model", "java_reach", "model")

# (what is wrong, module, text, replacement)
MUTATIONS = [
    # scopes
    ("the block of a method is its parameters' scope", "java_builder",
     'self.on_statements((node["statements"], 0), self.block(node["range"], ctx, J.S_BLOCK))',
     'self.on_statements((node["statements"], 0), self.block(node["range"], ctx, J.S_BLOCK).but(scope=ctx.scope))'),
    ("the initializer does not see its own variable", "java_builder",
     '        self.declarator(node, node["variables"][0], kind, ctx)\n'
     '        items = [*self.visits(node["modifiers"], ctx), self.visit(node["variableType"], ctx)]\n        for variable in node["variables"]:\n'
     '            items += [(_Builder.on_declarator, (node, variable, kind), ctx), *self.extras(variable, ctx)]\n'
     '            if variable["initializer"] is not None:\n                items.append(self.visit(variable["initializer"], ctx))\n',
     '        items = [*self.visits(node["modifiers"], ctx), self.visit(node["variableType"], ctx)]\n        for variable in node["variables"]:\n'
     '            if variable["initializer"] is not None:\n                items.append(self.visit(variable["initializer"], ctx))\n'
     '            items += [(_Builder.on_declarator, (node, variable, kind), ctx), *self.extras(variable, ctx)]\n'),
    ("a field wins over a local variable", "java_builder",
     '            found = scope.vars.get(name)\n            cls = scope.cls\n',
     '            found = scope.vars.get(name)\n            cls = scope.cls\n            outer = scope.parent\n            while found is not None and cls is None and outer is not None:\n                found = outer.vars.get(name) if outer.cls is not None and name in outer.vars else found\n                outer = outer.parent\n'),
    ("the outer class's member wins", "java_builder",
     '            if found is not None:\n                if blocked is not None:\n                    return _BLOCKED, found, blocked\n',
     '            if found is not None and cls is not None and cls.outer is not None and name in cls.outer.fields and fields:\n'
     '                scope = scope.parent\n                continue\n'
     '            if found is not None:\n                if blocked is not None:\n                    return _BLOCKED, found, blocked\n'),
    ("lambda parameters leak", "java_builder",
     'inner = ctx.but(parent=owner.node, owner=owner, scope=_Scope("func", ctx.scope), labels=None)',
     'inner = ctx.but(parent=owner.node, owner=owner, labels=None)'),
    ("the variable of a for leaks", "java_builder",
     '        ctx = self.block(node["range"], ctx, J.S_FOR)\n        init',
     '        ctx = self.block(node["range"], ctx, J.S_FOR).but(scope=ctx.scope)\n        init'),
    ("the expression of a for-each sees its variable", "java_builder",
     'self.visit(node["iterable"], inner.but(scope=ctx.scope))', 'self.visit(node["iterable"], inner)'),
    ("the parameter of a catch leaks", "java_builder",
     'ctx = self.block(node["range"], ctx, J.S_CATCH)', 'ctx = self.block(node["range"], ctx, J.S_CATCH).but(scope=ctx.scope)'),
    ("the resources are seen in catch and finally", "java_builder",
     'ctx, J.S_RESOURCES)', 'ctx, J.S_RESOURCES).but(scope=ctx.scope)'),
    ("a group of a switch has its own variables", "java_builder",
     '        while scope.kind in ("flow", "group"):\n            if scope', '        while scope.kind in ("flow",):\n            if scope'),
    ("local classes are seen in the next group", "java_builder",
     '        while scope.kind == "flow":\n            scope = scope.parent\n        scope.types[cls.name] = cls',
     '        while scope.kind in ("flow", "group"):\n            scope = scope.parent\n        scope.types[cls.name] = cls'),
    ("a local class is seen in the whole method", "java_builder",
     '        scope.types[cls.name] = cls\n',
     '        while scope.kind in ("block", "group", "flow"):\n            scope = scope.parent\n        scope.types[cls.name] = cls\n'),
    ("arguments of an anonymous class see its members", "java_builder",
     '        items += self.visits(node["arguments"], ctx)\n        if "members" in node:',
     '        items += self.visits(node["arguments"], ctx) if "members" not in node else [\n'
     '            self.visit(a, ctx.but(scope=self.make_body("", "class", node, node["members"], ctx.cls, ctx.scope, []).scope))\n'
     '            for a in node["arguments"]]\n        if "members" in node:'),
    ("the header of a class sees its members", "java_builder",
     'cls.header = _Scope("header", scope, around=cls.outer, static=cls.static)',
     'cls.header = _Scope("class", scope, cls)'),
    ("the header is looked up like the body", "java_builder",
     'cls.header = _Scope("header", scope, around=cls.outer, static=cls.static)',
     'cls.header = _Scope("header", scope, static=cls.static)'),
    ("the header does not see local classes of its block", "java_builder",
     '                if near.kind in ("block", "group"):\n', '                if False:\n'),
    ("the header of a record is outside", "java_builder",
     'items.append((_Builder.on_component, part, body))', 'items.append((_Builder.on_component, part, head))'),
    ("a compact constructor uses the fields", "java_builder",
     'items.append((_Builder.on_compact_parameters, parameters, inner))',
     'items.append((_Builder.on_compact_parameters, parameters, inner.but(scope=_Scope("func", None))))'),
    ("annotations of a class see its members", "java_builder",
     'items += self.visits(ast["modifiers"], head)', 'items += self.visits(ast["modifiers"], body)'),
    # inheritance
    ("inherited members are not looked for", "java_builder",
     '        while pending:\n            current = pending.pop()\n', '        while pending and False:\n            current = pending.pop()\n'),
    ("a type that is not decided inherits nothing", "java_builder",
     '                    if current not in opened:\n                        opened.append(current)',
     '                    pass'),
    ("private members are inherited", "java_builder",
     '                    elif not own.private:', '                    else:'),
    ("a private member does not hide", "java_builder",
     '                    elif not own.private:\n                        hits.append(own)',
     '                    elif not own.private:\n                        hits.append(own)\n                    else:\n                        pending.append(parent)'),
    ("only the direct supertypes", "java_builder",
     '                    if own is None:\n                        pending.append(parent)', '                    if own is None:\n                        pass'),
    ("interfaces are not looked at", "java_builder",
     'parents = [*ast.get("extends", ()), *ast.get("implements", ())]', 'parents = [*ast.get("extends", ())]'),
    ("the body of an enum constant has no parent", "java_builder",
     'node["body"], ctx.cls, ctx.scope, [ctx.cls])', 'node["body"], ctx.cls, ctx.scope, [])'),
    ("java.lang.Enum has no member type", "java_builder", 'name == "EnumDesc"', 'name == "-"'),
    ("an anonymous class of an unknown type inherits nothing", "java_builder",
     '                             [parent])\n', '                             [parent] if parent else [])\n'),
    ("supertypes of local classes are found late", "java_builder", '        for cls in made:\n            self.supers(cls)\n', ''),
    # name spaces, dotted names
    ("a type wins over a variable", "java_builder",
     '                    state, found, detail = self.find(name, scope, "fields")\n                    if state is _FOUND:',
     '                    state, found, detail = self.find(name, scope, "fields")\n'
     '                    if last and self.find(name, scope, "types")[0] is _FOUND:\n                        state = _NOWHERE\n'
     '                    if state is _FOUND:'),
    ("a member type wins over a field", "java_builder",
     '                    if mode != "type":\n                        state', '                    if mode != "type" and not (name in previous.types and index < last):\n                        state'),
    ("static imports are ignored", "java_builder",
     '        return self.static_on_demand or name in self.static_imported', '        return False'),
    ("a type name can be a variable", "java_builder",
     '                    state, found, detail = self.find(name, scope, "types")\n                    space = J.SP_TYPE if state is _FOUND else space\n            elif previous',
     '                    state, found, detail = self.find(name, scope, "fields")\n                    space = J.SP_TYPE if state is _FOUND else space\n            elif previous'),
    ("type variables are not looked at", "java_builder",
     '                variable, hidden = cls.params.get(name), static or here',
     '                variable, hidden = None, static or here'),
    ("a type variable wins over a member type", "java_builder",
     '            if found is not None:\n                if blocked is not None:\n                    return _BLOCKED, found, blocked\n',
     '            if not fields and cls is not None and name in cls.params:\n                found = cls.params[name]\n'
     '            if found is not None:\n                if blocked is not None:\n                    return _BLOCKED, found, blocked\n'),
    ("an inherited type wins over a type variable", "java_builder",
     '            found = cls.types.get(name)\n            if variable',
     '            found = cls.types.get(name) or self.inherited(cls, name, "types")[0]\n            if variable'),
    ("the type variables of a method are the class's", "java_builder",
     '        scope.types = params\n', '        scope.types = {k: v for k, v in params.items() if k not in ctx.cls.params}\n'),
    ("super.x is the class's own field", "java_builder",
     '                state, found, opened = self.super_field(cls, name)', '                state, found, opened = self.member(cls, name, "fields")'),
    ("this.x can be an outer field", "java_builder",
     '                state, found, opened = self.member(cls, name, "fields")\n            else',
     '                state, found, opened = self.find(name, ctx.scope, "fields")\n                opened = ()\n            else'),
    ("this.new C is the C of the scope", "java_builder",
     '        return self.member(self.instance(node["qualifier"], ctx), _names(node["name"]), "types")',
     '        return *self.find(_names(node["name"]), self.reach and ctx.scope, "types")[:2], ()'),
    # this, super, captures
    ("this is the outermost class", "java_builder", '        if qualifier is None:\n            return ctx.cls, False\n',
     '        if qualifier is None:\n            return ctx.cls.outer or ctx.cls, False\n'),
    ("a lambda has a this of its own", "java_builder",
     '        qualifier = node.get("qualifier")\n        if qualifier is None:\n',
     '        qualifier = node.get("qualifier")\n        if qualifier is None and self.nodes[ctx.owner.node].get("func_kind") == "lambda":\n'
     '            return ctx.cls.outer or ctx.cls, False\n        if qualifier is None:\n'),
    ("qualified this is the innermost class", "java_builder", 'return cls or ctx.cls, cls is not None', 'return ctx.cls, cls is not None'),
    ("I.super is of the enclosing type", "java_builder",
     '                if found is not cls:\n                    return ctx.cls, False\n',
     ''),
    ("the implicit receiver is the innermost class", "java_builder", 'this = detail if found.__class__', 'this = ctx.cls if found.__class__'),
    ("static fields have a receiver", "java_builder", 'detail is not None and not found.static else None', 'detail is not None else None'),
    # pattern variables
    ("pattern variables are never in scope", "java_builder", '        if not names:\n            return ctx\n', '        return ctx\n'),
    ("the else of an if sees what is true", "java_builder",
     'items.append(self.visit(node["else"], self.flow(ctx, when_false)))', 'items.append(self.visit(node["else"], self.flow(ctx, when_true)))'),
    ("the then of an if does not see the pattern", "java_builder",
     'self.visit(node["then"], self.flow(ctx, when_true))]', 'self.visit(node["then"], ctx)]'),
    ("the right side of || is that of &&", "java_builder", '[node["operator"] == "||"])', '[0])'),
    ("?: introduces nothing", "java_builder",
     'self.visit(node["then"], self.flow(inner, when_true)),\n                  self.visit(node["else"]',
     'self.visit(node["then"], inner),\n                  self.visit(node["else"]'),
    ("the body of a while does not see the pattern", "java_builder",
     'inner = self.flow(ctx, self.reach.bindings(node["condition"])[0])\n        self.push(self.visit(node["condition"], ctx)',
     'inner = ctx\n        self.push(self.visit(node["condition"], ctx)'),
    ("the update of a for does not see the pattern", "java_builder", '*self.visits(node["update"], inner)', '*self.visits(node["update"], ctx)'),
    ("the guard does not see the pattern", "java_builder", 'items.append(self.visit(label["guard"], inner))', 'items.append(self.visit(label["guard"], ctx))'),
    ("what a guard introduces is lost", "java_builder",
     '                    inner = self.flow(inner, self.reach.bindings(label["guard"])[0])\n', ''),
    ("! does not swap", "java_reach", 'result = when_false, when_true', 'result = when_true, when_false'),
    ("&& introduces only the left side", "java_reach", '(left[0] + right[0], ())', '(left[0], ())'),
    ("|| introduces when true", "java_reach", '((), left[1] + right[1])', '(left[0] + right[0], left[1] + right[1])'),
    ("only the first variable of a record pattern", "java_reach", 'pending.extend(reversed(node["components"]))', 'pending.extend(node["components"][:1])'),
    ("an if introduces nothing behind it", "java_reach", '                    if applies is not False:', '                    if False:'),
    ("an if always introduces", "java_reach", '                    if applies is not False:', '                    if True:'),
    ("a then that completes introduces", "java_reach", 'for names, stays, stops in ((when_true, then, other), (when_false, other, then)):',
     'for names, stays, stops in ((when_true, then, other), (when_false, other, False)):'),
    ("a loop introduces nothing behind it", "java_reach", 'if kind in ("WhileStatement", "DoWhileStatement", "ForStatement"):', 'if kind in ():'),
    ("do introduces nothing", "java_reach", 'if kind in ("WhileStatement", "DoWhileStatement", "ForStatement"):', 'if kind in ("WhileStatement", "ForStatement"):'),
    ("a break does not matter", "java_reach", '            if names and not self._leaves(', '            if names or self._leaves('),
    ("a break to the label of the loop does not matter", "java_reach", 'labels | {None}):', '{None}):'),
    ("every break in the body matters", "java_reach",
     'jumps - {("break", None), ("continue", None)}, cut\n', 'jumps, cut\n'),
    ("a labeled statement introduces nothing", "java_reach", '        while node["type"] == "LabeledStatement":', '        while False:'),
    ("a break out of a labeled if does not matter", "java_reach",
     '            if self._leaves(jumps | more, labels):\n                return (), True\n', ''),
    ("a swallowed break does not matter", "java_reach", 'return alive, jumps | self._ends[id(body)][2]', 'return alive, jumps'),
    ("throw completes", "java_reach", 'frozenset(("ReturnStatement", "ThrowStatement", ', 'frozenset(("ReturnStatement", '),
    ("while (true) completes", "java_reach", 'ends = False if truth is True', 'ends = True if truth is True'),
    ("constants in conditions are not evaluated", "java_reach", '                ends = False if truth is True', '                ends = False if truth is True and (node["condition"] or {"type": "Literal"})["type"] == "Literal"'),
    ("a switch without default never falls past", "java_reach", 'return None if entries and qualified else True', 'return False'),
    ("a switch with a default can run nothing", "java_reach",
     '                    return False                # default or a pattern: it must be exhaustive\n', '                    return True\n'),
    ("the last group of a switch does not matter", "java_reach", 'alive = _or(_or(last, leaves), ', 'alive = _or(leaves, '),
    ("finally does not matter", "java_reach", 'alive, jumps, cut = _and(alive, now), jumps | more, cut | lost\n            return alive, jumps, cut\n        return True',
     'alive, jumps, cut = alive, jumps | more, cut | lost\n            return alive, jumps, cut\n        return True'),
    ("catch does not matter", "java_reach", 'alive, jumps, cut = _or(alive, now), jumps | more, cut | lost\n            if node["finally"]',
     'jumps, cut = jumps | more, cut | lost\n            if node["finally"]'),
    ("continue does not reach the condition of a do", "java_reach", 'any(("continue", label) in jumps for label in own)', 'False'),
    ("the group's patterns are seen behind the switch block", "java_builder",
     '        if entry["type"] == "SwitchGroup":\n            items.append((_Builder.on_statements, (entry["statements"], 0),\n                          inner.but(scope=_Scope("group", inner.scope))))',
     '        if entry["type"] == "SwitchGroup":\n            items.append((_Builder.on_statements, (entry["statements"], 0),\n                          ctx.but(scope=_Scope("group", ctx.scope))))'),
    # switch
    ("case names are looked up in the scope", "java_builder", '        kind = self.selector(node, ctx)\n', '        kind = False\n'),
    ("case names are never decided", "java_builder", '        kind = self.selector(node, ctx)\n', '        kind = None\n'),
    ("a case name is a constant when the class has one", "java_builder", '        elif kind is None:\n            self.targets',
     '        elif kind is None and self.find(name, ctx.scope, "fields")[0] is not _FOUND:\n            self.targets'),
    # captures, final
    ("effectively final needs no single assignment", "java_builder", 'data["effectively_final"] = not var.writes', 'data["effectively_final"] = True'),
    ("only one assignment is effectively final", "java_builder", '                elif not again >> index & 1:', '                elif False:'),
    ("two assignments are effectively final", "java_builder", '                elif not again >> index & 1:', '                elif True:'),
    ("a loop runs once", "java_reach", '                if again:\n                    continue\n', ''),
    ("continue does not lead back", "java_reach",
     'back = self.leave(node, "continue", (yield self.statement(body, inner)))[0]',
     'back = yield self.statement(body, inner)'),
    ("a break does not carry its state", "java_reach",
     'after = self.leave(node, "break", after)[0]',
     'self.leave(node, "break", after)'),
    ("&& runs both sides", "java_reach",
     'states = right[0], self.join(left[1], right[1])',
     'states = (self.join(right[0], right[1]),) * 2'),
    ("constants do not cut the flow", "java_reach",
     '        return (state, never, True) if truth else (never, state, False)',
     '        return state, state, truth'),
    ("a catch starts behind the try", "java_reach", '        thrown = start[0], self.tried\n', '        thrown = end\n'),
    ("a catch starts before the try", "java_reach", '        thrown = start[0], self.tried\n', '        thrown = start\n'),
    ("jumps skip finally", "java_reach", '(s[0] | state[0], s[1] & state[1]) for s in states', 's for s in states'),
    ("a variable of a switch group stays assigned", "java_reach",
     '                            start = start[0] & ~bit, start[1] | bit',
     '                            pass'),
    ("a declaration does not start again", "java_reach",
     '        return state[0] & ~bit, state[1] | bit',
     '        return state'),
    ("++ does not assign", "java_reach", ' or kind == "UnaryExpression" and node["operator"] in ("++", "--"):', ':'),
    ("a parameter starts unassigned", "java_builder", '                    first |= 1 << index\n', '                    pass\n'),
    ("the variable of a for-each starts unassigned", "java_reach",
     '            state = self.assign(self.bits.get(id(node["variable"]), 0), state)',
     '            pass'),
    ("a catch parameter starts unassigned", "java_reach",
     'self.statement(clause["body"], self.set(clause["parameter"], thrown))',
     'self.statement(clause["body"], self.declare(clause["parameter"], thrown))'),
    ("a pattern variable starts unassigned", "java_reach",
     '            return self.set(node, state)',
     '            return self.declare(node, state)'),
    ("constants that cut the flow are not looked for", "java_builder", '                    and not any(self.has_cut(body) for body in bodies):', '                    or False:'),
    ("the update of a loop that never repeats is not looked for", "java_builder", 'if kind in ("ForStatement", "DoWhileStatement") and', 'if False and'),
    ("a multi-catch parameter is not final", "java_builder", 'or len(types) > 1      #', 'or False      #'),
    ("resources are not final", "java_builder", 'final=node["final"] or kind == J.D_RESOURCE)', 'final=node["final"])'),
    ("interface fields are not final", "java_builder", 'final=implicit or "final" in modifiers', 'final="final" in modifiers'),
    ("interface fields are not static", "java_builder", 'static = implicit or "static" in modifiers', 'static = "static" in modifiers'),
    # constants
    ("fields without final are constants", "java_builder", '        if not var.final or var.init is None', '        if var.init is None'),
    ("constants are not converted to the declared type", "java_builder", '            value = K.convert(value, name)\n', '            pass\n'),
    ("a.X is constant", "java_builder", '        if len(parts) > 1 and parts[-2][0] == J.SP_VALUE:\n            return None\n', ''),
    ("int does not wrap", "java_constant", '    return value - (1 << bits) if value >> (bits - 1) else value', '    return value'),
    ("% is Python's", "java_constant", 'return q if operator == "/" else a - q * b', 'return q if operator == "/" else a % b'),
    ("/ rounds down", "java_constant", '        q = -q if (a < 0) != (b < 0) else q\n', '        q = a // b\n'),
    (">>> is >>", "java_constant", '            a &= (1 << _BITS[kind]) - 1\n', '            pass\n'),
    ("the count of a shift is not masked", "java_constant", 'count = b & (_BITS[kind] - 1)', 'count = b & 127'),
    ("float has the precision of double", "java_constant", '        rounded = round_to(Fraction(value), 24, -126, 127)', '        rounded = value'),
    ("numbers print as in Python", "java_constant", '    if -3 < exponent <= 7:', '    if -5 < exponent <= 16:'),
    ("?: keeps the type of its branch", "java_constant", '    if a == b:\n        return chosen\n', '    return chosen\n'),
    ("octal escapes are not read", "java_constant", 'chr(int(what, 8)) if what[0] in "01234567"', 'what if what[0] in "01234567"'),
    ("a cast to a class is constant", "java_constant", '        if target.get("dimensions") or not (', '        if wanted == "Object":\n            return (yield evaluate(node["operand"], name))\n        if target.get("dimensions") or not ('),
    # labels, positions, IDs
    ("a label leads to the outermost of the name", "java_builder", 'while labels is not None and labels[0] != node["label"]:',
     'while labels is not None and (labels[0] != node["label"] or labels[2] is not None):'),
    ("columns in UTF-16 units", "java_builder", 'return offset16 - bisect_right(self.astral, offset16 - 1) if self.astral else offset16', 'return offset16'),
    ("the first part has the place of the last", "java_builder", 'for index, (name, place, part) in enumerate(zip(names, places, parts)):',
     'for index, (name, place, part) in enumerate(zip(names, places[-1:] + places[1:], parts)):'),
    ("the members of a class count as top-level", "java_builder", "f\"{around['binary_name']}${name}\"", "f\"{around['binary_name']}.{name}\""),
    ("an enum constant is a plain field", "java_builder", '_Var(constant["name"], J.D_ENUM, constant', '_Var(constant["name"], J.D_STATIC, constant'),
    ("the name of an annotation's element is lost", "java_builder",
     '            items += [(_Builder.on_method_name, (pair["name"], pair["nameRange"], J.A_ELEMENT), ctx),\n                      self.visit(pair["value"], ctx)]',
     '            items += [self.visit(pair["value"], ctx)]'),
    ("throws is not walked", "java_builder", '        items += self.type_items(node, "throws", inner)\n', ''),
    ("bounds are not walked", "java_builder", '*self.type_items(ast, "bounds", ctx))', ')'),
    ("a name that may be inherited is called unknown", "java_builder", '        return (_NOWHERE, None, ()) if blocked is None else', '        return (_NOWHERE, None, ()) if True else'),
    ("a type variable wins whatever stands between", "java_builder",
     '            hidden = hidden and variable.__class__ is _TypeParam',
     '            hidden = False'),
    ("something static hides a local type", "java_builder",
     '            hidden = hidden and variable.__class__ is _TypeParam',
     '            hidden = hidden and True'),
    ("a local record, enum or interface is not static", "java_builder",
     '            category != J.C_CLASS or "static"',
     '            nesting == J.N_MEMBER and category != J.C_CLASS or "static"'),
    ("a static nested class is not static", "java_builder",
     '            category != J.C_CLASS or "static" in ast.get("modifiers", ())',
     '            category != J.C_CLASS'),
    ("static methods are not static", "java_builder",
     '_Scope("func", ctx.scope, static="static" in modifiers)',
     '_Scope("func", ctx.scope)'),
    ("static initializers are not static", "java_builder",
     '_Scope("func", ctx.scope, static=node["static"])',
     '_Scope("func", ctx.scope)'),
    ("static fields are not static", "java_builder",
     '{static: _Scope("field", cls.scope, static=static) for',
     '{static: _Scope("field", cls.scope) for'),
    ("a static method hides its own type variables", "java_builder",
     '            hidden = static\n',
     '            hidden = static or here\n'),
    ("a local type in the initializer of a field is like others", "java_builder",
     '                if scope.kind == "func" and variable is not None:',
     '                if variable is not None:'),
    ("a header has the rule of a body", "java_builder", '        header = scope.clause\n', '        header = False\n'),
    ("a header has the type variables of every class around", "java_builder",
     'if found is None and near.kind == "class" and around.local:',
     'if found is None and near.kind == "class" and around is not None:'),
    ("a header has no type variables of the class around", "java_builder",
     'if found is None and near.kind == "class" and around.local:',
     'if False:'),
    ("a member of a local class is not local", "java_builder",
     'in (J.N_LOCAL, J.N_ANONYMOUS) or outer is not None and outer.local',
     'in (J.N_LOCAL, J.N_ANONYMOUS)'),
    ("a condition in an annotation is still the header", "java_builder",
     'inner.types, inner.clause = scope.types, False',
     'inner.types = scope.types'),
    ("annotations of a method do not see it is static", "java_builder",
     'items = [*self.visits(node["modifiers"], inner), ',
     'items = [*self.visits(node["modifiers"], head), '),
    ("X.super goes by the simple name", "java_builder",
     '                _, state, found, _ = self.resolve(names, ctx.scope, "type")[-1]\n',
     '                return ctx.cls, False\n'),
    ("X.super is the class around when it is not decided", "java_builder",
     '                if state is not _FOUND:\n                    return None, False\n',
     '                if state is not _FOUND:\n                    return cls, True\n'),
    ("X.super does not look at an unknown interface of an anonymous class", "java_builder",
     'and (parent is None or parent.category == J.C_INTERFACE)',
     'and parent is not None and parent.category == J.C_INTERFACE'),
    ("X.super of an interface around is that interface", "java_builder",
     'if cls is None or cls.category in (J.C_INTERFACE, J.C_ANNOTATION):',
     'if cls is None:'),
    ("an initializer is not a second assignment", "java_reach",
     '                    state = self.assign(bit, state) if bit else state\n',
     '                    state = (state[0] | bit, state[1] & ~bit)\n'),
    ("behind a loop is the end of its body", "java_reach",
     '            if after is None:\n                after = skip\n',
     '            after = skip if after is None else self.join(after, skip)\n            if after is skip:\n'),
    ("behind a for-each is the state before it", "java_reach",
     '            after = start[0], start[1] & back[1]\n',
     '            after = start\n'),
    ("finally sees what is assigned where no way leads", "java_reach",
     '            if not bit & assigned:              # javac leaves it where no way leads\n                self.tried &= ~bit\n',
     '            self.tried &= ~bit\n'),
    ("a switch as a condition has one way", "java_reach",
     '            return *(yield self.switch(node, state)), None\n',
     '            return (self.join(*(yield self.switch(node, state))),) * 2 + (None,)\n'),
    ("not captured for certain", "java_builder",
     '            if var.maybe_captured and not var.captured:',
     '            if False:'),
    ("captured never certain", "java_builder",
     '            if var.maybe_captured and not var.captured:',
     '            if var.maybe_captured:'),
    ("a case name does not capture", "java_builder",
     '            self.maybe_capture(self.find(name, ctx.scope, "fields")[1], ctx)\n',
     ''),
    ("writes are reads", "java_builder",
     '        self.path_uses(names, node["ranges"]["name"], ctx, "value", access, parts)\n',
     '        self.path_uses(names, node["ranges"]["name"], ctx, "value", J.A_READ, parts)\n'),
    ("no closures", "java_builder", 'extra["closure"] = found.captured = True', 'found.captured = True'),
    ("static methods are called instance methods", "java_builder",
     '"is_static": "static" in modifiers,',
     '"is_static": False,'),
    ("throws is lost", "java_builder", '"throws": [spell(t) for t in node.get("throws", ())]', '"throws": []'),
    ("the dimensions of a result are lost", "java_builder", 'spell(result, node.get("dimensions", 0))', 'spell(result)'),
    ("local classes are member classes", "java_builder",
     'self.make_type(node, ctx.cls, ctx.scope, J.N_LOCAL)',
     'self.make_type(node, ctx.cls, ctx.scope, J.N_MEMBER)'),
    ("for variables are plain locals", "java_builder",
     'self.on_local_variables(node, ctx, J.D_FOR)',
     'self.on_local_variables(node, ctx, J.D_LOCAL)'),
    # annotations, private members
    ("a condition in an annotation sees type variables first", "java_builder",
     'found = around.types.get(name, found) ', 'pass '),
    ("a condition in an annotation does not see local types first", "java_builder",
     'return found.__class__ is not _TypeParam and scope.kind == "func"', 'return False'),
    ("a condition in an annotation in a field is like others", "java_builder",
     'return found.__class__ is not _TypeParam and scope.kind == "func"', 'return found.__class__ is not _TypeParam'),
    ("only && and || leave the header", "java_builder",
     '        right = self.branch(ctx)\n', '        right = self.branch(ctx) if node["operator"] in ("&&", "||") else ctx\n'),
    ("the left side leaves the header too", "java_builder",
     'self.push(self.visit(node["left"], ctx), self.visit(node["right"], right))',
     'self.push(self.visit(node["left"], self.branch(ctx)), self.visit(node["right"], right))'),
    ("a cast in an annotation is still the header", "java_builder",
     '        inner = self.branch(ctx)\n        self.push(*(self.visit(child, inner if', '        inner = ctx\n        self.push(*(self.visit(child, inner if'),
    ("a condition in an annotation sees the type variables of its class first", "java_builder",
     'return found.__class__ is not _TypeParam and scope.kind == "func"', 'return scope.kind == "func"'),
    ("an annotation does not see the variable it is on", "java_builder",
     '        self.declarator(node, node["variables"][0], kind, ctx)\n', ''),
    ("an annotation sees every variable of the declaration", "java_builder",
     '        self.declarator(node, node["variables"][0], kind, ctx)\n',
     '        for variable in node["variables"]:\n            self.declarator(node, variable, kind, ctx)\n'),
    ("the header does not see the constants of its group", "java_builder",
     '            if scope.kind == "group":\n                scope.vars[name] = var\n', ''),
    ("the header sees the constants of earlier groups first", "java_builder",
     '                    found = near.vars.get(name)\n',
     '                    while near.kind != "block":\n                        near = near.parent\n                    found = near.vars.get(name)\n'),
    ("a private field that is not seen wins over the type", "java_builder",
     '                            if other[0] is not _NOWHERE:\n', '                            if False:\n'),
    ("a private field never wins over the type", "java_builder",
     'found.private and self.top(scope) is not self.top(previous.scope):', 'found.private:'),
    ("any field gives way to the type", "java_builder",
     'and found.private and self.top(scope)', 'and self.top(scope)'),
    ("the header of a type sees its private members", "java_builder",
     'self.top(scope) is not self.top(previous.scope):', 'self.top(scope) not in (None, self.top(previous.scope)):'),
    ("private members are seen only in the type itself", "java_builder",
     '        while cls is not None and cls.outer is not None:\n            cls = cls.outer\n        return cls\n\n    def member(',
     '        return cls\n\n    def member('),
    ("only a type of the file is taken instead of a private field", "java_builder",
     '                            if other[0] is not _NOWHERE:\n', '                            if other[0] is _FOUND:\n'),
    ("the type behind a private field counts as a variable", "java_builder",
     '                        if found.__class__ is _Type:\n                            space = J.SP_TYPE\n',
     '                        if found.__class__ is _Type:\n                            space = J.SP_VALUE\n'),
    # headers of classes in a class with a parent from elsewhere
    ("a header does not ask what the class around may inherit", "java_builder",
     '                if opened and blocked is None:\n                    blocked = opened\n                static = static or scope.static\n',
     '                static = static or scope.static\n'),
    ("a header is always open", "java_builder",
     '                if opened and blocked is None:\n                    blocked = opened\n                static = static or scope.static\n',
     '                if blocked is None and around is not None:\n                    blocked = opened or (around,)\n                static = static or scope.static\n'),
    ("a header is open when the class itself has an unknown parent", "java_builder",
     '                if opened and blocked is None:\n                    blocked = opened\n                static = static or scope.static\n',
     '                if blocked is None and around is not None:\n                    blocked = opened or (tuple(around.outer.supers or ()) and self.inherited(around.outer, name, "types")[1] or None\n'
     '                                         if around.outer is not None else None)\n                static = static or scope.static\n'),
    ("everything with an unknown parent around is open", "java_builder",
     '                if opened and blocked is None:\n                    blocked = opened\n            scope = scope.parent\n        return (_NOWHERE, None, ()) if blocked',
     '                if blocked is None:\n                    blocked = opened or ((cls,) if cls.nesting == J.N_LOCAL else None)\n            scope = scope.parent\n        return (_NOWHERE, None, ()) if blocked'),
]


def load(directory, module=None, old=None, new=None):
    """The builder of a copy of the modules with one text replaced."""
    for name in [name for name in sys.modules if name.split(".")[0] == "java_graph_mutant"]:
        del sys.modules[name]
    package = Path(directory) / "java_graph_mutant"
    package.mkdir(exist_ok=True)
    (package / "__init__.py").write_text("")
    for name in FILES:
        text = (ROOT / f"src/orionparser/graph/{name}.py").read_text(encoding="utf-8")
        if name == module:
            if text.count(old) != 1:
                raise SystemExit(f"{old!r} is {text.count(old)} times in {name}.py")
            text = text.replace(old, new)
        (package / f"{name}.py").write_text(text, encoding="utf-8")
    importlib.invalidate_caches()
    return importlib.import_module("java_graph_mutant.java_builder").build_java_graph


def cases_that_differ(build, prepared, stop=True):
    found = []
    for name, source, tree, lines in prepared:
        try:
            g = build(source, path="Case.java", tree=tree)
            wrong = names.J.validate_java_graph(g) or names.compare(source, tree, g, lines, name.startswith("open-"))[0]
        except Exception as error:              # a broken builder may fail in any way
            wrong = [f"{type(error).__name__}: {error}"]
        if wrong:
            found.append((name, wrong[0]))
            if stop:
                break
    return found


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--jdk", type=Path, default=ROOT / ".venv/toolchains/jdk-21.0.2")
    cli.add_argument("--mutation", action="append")
    cli.add_argument("--list", action="store_true")
    args = cli.parse_args()
    sys.dont_write_bytecode = True              # copies written within one second would share a stale .pyc
    if args.list:
        print(*(m[0] for m in MUTATIONS), sep="\n")
        return 0
    if len({m[0] for m in MUTATIONS}) != len(MUTATIONS):
        raise SystemExit("two mutations have one name")
    pipeline = JavaPipeline()
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        sys.path.insert(0, directory)
        cases = read_cases()
        for name, (file, source) in cases.items():
            (stage / "cases" / name).mkdir(parents=True)
            (stage / "cases" / name / file).write_bytes(source.encode("utf-8"))
        names.compile_oracle(args.jdk.resolve(), stage / "classes")
        names.oracle(args.jdk.resolve(), stage / "classes",
                     ["--release", "--separate", *(f"{name}/{file}" for name, (file, _) in cases.items())],
                     stage / "answers", memory="1g", cwd=stage / "cases")
        spans, _ = names.blocks(stage / "answers")
        prepared = [(name, source, pipeline.parse(source), names.lines_of(stage / "answers", spans[f"{name}/{file}"]))
                    for name, (file, source) in cases.items()]
        broken = cases_that_differ(load(stage), prepared, stop=False)
        if broken:
            print("differs without a mutation:", *broken, sep="\n  ")
            return 1
        missed = []
        wanted = [m for m in MUTATIONS if not args.mutation or m[0] in args.mutation]
        for name, module, old, new in wanted:
            start = time.time()
            found = cases_that_differ(load(stage, module, old, new), prepared)
            print(f"{'detected' if found else 'MISSED  '} {name} ({time.time() - start:.1f} s)"
                  + (f": {found[0][0]}: {found[0][1][:110]}" if found else ""), flush=True)
            if not found:
                missed.append(name)
        print(f"{len(wanted)} mutations, {len(missed)} not detected", *missed, sep="\n  ")
    return int(bool(missed))


if __name__ == "__main__":
    raise SystemExit(main())
