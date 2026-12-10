"""Declaration constraints of the C graph builder that need full types (docs/specs/c-property-graph-spec.md
§12.17.1, 2026-12-11; audit 5): Clang's errors for declarator shapes, incomplete types, bit-fields, duplicate
names, initializers that are not allowed or not constant, designators, `_Generic`, `_Atomic` and `_Alignas`.
Every one is an ``err_`` of Clang (an error in every mode) at Clang's place.  Mixin of CGraphBuilder, after
TypeChecks (c_types.py), whose full types it reads."""
from __future__ import annotations

from .c_types import B, quals_of, unqual, _INT_RANK


class DeclChecks:

    def decls_init(self):
        self.tentative = []             # (node, name offset, name): file-scope definitions of incomplete type
        self.const_init = {}            # const scalar Var → its initializer (GNU folding of case values)
        self.switch_protected = []
        self.defining = set()           # struct / union Type nodes whose member list is being read
        self.flexible_records = set()   # struct Type nodes that end with a flexible array member
        self.field_offsets = {}         # field Var → offset of its name

    # -- helpers -----------------------------------------------------------------------------------------------
    def incomplete(self, t):
        """True if ``t`` is an incomplete object type now (void, an array without length, a struct / union not
        defined yet); None if not known."""
        if t is None:
            return None
        if self.void_t(t):
            return True
        if t[0] == "a":
            return t[2] is None or bool(self.incomplete(t[1]))
        if t[0] == "s":
            return not self.nodes[t[1]].get("is_complete") or t[1] in self.defining
        return False

    def declarator_mark(self, d, opener):
        """Where the `[` / `(` of an array / function declarator node stands."""
        inner = d.get("declarator")
        if inner is None:
            at = self.start_of(d)
            return at if at is not None and self.source.startswith(opener, at) else self.next_op(at, opener)
        return self.next_op(self.end_of(inner), opener)

    def keyword_in(self, node, words, stop=None):
        """The offset of the first of ``words`` written in AST node ``node`` (before ``stop``), or None."""
        import re
        start = self.start_of(node) if isinstance(node, dict) else node
        if start is None:
            return None
        end = stop if stop is not None else self.end_of(node) if isinstance(node, dict) else None
        m = re.compile(r"\b(?:" + "|".join(words) + r")\b").search(self.source, start, end or len(self.source))
        return m.start() if m else None

    # -- declarator shapes (Clang's BuildArrayType / BuildFunctionType) ----------------------------------------
    def check_declarator_shape(self, base, chain, name=None):
        """An array of functions or of an incomplete type, a function returning an array or a function."""
        self.about(None)
        if not self.check_on or base is None:
            return
        t = base
        for index in range(len(chain) - 1, -1, -1):
            d = chain[index]
            kind = d["type"]
            if kind == "ArrayDeclarator":
                if t[0] == "f":
                    if name:
                        self.type_reject(self.declarator_mark(d, "["), f"'{name}' declared as array of functions of "
                                                                       f"type {self.show(t)}")
                    return
                if self.incomplete(t):
                    self.type_reject(self.declarator_mark(d, "["), f"array has incomplete element type "
                                                                   f"{self.show(t)}")
                    return
            elif kind == "FunctionDeclarator":
                if t[0] in ("a", "f"):
                    what = "array" if t[0] == "a" else "function"
                    self.type_reject(self.declarator_mark(d, "("), f"function cannot return {what} type "
                                                                   f"{self.show(t)}")
                    return
            t = self.derive_ft(t, [d])
            if t is None:
                return

    def check_type_name(self, type_name):
        if not self.check_on or not isinstance(type_name, dict):
            return
        if self.attribute_in(type_name):
            return
        self.check_declarator_shape(self.spec_ft(type_name["specifiers"]), self.chain(type_name.get("declarator"))[1])

    # -- objects -----------------------------------------------------------------------------------------------
    def check_object_type(self, node, name, offset, t, storage, init, chain):
        """A variable of incomplete type (C17 6.7p7, 6.9.2p3): void; a struct / union not defined (a file-scope
        tentative definition: at the end of the unit, if it is still not defined); an array without length and
        without initializer in a block."""
        self.about(None)
        if not self.check_on or t is None or offset is None:
            return
        extern = storage == "extern"
        if extern and init is None:
            return
        if self.void_t(t):
            self.type_reject(offset, f"variable has incomplete type {self.show(t)}")
            return
        if t[0] == "s" and not self.nodes[t[1]].get("is_complete"):
            if self.fn is None and init is None:
                self.tentative.append((t, name, offset))
            elif init is None or init.get("type") != "InitializerList":
                self.type_reject(offset, f"variable has incomplete type {self.show(t)}")
            return
        if t[0] == "a" and t[2] is None and init is None and self.fn is not None and not extern:
            self.type_reject(offset, "definition of variable with array type needs an explicit size or an "
                                     "initializer")

    def finish_checks(self):
        """Clang's ActOnEndOfTranslationUnit: tentative definitions whose type was never completed."""
        for t, name, offset in self.tentative:
            if not self.nodes[t[1]].get("is_complete"):
                self.about(None)
                self.type_reject(offset, f"tentative definition has type {self.show(t)} that is never completed")

    def check_vla_initializer(self, chain, init):
        """`int a[n] = {…}` (C17 6.7.9p3): "variable-sized object may not be initialized", at the length."""
        self.about(init)
        if not self.check_on or init is None:
            return
        for d in chain:
            if d["type"] != "ArrayDeclarator":
                return
            size = d.get("size")
            if size is not None and not isinstance(self.constant(size), int) and self.ice_problem(size) == "error":
                self.type_reject(self.written_start(size), "variable-sized object may not be initialized")
                return

    def check_vla_compound_literal(self, e):
        self.about(e)
        if not self.check_on:
            return
        for d in self.chain(e["target"].get("declarator"))[1]:
            if d["type"] != "ArrayDeclarator":
                return
            size = d.get("size")
            if size is not None and not isinstance(self.constant(size), int) and self.ice_problem(size) == "error":
                self.type_reject(self.start_of(e), "variable-sized object may not be initialized")
                return

    def check_initializer_allowed(self, name, offset, what):
        """An initializer on a function or a typedef (Clang: "illegal initializer"), on a block-scope `extern`."""
        self.about(None)
        if what == "extern":
            self.type_reject(offset, "declaration of block scope identifier with linkage cannot have an initializer")
        else:
            self.type_reject(offset, "illegal initializer (only variables can be initialized)")

    # -- parameters --------------------------------------------------------------------------------------------
    def check_parameter_names(self, function):
        """Two parameters of one function with the same name (Clang: "redefinition of parameter")."""
        self.about(None)
        if not self.check_on or function is None or function.get("type") != "FunctionDeclarator":
            return
        seen = set()
        for p in function.get("parameters") or ():
            if p.get("type") == "Identifier":
                name, at = p["name"], self.start_of(p)
            elif p.get("type") == "Parameter" and p.get("declarator") is not None:
                name, _ = self.chain(p["declarator"])
                at = self.name_offset(p["declarator"])
            else:
                continue
            if name is None:
                continue
            if name in seen:
                self.type_reject(at, f"redefinition of parameter '{name}'")
                return
            seen.add(name)

    def check_thread_local_function(self, decl, name_offset):
        self.about(None)
        at = self.keyword_in(decl, ("_Thread_local", "__thread"), name_offset)
        if at is not None:
            self.type_reject(at, f"'{self.source[at:at + (13 if self.source.startswith('_Thread', at) else 8)]}' "
                                 f"is only allowed on variable declarations")

    # -- members -----------------------------------------------------------------------------------------------
    def check_member(self, owner, name, t, offset, chain, width, width_value, member_offset, seen):
        """One member of a struct / union: a function, an incomplete type (a flexible array member is checked at
        the end), the type of a bit-field and its width, a duplicate name.  ``seen``: names so far."""
        self.about(None)
        if not self.check_on:
            return
        if name is not None and name in seen:
            self.type_reject(offset, f"duplicate member '{name}'")
            return
        if t is None:
            return
        if t[0] == "f":
            self.type_reject(offset, f"field '{name}' declared as a function")
            return
        if t[0] != "a" and self.incomplete(t):
            self.type_reject(offset, f"field has incomplete type {self.show(t)}")
            return
        if width is not None:
            integer = self.integer_name(t)
            if integer is None and not (t[0] == "e"):
                if t[0] in ("b", "p", "s", "a"):
                    self.type_reject(offset if name else member_offset,
                                     f"bit-field '{name}' has non-integral type {self.show(t)}" if name else
                                     f"anonymous bit-field has non-integral type {self.show(t)}")
                return
            bits = 1 if integer == "_Bool" else self.int_bits(integer) if integer else None
            if isinstance(width_value, int) and bits is not None and width_value > bits:
                unit = "bit" if bits == 1 else "bits"
                self.type_reject(offset if name else member_offset,
                                 f"width of bit-field '{name}' ({width_value} bits) exceeds the width of its type "
                                 f"({bits} {unit})" if name else
                                 f"width of anonymous bit-field ({width_value} bits) exceeds the width of its type "
                                 f"({bits} {unit})")

    def check_flexible_members(self, owner, keyword, members):
        """At the end of a struct / union (Clang's ActOnFields): an array without length is allowed as the last
        member of a struct that has another named member."""
        self.about(None)
        if not self.check_on:
            return
        for index, (name, t, offset) in enumerate(members):
            if t is not None and t[0] == "s" and t[1] in self.flexible_records and keyword == "struct"                     and index != len(members) - 1 and offset is not None:
                self.type_reject(offset, f"field '{name}' with variable sized type {self.show(t)} not at the end of "
                                         f"a struct or class is a GNU extension", "pedantic")
                return
            if t is None or t[0] != "a" or t[2] is not None:
                continue
            if keyword == "struct" and index == len(members) - 1:
                self.flexible_records.add(owner)
            if keyword == "union":
                self.type_reject(offset, f"flexible array member '{name}' in a union is not allowed")
            elif index != len(members) - 1:
                self.type_reject(offset, f"flexible array member '{name}' with type {self.show(t)} is not at the "
                                         f"end of struct")
            elif not any(n for n, _, _ in members[:index]):
                self.type_reject(offset, f"flexible array member '{name}' not allowed in otherwise empty struct")
            return

    def check_anonymous_member(self, nested, seen):
        """A member of an anonymous struct / union named like an earlier member of the enclosing one."""
        self.about(None)
        if not self.check_on:
            return
        for inner_name, inner in self.fields.get(nested, ()):
            if inner_name is not None and inner_name in seen:
                self.type_reject(self.field_offsets.get(inner), f"member of anonymous "
                                                                f"{self.nodes[nested].get('category')} redeclares "
                                                                f"'{inner_name}'")
                return

    def check_enumerator_name(self, name, offset):
        self.about(None)
        if not self.check_on:
            return
        previous = self.scopes[-1].get(name)
        if previous is not None and self.nodes[previous].get("role") == "enumerator":
            self.type_reject(offset, f"redefinition of enumerator '{name}'")

    # -- tags --------------------------------------------------------------------------------------------------
    def tag_name_offset(self, spec):
        start = self.start_of(spec)
        if start is None or not spec.get("tag"):
            return start
        import re
        m = re.compile(r"\b" + re.escape(spec["tag"]) + r"\b").search(self.source, start)
        return m.start() if m else start

    def check_tag(self, spec, keyword, standalone):
        """`struct S` / `union S` / `enum S` again: a second definition in one scope, a different kind of tag."""
        self.about(None)
        tag = spec.get("tag")
        if not self.check_on or not tag:
            return
        body = spec.get("members") if keyword != "enum" else spec.get("enumerators")
        same_scope = self.tags[-1].get(tag)
        found = same_scope if (body is not None or standalone) else self.lookup_tag(tag)
        if found is None:
            return
        data = self.nodes[found]
        if data.get("category") != keyword:
            self.type_reject(self.start_of(spec), f"use of '{tag}' with tag type that does not match previous "
                                                  f"declaration")
            return
        if body is not None and data.get("is_complete"):
            self.type_reject(self.tag_name_offset(spec), f"redefinition of '{tag}'")

    # -- sizeof ------------------------------------------------------------------------------------------------
    def check_sizeof_complete(self, e, op, operand, operand_ct=None):
        self.about(e)
        if not self.check_on:
            return
        if operand.get("type") == "TypeName":
            t, at = self.type_name_ft(operand), self.start_of(e)
            sizeless = self.sve_type_name(operand_ct)        # (not type_name again: it would define a tag twice)
        else:
            t, at = self.expr_ft(operand), self.operand_start(e)
            sizeless = None
        if sizeless is not None:
            what = "sizeof" if op == "sizeof" else "alignof"
            self.type_reject(at, f"invalid application of '{what}' to sizeless type '{sizeless}'")
            return
        if t is None or self.void_t(t) or t[0] == "f":
            return
        if self.incomplete(t):
            what = "sizeof" if op == "sizeof" else "alignof"
            self.type_reject(at, f"invalid application of '{what}' to an incomplete type {self.show(t)}")

    # -- _Atomic, _Alignas -------------------------------------------------------------------------------------
    def check_atomic_specifier(self, spec):
        self.about(None)
        if not self.check_on:
            return
        t = self.type_name_ft(spec["target"])
        if t is None:
            return
        at = self.start_of(spec)
        if t[0] == "a":
            self.type_reject(at, f"_Atomic cannot be applied to array type {self.show(t)}")
        elif t[0] == "f":
            self.type_reject(at, f"_Atomic cannot be applied to function type {self.show(t)}")
        elif quals_of(t):
            self.type_reject(at, f"_Atomic cannot be applied to qualified type {self.show(t)}")
        elif self.incomplete(t):
            self.type_reject(at, f"_Atomic cannot be applied to incomplete type {self.show(t)}")

    def check_alignas(self, info, ct, dims, t):
        """`_Alignas(n)`: a power of 2, not less than the type's own alignment (C17 6.7.5p4-5)."""
        self.about(None)
        if not self.check_on:
            return
        specs = [s for s in info.get("specifiers") or () if isinstance(s, dict)
                 and s.get("type") == "AlignmentSpecifier"]
        values = []
        for spec in specs:
            operand = spec["operand"]
            if operand.get("type") == "TypeName" and any(
                    isinstance(x, dict) and (x.get("members") is not None or x.get("enumerators") is not None)
                    for x in operand.get("specifiers") or ()):
                return          # (alignment_value reads the type name again: a tag defined there would be twice)
            value = self.alignment_value(operand)
            if not isinstance(value, int):
                return
            if value and value & (value - 1):
                self.type_reject(self.start_of(spec), "requested alignment is not a power of 2")
                return
            values.append(value)
        if not values or not max(values) or t is None:
            return
        found = self.evaluator.size_align(ct, dims)
        if found is None or not isinstance(found[1], int):
            return
        if max(values) < found[1]:
            self.type_reject(self.start_of(specs[0]), f"requested alignment is less than minimum alignment of "
                                                      f"{found[1]} for type {self.show(t)}")

    # -- _Generic ----------------------------------------------------------------------------------------------
    def check_generic(self, e):
        """C17 6.5.1.1p2: no two association types compatible; the controlling type compatible with one of
        them or a default (Clang's ActOnGenericSelectionExpr)."""
        self.about(e)
        if not self.check_on:
            return
        seen = []
        default = False
        for association in e["associations"]:
            target = association.get("target")
            if target is None:
                default = True
                continue
            t = self.type_name_ft(target)
            if t is None:
                return
            for earlier in seen:
                if self.compatible(earlier, t):
                    self.type_reject(self.start_of(target), f"type {self.show(t)} in generic association compatible "
                                                            f"with previously specified type {self.show(earlier)}")
                    return
            seen.append(t)
        if default:
            return
        controlling = self.value_ft(e["expression"])
        if not self.known_kind(controlling):
            return
        results = [self.compatible(controlling, t) for t in seen]
        if all(r is False for r in results):
            self.type_reject(self.written_start(e["expression"]),
                             f"controlling expression type {self.show(controlling)} not compatible with any generic "
                             f"association type")

    # -- designators -------------------------------------------------------------------------------------------
    def check_designators(self, item, t, report=True):
        """A field designator that names no member; an array index outside the array (Clang's
        CheckDesignatedInitializer).  Returns the type the value initializes, or None."""
        for designator in item["designators"]:
            if t is None:
                return None
            if designator["type"] == "FieldDesignator":
                if t[0] != "s" or not self.nodes[t[1]].get("is_complete"):
                    return None
                field = self.find_field(t[1], designator["name"])
                if field is None:
                    if report and self.fields_known(t[1]):
                        at = self.next_op(self.start_of(designator), ".")
                        at = at + 1 if at is not None else self.start_of(designator)
                        while at is not None and at < len(self.source) and self.source[at].isspace():
                            at += 1
                        self.type_reject(at, f"field designator '{designator['name']}' does not refer to any field "
                                             f"in type {self.show(unqual(t))}")
                    return None
                t = self.var_ft.get(field)
            else:
                if t[0] != "a":
                    return None
                for bound in (designator["index"], designator.get("last")):
                    if bound is None:
                        continue
                    value = self.constant(bound)
                    if not isinstance(value, int):
                        continue
                    if value < 0:
                        if report:
                            self.type_reject(self.written_start(bound), f"array designator value '{value}' is negative")
                        return None
                    if isinstance(t[2], int) and value >= t[2]:
                        if report:
                            self.type_reject(self.written_start(bound), f"array designator index ({value}) exceeds "
                                                                    f"array bounds ({t[2]})")
                        return None
                t = t[1]
        return t

    # -- constant initializers (C17 6.7.9p4, Clang's Expr::isConstantInitializer) --------------------------------
    def expression_place(self, e):
        """Clang's Expr::getExprLoc: an operator's place, a member's name, else the start."""
        kind = e.get("type")
        if kind in ("BinaryExpression", "AssignmentExpression", "CommaExpression"):
            op = e.get("operator", ",")
            return self.op_after(e["left"], op) or self.start_of(e)
        if kind == "UnaryExpression" and not e.get("prefix", True):
            return self.op_after(e["operand"], e["operator"]) or self.start_of(e)
        if kind == "MemberExpression":
            end = self.end_of(e)
            return end - len(e["member"]) if end is not None else self.start_of(e)
        return self.start_of(e)

    def constant_culprit(self, e, depth=0):
        """The first part of an initializer that is not a constant expression Clang can evaluate, or None."""
        if not isinstance(e, dict) or depth > 200:
            return None
        kind = e.get("type")
        if kind == "InitializerList":
            for item in e["elements"]:
                value = item["value"] if item.get("type") == "DesignatedInitializer" else item
                found = self.constant_culprit(value, depth + 1)
                if found is not None:
                    return found
            return None
        if kind == "CompoundLiteral":
            for item in e["elements"]:
                value = item["value"] if item.get("type") == "DesignatedInitializer" else item
                found = self.constant_culprit(value, depth + 1)
                if found is not None:
                    return found
            return None
        if kind == "UnaryExpression" and e.get("operator") == "__extension__":
            return self.constant_culprit(e["operand"], depth + 1)
        return e if self.constant_kind(e) is False else None

    def static_object(self, target):
        data = self.nodes[target]
        if data.get("kind") == "Func":
            return True
        if data.get("kind") != "Var":
            return None
        if data.get("role") == "global":
            return True
        if data.get("role") == "local":
            return data.get("storage") in ("static", "extern")
        return False

    def address_kind(self, e, depth=0):
        """The operand of `&` (or an array that decays): "addr" if it designates an object of static storage
        duration (or a function), False if an automatic one, None if not known."""
        kind = e.get("type")
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is None:
                return None
            static = self.static_object(target)
            return "addr" if static else static
        if kind == "MemberExpression":
            if e["operator"] == ".":
                return self.address_kind(e["base"], depth + 1)
            return self.constant_kind(e["base"], depth + 1)
        if kind == "SubscriptExpression":
            for base, index in ((e["base"], e["index"]), (e["index"], e["base"])):
                bt = self.expr_ft(base)
                if bt is not None and bt[0] == "a":
                    inner = self.address_kind(base, depth + 1)
                    other = self.constant_kind(index, depth + 1)
                    return False if inner is False or other is False else inner if other else None
                if bt is not None and bt[0] == "p":
                    inner = self.constant_kind(base, depth + 1)
                    other = self.constant_kind(index, depth + 1)
                    return False if inner is False or other is False else None
            return None
        if kind == "UnaryExpression" and e.get("operator") == "*":
            return self.constant_kind(e["operand"], depth + 1)
        if kind in ("StringLiteral", "CompoundLiteral"):
            return "addr" if self.fn is None or kind == "StringLiteral" else None
        return None

    def constant_kind(self, e, depth=0):
        """"arith" / "addr" for a constant expression, False for one Clang cannot evaluate, None if not known."""
        if not isinstance(e, dict) or depth > 200:
            return None
        kind = e.get("type")
        if kind in ("NumericLiteral", "CharacterLiteral"):
            return "arith"
        if kind == "StringLiteral":
            return "addr"
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is None:
                return None
            data = self.nodes[target]
            if data.get("role") == "enumerator":
                return "arith"
            t = self.var_ft.get(target)
            if data.get("kind") == "Func" or (t is not None and t[0] in ("a", "f")):
                return self.address_kind(e, depth + 1)
            if data.get("kind") != "Var" or t is None:
                return None
            if "const" in quals_of(t) and "volatile" not in quals_of(t):
                return None
            return False
        if kind == "UnaryExpression":
            op = e["operator"]
            if op in ("sizeof", "_Alignof", "__alignof__"):
                return "arith"
            if op == "&":
                return self.address_kind(e["operand"], depth + 1)
            if op == "__extension__":
                return self.constant_kind(e["operand"], depth + 1)
            if op in ("++", "--"):
                return False
            inner = self.constant_kind(e["operand"], depth + 1)
            if inner is False:
                return False
            if op == "*":
                return None
            return "arith" if inner == "arith" else None
        if kind == "BinaryExpression":
            op = e["operator"]
            left = self.constant_kind(e["left"], depth + 1)
            if op in ("&&", "||") and left == "arith":
                value = self.constant(e["left"])
                if isinstance(value, int) and bool(value) == (op == "||"):
                    return "arith"
            right = self.constant_kind(e["right"], depth + 1)
            if left is False or right is False:
                return False
            if op in ("/", "%") and left == "arith" and right == "arith" and self.is_integer(self.value_ft(e["right"])) \
                    and self.constant(e["right"]) == 0:
                return False
            if left == "arith" and right == "arith":
                return "arith"
            if op in ("+", "-") and "addr" in (left, right) and "arith" in (left, right):
                return "addr"
            return None
        if kind == "ConditionalExpression":
            test = self.constant_kind(e["test"], depth + 1)
            if test is False:
                return False
            value = self.constant(e["test"])
            if isinstance(value, int) and e.get("consequent") is not None:
                return self.constant_kind(e["consequent"] if value else e["alternate"], depth + 1)
            return None
        if kind == "CommaExpression":
            parts = [self.constant_kind(e["left"], depth + 1), self.constant_kind(e["right"], depth + 1)]
            return False if False in parts else parts[1] if parts[0] else None
        if kind == "CastExpression":
            inner = self.constant_kind(e["operand"], depth + 1)
            if inner is False:
                return False
            target = self.type_name_ft(e["target"])
            if inner == "addr" and self.is_integer(target):
                name = self.integer_name(target)
                bits = self.int_bits(name) if name else None
                return False if bits is not None and bits < (self.int_bits("long") or 64) else                     "addr" if bits is not None else None
            if inner == "arith" and self.is_pointer(target):
                return "addr"
            return inner if inner == "addr" or self.is_arithmetic(target) else None
        if kind in ("CallExpression",):
            callee = e.get("callee") or {}
            if callee.get("type") == "Identifier" and callee.get("name", "").startswith("__builtin"):
                return None
            return False
        if kind in ("AssignmentExpression", "GNUStatementExpression"):
            return False
        if kind in ("MemberExpression", "SubscriptExpression"):
            t = self.expr_ft(e)
            if t is not None and t[0] in ("a", "f"):
                return self.address_kind(e, depth + 1)
            inner = self.address_kind(e, depth + 1)
            if inner is False:
                return False
            return None
        if kind == "BuiltinExpression":
            return "arith" if e.get("name") in ("__builtin_offsetof", "offsetof") else None
        return None

    def check_constant_initializer(self, init):
        """An object of static storage duration is initialized with constant expressions (C17 6.7.9p4): Clang's
        "initializer element is not a compile-time constant", at the part that is not."""
        self.about(init)
        if not self.check_on or init is None:
            return
        culprit = self.constant_culprit(init)
        if culprit is not None:
            self.type_reject(self.expression_place(culprit), "initializer element is not a compile-time constant")

    # -- case values (GNU folding of a const object) -------------------------------------------------------------
    def folded_case_value(self, e, value):
        """The value Clang folds a case label to in GNU mode when it reads a const object (not an integer constant
        expression: an extension), for the duplicate check; ``value`` otherwise."""
        if value is not None or self.strict or e is None or e.get("type") != "Identifier":
            return value
        target = self.lookup(e["name"])
        init = self.const_init.get(target)
        if init is None:
            return value
        folded = self.constant(init)
        return folded if isinstance(folded, int) else value

    # -- constant arguments of builtins (Clang's CheckBuiltinFunctionCall, c_builtin_args.py) ---------------------
    _GENERIC_CHECKS = {"__builtin_prefetch": [("range", 1, 0, 1), ("range", 2, 0, 3)],
                       "__builtin_object_size": [("range", 1, 0, 3)],
                       "__builtin_dynamic_object_size": [("range", 1, 0, 3)],
                       "__builtin_return_address": [("range", 0, 0, 0xFFFF)],
                       "__builtin_frame_address": [("range", 0, 0, 0xFFFF)],
                       "__builtin_alloca_with_align": [("alloca_align", 1)],
                       "__builtin_alloca_with_align_uninitialized": [("alloca_align", 1)],
                       "__builtin_assume_aligned": [("constant", 1), ("power2_alignment", 1)]}

    @staticmethod
    def builtin_target():
        import os
        target = (os.environ.get("ORION_CLANG_TARGET") or "x86_64").lower()
        return "aarch64" if target.startswith(("aarch64", "arm64")) else "arm" if target.startswith(
            ("arm", "thumb")) else "x86"

    @staticmethod
    def neon_lanes(tv, shift, force_quad):
        """Clang's RFT: the highest lane (or shift) of a NEON type code."""
        quad = True if force_quad else bool(tv & 0x20)
        element = tv & 0xF
        if element in (0, 4):
            return 7 if shift else (8 << quad) - 1
        if element in (1, 5):
            return 15 if shift else (4 << quad) - 1
        if element == 2:
            return 31 if shift else (2 << quad) - 1
        if element in (3, 6):
            return 63 if shift else (1 << quad) - 1
        if element == 7:
            return 127 if shift else (1 << quad) - 1
        return {8: (4 << quad) - 1, 9: (2 << quad) - 1, 10: (1 << quad) - 1, 11: (4 << quad) - 1}.get(element)

    @staticmethod
    def shifted_byte(value):
        if value < 0:
            return False
        while value >= 0x100:
            if value & 0xFF:
                return False
            value >>= 8
        return True

    def check_builtin_arguments(self, e):
        """The arguments of a builtin that Clang checks (constant, range, multiple, power of 2, NEON type code,
        rounding mode, gather scale, AMX tiles, alignment …), at the call; the tables are Clang 18's
        (c_builtin_args.py) for the target of ``ORION_CLANG_TARGET`` (x86-64 by default)."""
        self.about(e)
        callee = e.get("callee") or {}
        if not self.check_on or callee.get("type") != "Identifier":
            return
        name = callee["name"]
        if not name.startswith("__") and not name.startswith("_"):
            return
        found = self.lookup(name)
        if found is not None and not self.nodes[found].get("builtin"):
            return
        from . import c_builtin_args as tables
        target = self.builtin_target()
        ice = tables.GENERIC_ICE.get(name) or {"x86": tables.X86_ICE, "arm": tables.ARM_ICE,
                                               "aarch64": tables.AARCH64_ICE}[target].get(name) or ()
        checks = list(self._GENERIC_CHECKS.get(name, ())) + list(
            {"x86": tables.X86_CHECKS, "arm": tables.ARM_CHECKS, "aarch64": tables.AARCH64_CHECKS}[target].get(name, ()))
        family = {"x86": tables.X86_ARITY, "arm": tables.ARM_ARITY, "aarch64": tables.AARCH64_ARITY}[target]
        prototype = tables.GENERIC_ARITY.get(name) or family.get(name)
        at = self.start_of(e)
        arguments = e["arguments"]
        if prototype is not None:
            # (the builtin's prototype, from its type string: Clang checks the call like any other)
            count, variadic = prototype
            if len(arguments) < count:
                end = self.end_of(e)
                self.type_reject(end - 1 if end is not None and self.source[end - 1] == ")" else None,
                                 f"too few arguments to function call, expected {'at least ' if variadic else ''}"
                                 f"{count}, have {len(arguments)}")
                return
            if len(arguments) > count and not variadic:
                self.type_reject(self.argument_start(arguments[count], self.op_after(e["callee"], "(")),
                                 f"too many arguments to function call, expected {count}, have {len(arguments)}")
                return
        if not ice and not checks:
            return

        def constant(index):
            """The value of argument ``index``: an int, None (not known), or False after reporting it."""
            if index >= len(arguments):
                return None
            if self.ice_problem(arguments[index]) == "error":
                self.type_reject(at, f"argument to '{name}' must be a constant integer")
                return False
            value = self.constant(arguments[index])
            return value if isinstance(value, int) else None

        for index in ice:
            if constant(index) is False:
                return
        type_code = 0
        for check in checks:
            kind = check[0]
            if kind == "x86_32_only":
                self.type_reject(at, "this builtin is only available on 32-bit targets")
                return
            if kind == "distinct":
                values = [constant(i) for i in check[1]]
                if False in values:
                    return
                known = [v for v in values if isinstance(v, int)]
                if len(known) != len(set(known)):
                    self.type_reject(at, "tile arguments must refer to different tiles")
                    return
                continue
            if kind == "neon_type":
                if not arguments:
                    continue
                value = constant(len(arguments) - 1)
                if value is False:
                    return
                if value is None:
                    type_code = None
                    continue
                type_code = min(value, 64)
                if type_code > 63 or not (check[1] >> type_code) & 1:
                    self.type_reject(at, "incompatible constant for this __builtin_neon function")
                    return
                continue
            value = constant(check[1])
            if value is False:
                return
            if value is None:
                continue
            if kind in ("range", "warn_range", "neon_range"):
                low, high = check[2], check[3]
                if kind == "neon_range":
                    if isinstance(high, tuple):
                        if type_code is None:
                            continue
                        high = self.neon_lanes(type_code, high[1], high[2])
                        if high is None:
                            continue
                    high = high + low
                if low <= value <= high:
                    continue
                if kind == "warn_range":     # (DiagRuntimeBehavior: not in unevaluated / unreachable code, not
                    loc = self.loc_at(at, at + 1) if at is not None else None     # in a system header)
                    if self.unevaluated or self.dead_depth or (loc is not None
                                                               and getattr(loc, "in_system_header", False)):
                        continue
                self.type_reject(at, f"argument value {value} is outside the valid range [{low}, {high}]")
                return
            message = None
            if kind == "multiple" and value % check[2]:
                message = f"argument should be a multiple of {check[2]}"
            elif kind == "power2" and not (value > 0 and value & (value - 1) == 0):
                message = "argument should be a power of 2"
            elif kind in ("shifted_byte", "shifted_byte_xxff"):
                low_bits = value & ((1 << check[2]) - 1)
                if not self.shifted_byte(low_bits) and not (kind == "shifted_byte_xxff" and 0 < low_bits < 0x10000
                                                            and low_bits & 0xFF == 0xFF):
                    message = "argument should be an 8-bit value shifted by a multiple of 8 bits" + (
                        ", or in the form 0x??FF" if kind == "shifted_byte_xxff" else "")
            elif kind == "set" and value not in check[2]:
                message = check[3]
            elif kind == "rounding":
                if not (value in (4, 8) or (not check[2] and value == 12) or (check[2] and 8 <= value <= 11)):
                    message = "invalid rounding argument"
            elif kind == "scale" and value not in (1, 2, 4, 8):
                message = "scale argument must be 1, 2, 4, or 8"
            elif kind == "cde_coproc":
                self.type_reject(self.written_start(arguments[check[1]]), f"coprocessor {value} must be configured as "
                                                                          f"CDE")
                return
            elif kind == "alloca_align":
                if not (value > 0 and value & (value - 1) == 0):
                    message = "requested alignment is not a power of 2"
                elif value < 8:
                    message = "requested alignment must be 8 or greater"
                elif value > 2147483647:
                    message = "requested alignment must be 2147483647 or smaller"
            elif kind == "power2_alignment" and not (value > 0 and value & (value - 1) == 0):
                message = "requested alignment is not a power of 2"
            if message is not None:
                self.type_reject(at, message)
                return

    # -- SVE types on an AArch64 target without SVE (Clang's checkTypeSupport, the default -march) ---------------
    def sve_type_name(self, ct):
        """The SVE type ``ct`` is (directly, through typedefs), or None (only on an AArch64 target)."""
        if self.builtin_target() != "aarch64":
            return None
        resolved = self.resolve(ct)
        if resolved is None or resolved[1] or not isinstance(resolved[0], str):
            return None
        from orionparser.languages.c.clang_builtins import AARCH64_TYPES
        words = [w for w in resolved[0].split() if w not in ("const", "volatile", "restrict", "_Atomic")]
        return words[0] if len(words) == 1 and words[0] in AARCH64_TYPES else None

    def check_sve_local(self, ct, offset):
        self.about(None)
        name = self.sve_type_name(ct)
        if name is not None and self.check_on:
            self.type_reject(offset, f"SVE vector type '{name}' cannot be used in a target without sve")

    def check_sve_function(self, node, parameter_cts, offset, definition=None):
        """At the end of a definition: a parameter or the result of an SVE type (at the function's name)."""
        self.about(definition)
        if not self.check_on:
            return
        function = self.resolve(self.ctype.get(node))
        returned = (function[0], function[1][1:]) if function is not None and function[1][:1] == ("func",) else None
        for ct in list(parameter_cts) + [returned]:
            name = self.sve_type_name(ct) if ct is not None else None
            if name is not None:
                self.type_reject(offset, f"SVE vector type '{name}' cannot be used in a target without sve")
                return
