"""C declaration specifiers, declarators, initializers and external definitions."""
import re

_SPACE = re.compile(r"\s*")
_ARRAY_HEAD = re.compile(r"(?:\s|\b(?:const|volatile|restrict|static|_Atomic|__restrict|__restrict__|__const"
                         r"|__const__|__volatile|__volatile__)\b)*")
_INT = re.compile(r"(0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9][0-9]*)[uUlL]*")


def _literal_value(e, depth=0):
    """The integer value of an expression made of integer literals and operators (casts to integer types too), or
    None: enough to see a zero array size (`[0]`, `[1 - 1]`); enumerators and sizeof are not looked at."""
    if not isinstance(e, dict) or depth > 50:
        return None
    kind = e.get("type")
    if kind == "NumericLiteral":
        m = _INT.fullmatch(e["raw"])
        if not m:
            return None
        text = m[1]
        if text[:2] in ("0b", "0B"):
            return int(text[2:], 2)
        return int(text, 16) if text[:2] in ("0x", "0X") else int(text, 8) if text.startswith("0") else int(text)
    if kind == "CastExpression":
        return _literal_value(e["operand"], depth + 1)
    if kind == "UnaryExpression" and e.get("prefix") and e["operator"] in ("-", "+", "~", "!"):
        v = _literal_value(e["operand"], depth + 1)
        if v is None:
            return None
        return {"-": -v, "+": v, "~": ~v, "!": int(not v)}[e["operator"]]
    if kind == "BinaryExpression":
        a, b = _literal_value(e["left"], depth + 1), _literal_value(e["right"], depth + 1)
        if a is None or b is None:
            return None
        op = e["operator"]
        try:
            return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
                    "/": lambda: int(a / b), "%": lambda: a - b * int(a / b),
                    "<<": lambda: a << b, ">>": lambda: a >> b, "&": lambda: a & b, "|": lambda: a | b,
                    "^": lambda: a ^ b, "&&": lambda: int(bool(a and b)), "||": lambda: int(bool(a or b)),
                    "==": lambda: int(a == b), "!=": lambda: int(a != b), "<": lambda: int(a < b),
                    ">": lambda: int(a > b), "<=": lambda: int(a <= b), ">=": lambda: int(a >= b)}[op]()
        except (KeyError, ZeroDivisionError, ValueError):
            return None
    if kind == "ConditionalExpression" and e.get("consequent") is not None:
        t = _literal_value(e["test"], depth + 1)
        return None if t is None else _literal_value(e["consequent"] if t else e["alternate"], depth + 1)
    return None


class DeclarationRules:
    def p_translation_unit(self, p):
        """translation_unit : empty
                            | translation_unit external"""
        # An empty translation unit (no declaration at all, or only comments and directives) is accepted, as
        # by Clang 18 (only -pedantic reports "ISO C requires a translation unit to contain at least one
        # declaration"; the strict parse follows -pedantic-errors in analyze_c_unit, spec §12.1)
        if len(p) == 2:
            p[0] = {"type": "TranslationUnit", "declarations": []}
        else:
            p[1]["declarations"].append(p[2])
            p[0] = p[1]

    def p_external(self, p):
        """external : declaration
                    | first_head FUNCTION_OPEN items '}'
                    | old_head old_declarations FUNCTION_OPEN items '}'"""
        self.end_extension(p)
        if len(p) == 2:
            p[0] = p[1]
        else:
            for label, offset in self.goto_targets.items():
                if label not in self.labels:
                    raise self.error(offset, f"undefined label {label.split('@')[0]!r}")
            for label, offset in getattr(self, "local_labels", {}).items():
                if label not in self.labels:      # a `__label__` declared but never defined (Clang rejects it)
                    raise self.error(offset, f"use of undeclared label {label.split('@')[0]!r}")
            self.labels.clear()
            self.goto_targets.clear()
            if getattr(self, "local_labels", None):
                self.local_labels.clear()
            decl = p[1]
            p[0] = {"type": "FunctionDefinition", "specifiers": decl["specifiers"],
                    "declarator": decl["declarators"][0]["declarator"],
                    "body": {"type": "CompoundStatement", "items": p[len(p)-2]}}
            if len(p) == 6:
                p[0]["parameterDeclarations"] = p[2]

    def p_gnu_implicit_external(self, p):
        """external : implicit_head FUNCTION_OPEN items '}'
                    | implicit_old_head old_declarations FUNCTION_OPEN items '}'"""
        self.p_external(p)

    def p_gnu_implicit_head(self, p):
        "implicit_head : declarator"
        # C89 implicit int at file scope: `main() { … }`, `f(a) int a; { … }`, `x, *y = 0;` (GNU mode only;
        # the strict parse stops at the first token already, in tokens_for_parse).
        self.require_gnu(self.lookahead_offset, "implicit int")
        self.declare(p.stack, p[1], False)
        p[0] = {"type": "Declaration", "specifiers": [],
                "declarators": [{"type": "InitDeclarator", "declarator": p[1], "initializer": None}]}

    def p_gnu_implicit_declaration(self, p):
        """external : implicit_declared ';'
           implicit_declared : implicit_head
                             | implicit_head '=' initializer
                             | implicit_declared ',' declarator
                             | implicit_declared ',' declarator '=' initializer"""
        if p.slice[0].type == "external":
            self.end_extension(p)
            p[0] = p[1]
            return
        if p.slice[1].type == "implicit_head":
            p[0] = p[1]
            if len(p) == 4:
                p[0]["declarators"][-1]["initializer"] = p[3]
            return
        self.declare(p.stack, p[3], False)
        p[1]["declarators"].append({"type": "InitDeclarator", "declarator": p[3],
                                    "initializer": p[5] if len(p) == 6 else None})
        p[0] = p[1]

    def p_gnu_implicit_old_head(self, p):
        "implicit_old_head : implicit_head"
        constructor = self.definition_declarator(p[1], self.lookahead_offset)
        if not constructor["parameters"] or constructor["parameters"][0]["type"] != "Identifier":
            raise self.error(self.lookahead_offset, "expected ';', '=' or a function body after an implicit-int "
                                                    "declarator (parameter declarations need an identifier list)")
        self.p_old_head(p)

    def p_old_head(self, p):
        "old_head : first_head"
        p[0] = p[1]
        constructor = self.definition_declarator(p[1], self.lookahead_offset)
        parameters = constructor["parameters"]
        if not parameters or parameters[0]["type"] != "Identifier":
            raise self.error(self.lookahead_offset, "parameter declaration list requires an identifier-list declarator")
        p.slice[0].scope = self.prototype_openings[id(constructor)].scope.copy()

    def storage_classes(self, specifiers):
        return [spec for spec in specifiers if isinstance(spec, str) and self.keywords.get(spec) in {"STORAGE", "STATIC"}]

    def check_parameter_storage(self, specifiers, offset):
        if self.storage_classes(specifiers) not in ([], ["register"]):
            raise self.error(offset, "invalid parameter storage class")

    def check_identifier_declarations(self, parameters, declarations, offset):
        pending = {param["name"] for param in parameters}
        for decl in declarations:
            if not decl.get("declarators"):
                raise self.error(offset, "expected a named parameter declaration")
            self.check_parameter_storage(decl["specifiers"], offset)
            for item in decl["declarators"]:
                self.allow_parameter_array(item["declarator"])
                name = self.declarator_name(item["declarator"])
                if name not in pending or item["initializer"] is not None:
                    raise self.error(offset, f"invalid declaration of parameter {name!r}")
                pending.remove(name)
        if pending and not getattr(self, "gnu_extensions", False):   # GNU / C89: the rest are int
            raise self.error(offset, "missing parameter declaration for " + ", ".join(sorted(pending)))

    def p_old_declarations(self, p):
        """old_declarations : declaration
                            | old_declarations declaration"""
        if len(p) == 2:
            p[0] = [p[1]]
        else:
            p[1].append(p[2])
            p[0] = p[1]

    def p_specifiers(self, p):
        """specifiers : builtin_specs
                      | named_specs
           builtin_specs : type_specifier
                         | modifiers type_specifier
                         | builtin_specs type_specifier
                         | builtin_specs modifier
           named_specs : TYPEDEF_NAME
                       | modifiers TYPEDEF_NAME
                       | named_specs modifier
           modifiers : modifier
                     | modifiers modifier"""
        p.set_lexpos(0, p.lexpos(1))
        if p.slice[0].type == "specifiers":
            storage = self.storage_classes(p[1])
            if len(storage) > 1 and sorted(storage) not in (["_Thread_local", "extern"], ["_Thread_local", "static"]):
                raise self.error(p.lexpos(1), "incompatible storage-class specifiers")
            p[0] = p[1]
            return
        last = p.slice[-1]
        value = {"type": "TypedefName", "name": last.value} if last.type == "TYPEDEF_NAME" else last.value
        if last.type == "TYPEDEF_NAME":        # where the name stands (an unknown type name is reported there)
            self.positions[id(value)] = (last.lexpos, last.lexpos + len(getattr(last, "spelling", None) or last.value))
            self.alive.append(value)
        p[0] = [] if len(p) == 2 else p[1]
        p[0].append(value)

    def p_gnu_implicit_specifiers(self, p):
        "specifiers : modifiers"
        # C89 implicit int after a storage class or qualifier: `static x;`, `const y = 1;` (GNU mode only).
        p.set_lexpos(0, p.lexpos(1))
        if not getattr(self, "gnu_extensions", False):
            self.unexpected(self.lookahead_offset)   # where the strict parse always stopped
        if len(self.storage_classes(p[1])) > 1:
            raise self.error(p.lexpos(1), "incompatible storage-class specifiers")
        p[0] = p[1]

    def p_type_specifier(self, p):
        """type_specifier : TYPE
                          | aggregate
                          | enumeration
                          | atomic_type"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = p[1]

    def p_aggregate_keyword(self, p):
        """aggregate_keyword : STRUCT
                             | UNION"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = p[1]

    def p_aggregate(self, p):
        """aggregate : aggregate_keyword TAG_NAME
                     | aggregate_keyword '{' members '}'
                     | aggregate_keyword TAG_NAME '{' members '}'"""
        p.set_lexpos(0, p.lexpos(1))
        tagged = p.slice[2].type == "TAG_NAME"
        p[0] = {"type": "StructSpecifier" if p[1] == "struct" else "UnionSpecifier",
                "tag": p[2] if tagged else None, "members": p[len(p)-2] if len(p) > 3 else None}
        if len(p) > 3:
            self.aggregate_offsets[id(p[0])] = p.lexpos(1)

    def p_gnu_empty_aggregate(self, p):
        """aggregate : aggregate_keyword '{' '}'
                     | aggregate_keyword TAG_NAME '{' '}'"""
        p.set_lexpos(0, p.lexpos(1))
        self.require_gnu(p.lexpos(1), "empty struct or union")      # (Clang: at the keyword)
        tagged = p.slice[2].type == "TAG_NAME"
        p[0] = {"type": "StructSpecifier" if p[1] == "struct" else "UnionSpecifier",
                "tag": p[2] if tagged else None, "members": []}

    def p_gnu_empty_initializer(self, p):
        "initializer : '{' '}'"
        self.require_gnu(p.lexpos(1), "empty initializer")
        p[0] = {"type": "InitializerList", "elements": []}

    def p_members(self, p):
        """members : member_declaration
                   | members member_declaration"""
        if len(p) == 2:
            p[0] = [p[1]]
        else:
            p[1].append(p[2])
            p[0] = p[1]

    def p_member_declaration(self, p):
        """member_declaration : specifiers member_list ';'
                              | specifiers ';'
                              | static_assertion"""
        self.end_extension(p)
        if len(p) == 2:
            p[0] = p[1]
        else:
            self.check_type_specifiers(p)
            if len(p) == 3 and not any(
                isinstance(spec, dict) and spec["type"] in {"StructSpecifier", "UnionSpecifier"} and spec["tag"] is None
                for spec in p[1]
            ):
                raise self.error(p.lexpos(2), "expected a member declarator")
            p[0] = {"type": "MemberDeclaration", "specifiers": p[1], "members": p[2] if len(p) == 4 else []}

    def p_field(self, p):
        """field : declarator
                 | declarator ':' conditional
                 | ':' conditional"""
        p[0] = {"type": "Field", "declarator": p[1] if p.slice[1].type == "declarator" else None,
                "width": p[len(p)-1] if len(p) > 2 else None}

    def p_enumeration(self, p):
        """enumeration : ENUM TAG_NAME
                       | ENUM '{' enumerators '}'
                       | ENUM '{' enumerators ',' '}'
                       | ENUM TAG_NAME '{' enumerators '}'
                       | ENUM TAG_NAME '{' enumerators ',' '}'"""
        p.set_lexpos(0, p.lexpos(1))
        tagged = p.slice[2].type == "TAG_NAME"
        p[0] = {"type": "EnumSpecifier", "tag": p[2] if tagged else None,
                "enumerators": p[4 if tagged else 3] if len(p) > 3 else None}
        if p.slice[-2].type == ",":
            p[0]["trailingComma"] = True

    def p_enumerator(self, p):
        """enumerator : ENUM_NAME
                      | ENUM_NAME '=' conditional"""
        name = {"type": "Identifier", "name": p[1]}
        self.declare(p.stack, name, False)
        p[0] = {"type": "Enumerator", "name": p[1], "value": p[3] if len(p) == 4 else None}

    def p_static_assertion(self, p):
        "static_assertion : _STATIC_ASSERT '(' conditional ',' string_literal ')' ';'"
        p[0] = {"type": "StaticAssertion", "test": p[3], "message": p[5]}
        self.static_assert_offsets[id(p[0])] = p.lexpos(1)

    def p_atomic_type(self, p):
        "atomic_type : _ATOMIC '(' type_name ')'"
        p.set_lexpos(0, p.lexpos(1))
        p[0] = {"type": "AtomicType", "target": p[3]}

    def p_alignment(self, p):
        """alignment : _ALIGNAS '(' type_name ')'
                     | _ALIGNAS '(' conditional ')'"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = {"type": "AlignmentSpecifier", "operand": p[3]}

    def p_modifier(self, p):
        """modifier : STORAGE
                    | QUALIFIER
                    | FUNCTION_SPEC
                    | STATIC
                    | alignment"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = p[1]

    @staticmethod
    def declarator_name(node):
        while node and node["type"] != "Identifier":
            node = node["declarator"]
        return node["name"] if node else None

    def plain_void(self, specifiers, stack):
        if len(specifiers) != 1:
            return False
        spec = specifiers[0]
        return spec == "void" or (isinstance(spec, dict) and spec["type"] == "TypedefName"
                                  and self.name_binding(spec["name"], stack) == "void")

    def declare(self, stack, declarator, binding):
        scope = next((sym.scope for sym in reversed(stack) if hasattr(sym, "scope")), self.file_scope)
        name = self.declarator_name(declarator)
        if name is not None:
            scope[name] = binding

    def p_declarator(self, p):
        """declarator : direct
                      | '*' qualifiers declarator"""
        p[0] = p[1] if len(p) == 2 else {"type": "PointerDeclarator", "qualifiers": p[2], "declarator": p[3]}

    def p_qualifiers(self, p):
        """qualifiers : empty
                      | qualifier_list"""
        p[0] = p[1] or []

    def p_qualifier_list(self, p):
        """qualifier_list : QUALIFIER
                          | qualifier_list QUALIFIER"""
        if len(p) == 2:
            p[0] = [p[1]]
        else:
            p[1].append(p[2])
            p[0] = p[1]

    def p_array_suffix(self, p):
        """array_suffix : '[' qualifiers optional_assignment ']'
                        | '[' qualifiers '*' ']'
                        | '[' STATIC qualifiers assignment ']'
                        | '[' qualifier_list STATIC assignment ']'"""
        static = len(p) == 6
        star = p.slice[3].type == "*"
        quals = p[3] if p.slice[2].type == "STATIC" else p[2]
        p[0] = {"type": "ArrayDeclarator", "qualifiers": quals, "size": None if star else p[len(p)-2],
                "static": static, "star": star}
        self.name_slots[id(p[0])] = p.lexpos(1)        # where a name would stand if it has none: the `[`
        size = p[0]["size"]
        if size is not None and _literal_value(size) == 0:
            # a zero-length array (GNU; Clang -pedantic-errors: "zero size arrays are an extension", at the size)
            self.require_gnu(_ARRAY_HEAD.match(self.source, p.lexpos(1) + 1).end(), "zero size array")

        if static or quals:
            self.parameter_arrays[id(p[0])] = p.lexpos(1)
        if star:
            p.set_lexpos(0, p.lexpos(3))
            opening = next((symbol for symbol in reversed(p.stack) if symbol.type == "PARAM_OPEN"), None)
            if opening is None:
                raise self.error(p.lexpos(3), "[*] requires function prototype scope")
            opening.star_offset = p.lexpos(3)

    def allow_parameter_array(self, node):
        while node and node["type"] != "Identifier":
            child = node["declarator"]
            if node["type"] == "ArrayDeclarator" and (child is None or child["type"] == "Identifier"):
                self.parameter_arrays.pop(id(node), None)
            node = child

    def p_direct(self, p):
        """direct : DECL_NAME
                  | '(' declarator ')'
                  | direct array_suffix
                  | direct PARAM_OPEN parameters_opt ')'
                  | direct PARAM_OPEN identifiers ')'"""
        if len(p) == 2:
            p[0] = {"type": "Identifier", "name": p[1]}
        elif len(p) == 3:
            p[0] = p[2]
            p[0]["declarator"] = p[1]
        elif p.slice[1].type == "(":
            p[0] = p[2]
        else:
            p[0] = {"type": "FunctionDeclarator", "declarator": p[1], "parameters": p[3]}
            self.prototype_openings[id(p[0])] = p.slice[2]
            if p.slice[3].type == "identifiers":
                self.identifier_lists[id(p[0])] = p.lexpos(2)

    def p_abstract_declarator(self, p):
        """abstract_declarator : abstract_direct
                               | '*' qualifiers
                               | '*' qualifiers abstract_declarator"""
        if len(p) == 2:
            p[0] = p[1]
        else:
            p[0] = {"type": "PointerDeclarator", "qualifiers": p[2], "declarator": p[3] if len(p) == 4 else None}
            if len(p) == 3:          # where a name would stand: the token after the pointer (Clang's place)
                self.name_slots[id(p[0])] = self.lookahead_offset

    def p_abstract_direct(self, p):
        """abstract_direct : '(' abstract_declarator ')'
                           | array_suffix
                           | abstract_direct array_suffix
                           | PARAM_OPEN parameters_opt ')'
                           | abstract_direct PARAM_OPEN parameters_opt ')'"""
        if p.slice[1].type == "(":
            p[0] = p[2]
        elif p.slice[-1].type == "array_suffix":
            p[0] = p[len(p)-1]
            if p[0]["star"] and p[0]["qualifiers"]:
                raise self.error(p.lexpos(len(p)-1), "qualified [*] requires a named array declarator")
            p[0]["declarator"] = p[1] if len(p) == 3 else None
        else:
            p[0] = {"type": "FunctionDeclarator", "declarator": p[1] if len(p) == 5 else None, "parameters": p[len(p)-2]}
            if len(p) == 4:          # where a name would stand (Clang): the token after the `(`
                self.name_slots[id(p[0])] = _SPACE.match(self.source, p.lexpos(1) + 1).end()

    def check_type_specifiers(self, p):
        for specifier in p[1]:
            if isinstance(specifier, str) and self.keywords.get(specifier) in {"STORAGE", "STATIC", "FUNCTION_SPEC"}:
                raise self.error(p.lexpos(1), "storage class or function specifier in type name or member")

    def p_type_name(self, p):
        """type_name : specifiers
                     | specifiers abstract_declarator"""
        self.check_type_specifiers(p)
        p[0] = {"type": "TypeName", "specifiers": p[1], "declarator": p[2] if len(p) == 3 else None}

    def p_identifiers(self, p):
        """identifiers : DECL_NAME
                       | identifiers ',' DECL_NAME"""
        name = {"type": "Identifier", "name": p[len(p)-1]}
        scope = next(sym.scope for sym in reversed(p.stack) if sym.type == "PARAM_OPEN")
        if name["name"] in scope:
            raise self.error(p.lexpos(len(p)-1), "duplicate identifier-list parameter")
        if self.is_typedef(name["name"], p.stack):
            raise self.error(p.lexpos(len(p)-1), "typedef name in identifier list")
        scope[name["name"]] = False
        if len(p) == 2:
            p[0] = [name]
        else:
            p[1].append(name)
            p[0] = p[1]

    def p_parameters_opt(self, p):
        """parameters_opt : empty
                          | parameters
                          | parameters ',' ELLIPSIS"""
        p[0] = p[1] or []
        if len(p) == 4:
            p[0].append({"type": "Ellipsis"})

    def p_list(self, p):
        """parameters : parameter
                      | parameters ',' parameter
           member_list : field
                       | member_list ',' field
           enumerators : enumerator
                       | enumerators ',' enumerator
           arguments : assignment
                     | arguments ',' assignment
           initializers : initializer_item
                        | initializers ',' initializer_item
           associations : association
                        | associations ',' association"""
        if p.slice[0].type == "associations":
            previous_default = len(p) == 4 and p.slice[1].has_default
            is_default = p[len(p)-1]["target"] is None
            if previous_default and is_default:
                raise self.error(p.lexpos(3), "duplicate default generic association")
            p.slice[0].has_default = previous_default or is_default
        if len(p) == 2:
            p[0] = [p[1]]
        else:
            p[1].append(p[3])
            p[0] = p[1]

    def p_parameter(self, p):
        """parameter : specifiers
                     | specifiers declarator
                     | specifiers abstract_declarator"""
        self.end_extension(p)
        self.check_parameter_storage(p[1], p.lexpos(1))
        declarator = p[2] if len(p) == 3 else None
        self.allow_parameter_array(declarator)
        if len(p) == 3 and p.slice[2].type == "declarator":
            self.declare(p.stack, declarator, False)
        p[0] = {"type": "Parameter", "specifiers": p[1], "declarator": declarator}
        if self.declarator_name(declarator) is None:
            # where the name would stand (Clang: "omitting the parameter name" there): the token after the
            # specifiers, or the innermost empty place of the abstract declarator (`(*)` → the `)`, `[3]` → `[`)
            node = declarator
            while node is not None and node.get("declarator") is not None:
                node = node["declarator"]
            self.parameter_offsets[id(p[0])] = self.name_slots.get(id(node), p.lexpos(1)) if node is not None \
                else self.lookahead_offset
        if declarator is None and self.plain_void(p[1], p.stack):
            self.void_parameters.add(id(p[0]))

    def p_declaration(self, p):
        """declaration : declared_list ';'
                       | specifiers ';'
                       | static_assertion"""
        if p.slice[1].type != "specifiers":
            self.end_extension(p)
            p[0] = p[1]
            return
        if not self.declares_tag_or_enumerators(p[1]) and not getattr(self, "gnu_extensions", False)                 and not self.pedantic_silenced(p.lexpos(1)):
            # GNU mode: `static T;` (T a typedef) declares nothing; GCC and Clang only warn (Clang
            # -pedantic-errors: "declaration does not declare anything" at the first specifier)
            raise self.error(p.lexpos(1), "declaration requires a declarator, tag or enumerators")
        self.end_extension(p)
        p[0] = {"type": "Declaration", "specifiers": p[1], "declarators": []}

    @staticmethod
    def declares_tag_or_enumerators(specifiers):
        pending = list(specifiers)
        while pending:
            item = pending.pop()
            if isinstance(item, list):
                pending.extend(item)
            elif isinstance(item, dict):
                if item.get("tag") or item.get("enumerators"):
                    return True
                pending.extend(item.values())
        return False

    def p_declaration_head(self, p):
        """first_head : specifiers declarator
           next_head : declared_list ',' declarator"""
        decl = ({"type": "Declaration", "specifiers": p[1], "declarators": []}
                if len(p) == 3 else p[1])
        declarator = p[len(p)-1]
        binding = "typedef" in decl["specifiers"]
        if binding:
            if len(p) == 3:
                specs = [spec for spec in decl["specifiers"] if spec != "typedef"]
                if self.plain_void(specs, p.stack):
                    self.void_declarations.add(id(decl))
            if id(decl) in self.void_declarations and declarator["type"] == "Identifier":
                binding = "void"
        self.declare(p.stack, declarator, binding)
        decl["declarators"].append({"type": "InitDeclarator", "declarator": declarator, "initializer": None})
        p[0] = decl
        attribute_end = getattr(self, "attribute_label", None)
        if attribute_end is not None:
            # `int x __attribute__((used)) __asm__("y");`: Clang takes attributes before an asm label only after
            # the declarator of a function (`int f(void) __attribute__((nothrow)) __asm__("g");`)
            self.attribute_label = None
            node, constructor = declarator, None
            while node is not None and node.get("type") != "Identifier":
                constructor, node = node, node.get("declarator")
            if constructor is None or constructor.get("type") != "FunctionDeclarator":
                raise self.error(attribute_end, "expected ';' after top level declarator")

    def p_declared_list(self, p):
        """declared_list : first_head
                         | first_head '=' initializer
                         | next_head
                         | next_head '=' initializer"""
        p[0] = p[1]
        if len(p) == 4:
            p[0]["declarators"][-1]["initializer"] = p[3]

    def p_initializer_item(self, p):
        """initializer_item : initializer
                            | designators '=' initializer"""
        p[0] = p[1] if len(p) == 2 else {"type": "DesignatedInitializer", "designators": p[1], "value": p[3]}

    def p_designators(self, p):
        """designators : designator
                       | designators designator"""
        if len(p) == 2:
            p[0] = [p[1]]
        else:
            p[1].append(p[2])
            p[0] = p[1]

    def p_designator(self, p):
        """designator : '[' conditional ']'
                      | '.' MEMBER_NAME"""
        p[0] = {"type": "IndexDesignator", "index": p[2]} if len(p) == 4 else {"type": "FieldDesignator", "name": p[2]}

    def p_gnu_range_designator(self, p):
        "designator : '[' conditional ELLIPSIS conditional ']'"
        self.require_gnu(p.lexpos(3), "range designator")
        p[0] = {"type": "IndexDesignator", "index": p[2], "last": p[4]}

    def p_initializer(self, p):
        """initializer : assignment
                       | '{' initializers '}'
                       | '{' initializers ',' '}'"""
        p[0] = p[1] if len(p) == 2 else {"type": "InitializerList", "elements": p[2]}
