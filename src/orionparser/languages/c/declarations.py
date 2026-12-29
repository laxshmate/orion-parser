"""C declaration specifiers, declarators, initializers and external definitions."""
import re

from orionparser.languages.c_family import CParseError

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
        # (only a cast to an integer type keeps an integer: `(void)0` is not a zero length)
        target = e.get("target") or {}
        words = target.get("specifiers") or []
        if target.get("declarator") is not None or not words or not all(
                isinstance(w, str) and w in ("int", "char", "short", "long", "signed", "unsigned", "_Bool",
                                             "const", "volatile") for w in words):
            return None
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


class _Pending:
    """A name of a K&R identifier list before its declaration (`f(a, n) int a[n]; int n;`: Clang does not see the
    parameter `n` in `a[n]` — it is declared by `int n;` after it); falsy like an ordinary name."""
    __slots__ = ()

    def __bool__(self):
        return False

    def __repr__(self):
        return "KR_PENDING"


KR_PENDING = _Pending()
NO_SPECIFIERS = "(no declaration specifiers)"     # (pipeline.implicit_specifiers)
IDENTIFIER_LIST_IN_DECLARATION = "a parameter list without types is only allowed in a function definition"

_STORAGE_CLASSES = frozenset({"typedef", "extern", "static", "auto", "register", "_Thread_local"})
_WIDTHS = {"short": "short", "long": "long"}
_SIGNS = {"signed", "unsigned"}
_SIGNABLE = {"int", "char", "__int128"}
_COMPLEXABLE = {"float", "double", "_Float128", "__float128", "_Float16"}


def _spec_state(previous=None):
    """Clang's DeclSpec type-specifier fields: width / sign / complex / type, each (name, offset) or None, and the
    other specifiers (storage classes, qualifiers, function specifiers, alignment) with their offsets."""
    if previous is None:
        return {"width": None, "sign": None, "complex": None, "type": None, "mods": []}
    return {**previous, "mods": list(previous["mods"])}


# Type specifiers of types a target may not have (Clang's err_type_unsupported: `__int128` on 32-bit ARM, `__float128`
# on ARM and AArch64): the parser records where they are written (positions[("type_keyword", id(specifiers))]).
_DEFINITION_FOLLOWS = frozenset({"FUNCTION_OPEN", "{", "TYPE", "TYPEDEF_NAME", "STORAGE", "STATIC", "QUALIFIER",
                                 "FUNCTION_SPEC", "STRUCT", "UNION", "ENUM", "_ALIGNAS", "_ATOMIC", "GNU_TYPEOF",
                                 "_STATIC_ASSERT"})        # (what may follow the declarator of a K&R definition)
TARGET_TYPE_KEYWORDS = frozenset({"__int128", "__float128", "__bf16"})


def completion_of(p):
    """pipeline.completion after the production ``p`` (its last token is read)."""
    from .pipeline import completion
    return completion(p.parser, p.parser.statestack)


def _shown(name):
    """The name Clang's diagnostics give a type specifier (`__fp16` is `half` there)."""
    return "half" if name == "__fp16" else name


def _type_spec_name(spec):
    if isinstance(spec, str):
        return spec
    kind = spec.get("type")
    return {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum",
            "AtomicType": "_Atomic", "GNUTypeof": "typeof", "TypedefName": "type-name"}.get(kind, "type-name")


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
        self.knr_function = None
        if len(p) == 2:
            p[0] = p[1]
        else:
            for label, offset in self.goto_targets.items():
                if label not in self.labels:
                    self.function_end_error(p, offset, f"use of undeclared label {label.split('@')[0]!r}")
            for label, offset in getattr(self, "local_labels", {}).items():
                if label not in self.labels:      # a `__label__` declared but never defined (Clang rejects it)
                    self.function_end_error(p, offset, f"use of undeclared label {label.split('@')[0]!r}")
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

    def function_end_error(self, p, offset, message):
        """An error Clang makes as the function's scope ends (Sema::ActOnPopScope): what is wrong in its body comes
        first (`goto L; int x[-1];`; audit9 Zg)."""
        if self.tolerant:
            raise self.error(offset, message)
        try:
            self.pedantic_error(offset, message)
        except ValueError as error:
            if not getattr(error, "pending_flush", False):
                error.process_at = p.lexpos(len(p) - 1)
            raise

    def p_gnu_implicit_external(self, p):
        """external : implicit_head FUNCTION_OPEN items '}'
                    | implicit_old_head old_declarations FUNCTION_OPEN items '}'"""
        self.p_external(p)

    def p_gnu_implicit_head(self, p):
        "implicit_head : declarator"
        # C89 implicit int at file scope: `main() { … }`, `f(a) int a; { … }`, `x, *y = 0;` (the lenient GNU
        # mode only; otherwise tokens_for_parse reports it where Clang does, once the declarator is complete).
        if not getattr(self, "implicit_pending", False):
            self.require_gnu(self.lookahead_offset, "implicit int")
        if not self.tolerant and not self.knr_definition_head(p[1], p.stack):
            self.implicit_declarator_error(p.stack)
        self.act_on_declarator(lambda: self.report_prototypes(None), None)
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
        constructor = self.old_style_declarator(p[1])
        if not constructor["parameters"] or constructor["parameters"][0]["type"] != "Identifier":
            self.identifier_list_error()
            # (`f(void) int a; {`: a declaration specifier after a function declarator with a parameter type list -
            # Clang acts on the declarator first (implicit int, at its start), then wants the `;` after it; audit9 Y)
            start = getattr(self, "implicit_start", None)
            if start is not None and not self.implicit_int_allowed(start):
                self.implicit_int(start, self.lookahead_offset)
            raise self.after_previous_error(self.lookahead_offset, "expected ';' after top level declarator")
        self.p_old_head(p)

    def p_old_head(self, p):
        "old_head : first_head"
        p[0] = p[1]
        if not self.tolerant and self.deferred_head and "typedef" in p[1]["specifiers"]:
            raise self.error(self.lookahead_offset, "function definition declared 'typedef'")
        constructor = self.old_style_declarator(p[1])
        parameters = constructor["parameters"]
        if not parameters or parameters[0]["type"] != "Identifier":
            self.identifier_list_error()
            start = getattr(self, "implicit_start", None)
            if start is not None and not self.implicit_int_allowed(start):
                self.implicit_int(start, self.lookahead_offset)     # (`static f(void) int a; {`: as below)
            # Clang: no K&R definition, a missing `;` (at the end of the previous token)
            error = self.after_previous_error(self.lookahead_offset, "expected ';' after top level declarator")
            error.cut, error.completion = self.lookahead_offset, ";"
            raise error
        p.slice[0].scope = self.prototype_openings[id(constructor)].scope.copy()
        # (Clang acts on the function's declarator only after its parameter declarations: until the body, the
        # errors of its own Sema are not reported — error(), source_map's ordering; audit9 Z)
        node = p[1]["declarators"][0]["declarator"]
        while node is not None and node.get("type") != "Identifier":
            node = node.get("declarator")
        self.knr_function = self.name_offsets.get(id(node)) if node is not None else None
        self.knr_first_declaration = self.lookahead_offset
        self.knr_names = {param["name"]: False for param in parameters}
        if self.source.startswith("_Static_assert", self.lookahead_offset) and not self.tolerant:
            raise self.error(self.lookahead_offset, "expected identifier or '('")

    def old_style_declarator(self, head):
        """definition_declarator of a head followed by a declaration specifier."""
        try:
            return self.definition_declarator(head, self.lookahead_offset)
        except ValueError:
            self.identifier_list_error()        # (`int (*f)(a) int a;`)
            raise

    def identifier_list_error(self, declarator=None, definition=False):
        """An identifier list in the declarator just read, which starts no function definition: Clang acts on the
        declarator (err_ident_list_in_fn_declaration, as it makes its type) before it goes on; audit9 Z.
        ``definition``: the list nearest the name is the definition's own (`f(a)(c) int a; {`: `c` is not)."""
        if self.tolerant or not self.identifier_lists or self.knr_function is not None \
                or declarator is None and getattr(self, "collect_pedantic", None) is not None:
            return
        if declarator is not None:
            node, at = declarator, None             # (Clang goes through the chunks from the specifiers' end)
            while node is not None and node.get("type") != "Identifier" and at is None:
                if node.get("type") == "FunctionDeclarator" and node["parameters"] and not (
                        definition and (node.get("declarator") or {}).get("type") == "Identifier"):
                    at = self.identifier_lists.get(id(node))
                    opening = self.prototype_openings[id(node)].lexpos
                node = node.get("declarator")
            if at is None:
                return
            while node is not None and node.get("type") != "Identifier":
                node = node.get("declarator")
            error = self.error(at, IDENTIFIER_LIST_IN_DECLARATION)
            error.acted_from = opening              # (the chunks from there on were acted on)
            if node is not None:                    # (its initializer, storage class … come later)
                error.unacted = getattr(error, "unacted", frozenset()) | {self.name_offsets.get(id(node))}
            raise error
        raise self.error(min(self.identifier_lists.values()), IDENTIFIER_LIST_IN_DECLARATION)

    # -- the parameter declarations of a K&R definition (Clang's Parser::ParseKNRParamDeclarations; audit9 Z) -----
    @staticmethod
    def in_knr_declarations(stack):
        """The symbol at the end of ``stack`` is where a parameter declaration of a K&R definition starts (a
        production's ``p.stack``: what it stands on)."""
        return bool(stack) and stack[-1].type in ("old_head", "implicit_old_head", "old_declarations")

    def knr_error(self, offset, message, unacted=frozenset()):
        """An error of ParseKNRParamDeclarations after which Clang parses on: what it reported before (the Sema of
        the declarators read so far) comes first — source_map's ordering, as for an extension."""
        found = getattr(self, "collect_pedantic", None)
        if found is not None:
            found.append((offset, message))
            return
        error = self.error(offset, message)
        if not getattr(error, "pending_flush", False):
            error.pedantic = True
            error.process_at = max(offset, self.lookahead_offset)
            error.unacted = getattr(error, "unacted", frozenset()) | unacted
            error.cut, error.completion = self.lookahead_offset, self.completion_here()
        raise error

    def knr_specifiers(self, symbol, specifiers, stack):
        """The specifiers of a K&R parameter declaration are read (before its declarator): a storage class other
        than `register` is an error at it and dropped; none may stand without a declarator (p_declaration)."""
        if self.tolerant or not self.in_knr_declarations(stack) or self.source.startswith(";", self.lookahead_offset):
            return
        self.knr_storage(getattr(symbol, "spec_state", None))
        specifiers[:] = [s for s in specifiers if not (isinstance(s, str) and s in _STORAGE_CLASSES)
                         or s == "register"]

    def knr_storage(self, state):
        mods = [(v, o) for v, o in (state or {}).get("mods", ()) if isinstance(v, str)]
        for kind in (_STORAGE_CLASSES - {"register", "_Thread_local"}, {"_Thread_local"}):
            for value, offset in mods:
                if value in kind:
                    self.knr_error(offset, "invalid storage class specifier in function declarator")
                    break

    def knr_declarator(self, name, offset):
        """A declarator of a K&R parameter declaration is read and acted on: it must name a parameter of the
        identifier list that is not declared yet."""
        entry = self.implicit_parameter
        if entry is not None and self.knr_function is not None and not self.tolerant:
            self.implicit_parameter = None          # (ActOnParamDeclarator: before its chunks; spec 12.22.22)
            self.implicit_parameter_error(entry[0], self.lookahead_offset)
        pending = [(at, IDENTIFIER_LIST_IN_DECLARATION) for key, at in self.identifier_lists.items()
                   if self.knr_function is not None and at > self.knr_first_declaration]
        pending += [(at, "array qualifiers and static require an outermost parameter array")
                    for at in self.parameter_arrays.values() if at > self.knr_first_declaration]
        if pending:
            self.knr_error(*min(pending), {("later", offset)})      # (its type: before its attributes)
        chunks = [item for item in self.pending_chunks if item[0] > self.knr_first_declaration]
        if chunks and self.knr_function is not None:
            # (its chunks' errors, `int f(a) char x(void a, int b);`: before the name is looked up; spec 12.22.22)
            chunk, at, message = max(chunks)
            self.knr_error(at, message, {offset, ("later", offset)})
        if name is None:
            return
        if name not in self.knr_names:
            self.knr_error(offset, f"parameter named '{name}' is missing")
        elif self.knr_names[name]:
            # (ActOnParamDeclarator: after its type, before its attributes)
            self.knr_error(offset, f"redefinition of parameter '{name}'", {("later", offset)})
        else:
            self.knr_names[name] = True

    def knr_head(self, declarator, specifiers, stack):
        if self.tolerant or not self.in_knr_declarations(stack):
            return
        if "__auto_type" in specifiers:
            at = self.source.rfind("__auto_type", 0, self.lookahead_offset)
            self.knr_error(at, "'__auto_type' not allowed in K&R-style function parameter")
        self.allow_parameter_array(declarator)
        node = declarator
        while node is not None and node.get("type") != "Identifier":
            node = node.get("declarator")
        self.knr_declarator(node["name"] if node else None, self.name_offsets.get(id(node), self.lookahead_offset))
        if self.source.startswith("=", self.lookahead_offset):
            # (no initializer: ParseKNRParamDeclarations wants a `,` or the `;`)
            error = self.after_previous_error(self.lookahead_offset, "expected ';' at end of declaration")
            if getattr(self, "collect_pedantic", None) is None:
                error.pedantic, error.process_at = True, self.lookahead_offset
                raise error

    def storage_classes(self, specifiers):
        return [spec for spec in specifiers if isinstance(spec, str) and self.keywords.get(spec) in {"STORAGE", "STATIC"}]

    def check_parameter_storage(self, specifiers, offset):
        if not self.tolerant and self.storage_classes(specifiers) == ["_Thread_local"]:
            raise self.error(offset, "'_Thread_local' is only allowed on variable declarations")
        if self.storage_classes(specifiers) not in ([], ["register"]):
            raise self.error(offset, "invalid storage class specifier in function declarator")

    @staticmethod
    def kr_report_order(parameters):
        """The order in which Clang looks for an undeclared K&R parameter: from the last (ActOnFinishKNRParamDeclarations
        walks the identifier list from its end; audit6 R22)."""
        return reversed(parameters)

    def check_identifier_declarations(self, parameters, declarations, offset):
        pending = {param["name"] for param in parameters}
        if not self.tolerant:
            # (the declarations were checked as they were read: knr_specifiers, knr_head, p_declaration)
            pending = {name for name in pending if not (self.knr_function is not None and self.knr_names.get(name))}
            declarations = ()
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
        if pending and not self.implicit_int_allowed(offset):     # C89 (the lenient tier): the rest are int
            # the last one: Clang's ActOnFinishKNRParamDeclarations walks the identifier list from its end
            first = next(param for param in self.kr_report_order(parameters) if param["name"] in pending)
            error = self.error(self.name_offsets.get(id(first), offset),
                               f"parameter '{first['name']}' was not declared, defaults to 'int'; ISO C99 and later "
                               f"do not support implicit int")
            if not self.tolerant and not getattr(error, "pending_flush", False):
                error.pedantic = True           # (after the errors of the declarations: audit9 Z)
                error.process_at = offset
            raise error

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
            storage = set(self.storage_classes(p[1]))
            # (two different storage classes are rejected as they come; `_Thread_local` goes with extern / static)
            if "_Thread_local" in storage and storage - {"_Thread_local", "extern", "static"}:
                raise self.error(p.lexpos(1), "incompatible storage-class specifiers")
            state = getattr(p.slice[1], "spec_state", None)
            if p.slice[1].type == "builtin_specs" and state is not None:
                self.finish_type_specifiers(state)
            p.slice[0].spec_state = state
            p[0] = p[1]
            self.knr_specifiers(p.slice[1], p[0], p.stack)
            self.check_member_specifiers(p.slice[1], self.specifiers_place(p.stack))
            return
        last = p.slice[-1]
        # Clang's DeclSpec: the type specifiers seen so far (and where), checked as they come
        # (SetTypeSpecWidth / Sign / Complex / Type) and when the list ends (DeclSpec::Finish)
        if len(p) == 2:
            state = _spec_state()
        else:
            previous = getattr(p.slice[1], "spec_state", None)
            state = _spec_state(previous)
        if last.type == "TYPEDEF_NAME":
            self.add_type_specifier(state, "type-name", p.lexpos(len(p) - 1))
        elif last.type == "type_specifier":
            self.add_type_specifier(state, last.value, p.lexpos(len(p) - 1))
        else:
            offset = p.lexpos(len(p) - 1)
            self.add_modifier(state, last.value, offset)
        p.slice[0].spec_state = state
        value = {"type": "TypedefName", "name": last.value} if last.type == "TYPEDEF_NAME" else last.value
        if last.type == "TYPEDEF_NAME":        # where the name stands (an unknown type name is reported there)
            self.positions[id(value)] = (last.lexpos, last.lexpos + len(getattr(last, "spelling", None) or last.value))
            self.alive.append(value)
        p[0] = [] if len(p) == 2 else p[1]
        p[0].append(value)
        if last.type == "type_specifier" and isinstance(value, str) and value in TARGET_TYPE_KEYWORDS:
            # (where `__int128` / `__float128` is written: a target without the type rejects it there, in Sema —
            # the builder's check_target_type)
            self.positions.setdefault(("type_keyword", id(p[0])), (value, p.lexpos(len(p) - 1)))
            self.alive.append(p[0])

    def add_modifier(self, state, value, offset, pending=False):
        """A storage class, qualifier, function specifier or alignment joins the specifiers read so far (``state``)."""
        if isinstance(value, str) and value in _STORAGE_CLASSES:
            # Clang's DeclSpec::SetStorageClassSpec(Thread): a second storage class is an error at it, the
            # same one again a duplicate (an extension: rejected by the strict parse)
            kinds = ("_Thread_local",) if value == "_Thread_local" else tuple(_STORAGE_CLASSES - {"_Thread_local"})
            earlier = next((v for v, _ in state["mods"] if isinstance(v, str) and v in kinds), None)
            if earlier == value:
                self.require_gnu(offset, f"duplicate '{value}' declaration specifier")
            elif earlier is None and not pending:       # (DeclSpec::Finish, not as they are read)
                # (`_Thread_local` goes with `extern` / `static` only: at the second one; audit9 Z)
                apart = {"register", "auto", "typedef"}
                earlier = next((v for v, _ in state["mods"] if isinstance(v, str) and (
                    v in apart if value == "_Thread_local" else
                    v == "_Thread_local" and value in apart)), None)
            if earlier not in (None, value):
                raise self.specifier_error(offset, f"cannot combine with previous '{earlier}' declaration specifier",
                                           state)
        state["mods"].append((value, offset))

    def specifier_error(self, offset, message, state, refused=()):
        """An error at a declaration specifier: the arguments of the attributes and of the `_Alignas` written before it
        are read (the text cut there, made a declaration, is looked at first); spec 12.22.23 K4.  ``refused``: the error is
        made once all the specifiers are read (DeclSpec::Finish, `unsigned float __attribute__((aligned(u))) x;`), and
        that text has none of these, [(offset, specifier)]; spec 12.22.24 L4."""
        error = self.error(offset, message)
        closing = self.completion_here()
        if not self.tolerant and closing is not None and not getattr(error, "pending_flush", False):
            typed = any(state[slot] for slot in ("width", "sign", "complex", "type"))
            error.cut, error.completed = offset, True
            if refused:
                error.cut = error.process_at = offset = self.lookahead_offset
                error.refused = [(at, len(word)) for at, word in refused if self.source.startswith(word, at)]
            kinds = [sym.type for sym in self._parser.symstack]
            parameter = self.open_bracket(kinds) == "PARAM_OPEN"
            named = not closing.startswith((")", ",", ":")) or parameter        # (no type name)
            error.completion = ("" if typed else "int ") + ("orion_declared " if named else "") + closing
            if not named:               # (the type of the type name is not made)
                begin = min([offset, *(state[slot][1] for slot in ("width", "sign", "complex", "type") if state[slot]),
                             *(at for _, at in state["mods"])])
                error.type_name = self.attribute_starts.get(begin, begin), offset
            # (complete: no other analysis; the declaration is not acted on: its name is the one made up here)
            error.unacted = getattr(error, "unacted", frozenset()) | {
                -1, *({offset + (0 if typed else len("int ")) + space for space in (0, 1)} if named else ())}
        return error

    def check_pending_modifier(self, stack):
        """The storage class on top of the parser's stack, shifted but not reduced: Clang takes each specifier as it
        reads it, before it looks at the identifier that follows (`static extern x y;`; audit9 Zg)."""
        top = stack[-1] if stack else None
        if top is None or top.type not in ("STORAGE", "STATIC", "modifier") or self.tolerant:
            return
        before = stack[-2] if len(stack) > 1 else None
        self.add_modifier(_spec_state(getattr(before, "spec_state", None)), top.value, top.lexpos,
                          pending=True)

    def add_type_specifier(self, state, spec, offset):
        """One type specifier, as Clang's DeclSpec::SetTypeSpec* takes it: a second width / sign / complex / type
        is an error at it ("cannot combine with previous …"), the same one again a duplicate (an extension:
        rejected by the strict parse, like Clang -pedantic-errors); `long long` is two `long`s."""
        name = _type_spec_name(spec)
        if name in _WIDTHS:
            slot, value = "width", name
            if state["width"] is not None and name == "long" and state["width"][0] == "long":
                state["width"] = ("long long", state["width"][1])
                return
        elif name in _SIGNS:
            slot, value = "sign", name
        elif name in ("_Complex", "_Imaginary"):
            slot, value = "complex", name
        else:
            slot, value = "type", name
        previous = state[slot]
        if previous is not None:
            if previous[0] == value and slot != "type":
                self.require_gnu(offset, f"duplicate '{value}' declaration specifier")
                return
            raise self.specifier_error(offset, f"cannot combine with previous '{_shown(previous[0])}' declaration "
                                               f"specifier", state)
        state[slot] = (value, offset)

    def finish_type_specifiers(self, state):
        """Clang's DeclSpec::Finish on the type specifiers (C17): sign only with char / int, `short` / `long long`
        only with int, `long` with int / double, `_Complex` with a floating type (an integer one is a GNU
        extension, a plain `_Complex` means `_Complex double`, an extension too); `_Imaginary` is unsupported."""
        width, sign, complex_, type_ = state["width"], state["sign"], state["complex"], state["type"]
        tname = type_[0] if type_ else None
        if sign is not None and tname is not None and tname not in _SIGNABLE:
            raise self.specifier_error(sign[1], f"'{_shown(tname)}' cannot be signed or unsigned", state,
                                       [(sign[1], sign[0])])
        if sign is not None and tname is None:
            tname = "int"
        if width is not None:
            if tname is None:
                tname = "int"
            elif not (tname == "int" or (width[0] == "long" and tname == "double")):
                raise self.specifier_error(width[1], f"'{width[0]} {_shown(tname)}' is invalid", state,
                                           [(width[1], width[0].split()[0])])
        if complex_ is not None and complex_[0] == "_Complex":
            if tname is None:
                self.require_gnu(complex_[1], "plain '_Complex' requires a type specifier")
            elif tname in ("int", "char", "__int128"):
                self.require_gnu(type_[1] if type_ else complex_[1], "complex integer types")
            elif tname not in _COMPLEXABLE:
                raise self.specifier_error(complex_[1], f"'_Complex {_shown(tname)}' is invalid", state,
                                           [(complex_[1], complex_[0])])
        if complex_ is not None and complex_[0] == "_Imaginary":
            raise self.error(complex_[1], "imaginary types are not supported")

    def declares_pointer(self, specifiers, declarator, stack):
        """The declarator gives a pointer type (also through a typedef of a pointer type)."""
        node, innermost = declarator, None
        while node is not None and node.get("type") != "Identifier":
            innermost, node = node, node.get("declarator")
        if innermost is not None:
            return innermost.get("type") == "PointerDeclarator"
        return any(isinstance(spec, dict) and spec.get("type") == "TypedefName"
                   and self.name_binding(spec["name"], stack) == "pointer" for spec in specifiers)

    def check_restrict(self, symbol, specifiers, stack):
        """`restrict` among the specifiers qualifies the specified type: Clang rejects it unless that is a pointer
        type (a typedef name of one): "restrict requires a pointer or reference", at the `restrict`."""
        state = getattr(symbol, "spec_state", None)
        if state is None:
            return
        at = next((offset for value, offset in state["mods"] if value == "restrict"), None)
        if at is None or all(isinstance(spec, str) and self.keywords.get(spec) in (
                "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC") for spec in specifiers):
            return                              # (no type specifier: implicit int is reported, at the declarator)
        for spec in specifiers:
            if isinstance(spec, dict) and spec.get("type") in ("GNUTypeof", "AtomicType"):
                return                          # (not known here)
            if isinstance(spec, dict) and spec.get("type") == "TypedefName" and \
                    self.name_binding(spec["name"], stack) in ("pointer", "array"):
                return                          # (an array typedef: its element type is not known here)
        error = self.error(at, "restrict requires a pointer or reference")
        error.after_specified = True            # (ConvertDeclSpecToType: after the type attributes of the specifiers)
        raise error

    def check_restrict_declarator(self, declarator, specifiers, stack):
        """`* restrict` on a pointer to a function: "pointer to function type may not be 'restrict' qualified",
        at the `*`."""
        chain, node = [], declarator
        while node is not None and node.get("type") != "Identifier":
            chain.append(node)
            node = node.get("declarator")
        chain.reverse()                                 # from the name outwards
        for i, item in enumerate(chain):
            if item.get("type") == "PointerDeclarator" and "restrict" in (item.get("qualifiers") or ()):
                outer = chain[i + 1] if i + 1 < len(chain) else None
                pointee_function = outer is not None and outer.get("type") == "FunctionDeclarator"
                if outer is None:
                    pointee_function = any(isinstance(spec, dict) and spec.get("type") == "TypedefName"
                                           and self.name_binding(spec["name"], stack) == "function"
                                           for spec in specifiers)
                if pointee_function and id(item) in self.pointer_offsets:
                    raise self.error(self.pointer_offsets[id(item)],
                                     "pointer to function type may not be 'restrict' qualified")

    def check_storage_place(self, state, declarator, is_function, stack, inline=None):
        """Storage classes the place of the declaration does not allow (Clang, Sema): `auto` / `register` at
        file scope ("illegal storage class on file-scoped variable", at the name; on a function, at the storage
        class), a block-scope function with `static` / `auto` / `register`, a block-scope `_Thread_local` object
        without `static` / `extern` (at the storage class)."""
        if any(sym.type in ("old_head", "implicit_old_head") for sym in stack) and \
                not any(sym.type == "FUNCTION_OPEN" for sym in stack):
            return                      # (K&R parameter declarations)
        block = any(sym.type in ("FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN", "FOR") for sym in stack)
        storage = [(v, o) for v, o in state["mods"] if isinstance(v, str) and v in _STORAGE_CLASSES]
        names = {v for v, _ in storage}
        node = declarator
        while node is not None and node.get("type") != "Identifier":
            node = node.get("declarator")
        name_at = self.name_offsets.get(id(node)) if node is not None else None
        for value, offset in storage:
            if is_function:
                if value in ("auto", "register"):
                    raise self.error(offset, "illegal storage class on function")
                if value == "static" and block:
                    raise self.error(offset, "function declared in block scope cannot have 'static' storage class")
            elif value in ("auto", "register") and not block and is_function is False \
                    and not (value == "register" and getattr(self, "declarator_labelled", False)):
                # (GNU C's global register variable has an asm label, `register long sp __asm__("rsp");`)
                raise self.error(name_at if name_at is not None else offset,
                                 "illegal storage class on file-scoped variable")
            elif value == "_Thread_local" and block and not names & {"static", "extern"} and inline is None:
                raise self.error(offset, "'_Thread_local' variables must have global storage")

    @staticmethod
    def function_specifier(symbol):
        """(spelling, offset) of the first `inline` / `_Noreturn` among the specifiers of ``symbol``, or None."""
        state = getattr(symbol, "spec_state", None)
        if state is None:
            return None
        return next(((value, offset) for value, offset in state["mods"] if value in ("inline", "_Noreturn")), None)

    def act_on_declarator(self, run, name_at):
        """Run Sema's checks of a declarator that the parser makes (``run``, in Clang's order), once it is read;
        ``name_at``: the offset of its name.  Clang parses on after them: their error is ordered with those the graph
        builder finds (source_map: after the declarator's type, before its attributes) — an analysis that looks for
        earlier errors notes it (``collected_checks``) and goes on; audit9 Zc."""
        collected = getattr(self, "collected_checks", None)
        try:
            run()
        except ValueError as error:
            if self.tolerant:
                raise
            if not hasattr(error, "cut"):
                # (what comes before is looked for in the text completed here too)
                error.cut, error.completion = self.lookahead_offset, self.completion_here()
            if not hasattr(error, "implicit_int"):
                if not getattr(error, "pending_flush", False):
                    error.pedantic = True
                    error.process_at = max(getattr(error, "process_at", 0), self.lookahead_offset)
                error.unacted = getattr(error, "unacted", frozenset()) | {("later", name_at)}
            if collected is None:
                raise
            collected.append(error)

    def knr_definition_head(self, declarator, stack):
        """The declarator just read starts a function definition with an identifier list, `f(a) int a; {` or
        `f(a) {` (Parser::isStartOfFunctionDefinition): Sema acts on it at the `{`, after the parameter declarations."""
        node, innermost = declarator, None
        while node is not None and node.get("type") != "Identifier":
            innermost, node = node, node.get("declarator")
        return self.own_derivation(declarator) == "FunctionDeclarator" and id(innermost) in self.identifier_lists and bool(innermost["parameters"]) \
            and self.specifiers_place(stack) == "file" and self.lookahead_type in _DEFINITION_FOLLOWS

    @staticmethod
    def own_derivation(declarator):
        """The type of the derivation nearest the declared name ("FunctionDeclarator": a function), or None."""
        kind = None
        while declarator is not None and declarator.get("type") != "Identifier":
            kind, declarator = declarator.get("type"), declarator.get("declarator")
        return kind

    def implicit_declarator_error(self, stack):
        """The implicit int of the declaration whose declarator was just read, if none has been reported yet."""
        if self.in_knr_declarations(stack):
            return
        entry = self.implicit_parameter
        if entry is not None and entry[3]:
            self.implicit_parameter = None
            self.implicit_parameter_error(entry[0], self.lookahead_offset)
        if self.specifiers_place(stack) == "file" and getattr(self, "implicit_start", None) is not None:
            self.implicit_int(self.implicit_start, self.lookahead_offset)

    def declares_function(self, specifiers, declarator, stack):
        """True if the declarator declares a function, False if it declares something else, None if the parser
        cannot tell (a `typeof` type)."""
        node, innermost = declarator, None
        while node is not None and node.get("type") != "Identifier":
            innermost, node = node, node.get("declarator")
        if innermost is not None:
            return innermost.get("type") == "FunctionDeclarator"
        for spec in specifiers:
            if isinstance(spec, dict) and spec.get("type") == "TypedefName":
                return self.name_binding(spec["name"], stack) == "function"
            if isinstance(spec, dict) and spec.get("type") == "GNUTypeof":
                return None
        return False

    def specifiers_place(self, stack):
        """Where declaration specifiers stand (``stack``: what is before them): "file", "knr" (a K&R parameter
        declaration), "parameter", "member", "block" (a block item, the first clause of `for`), "type" (a type name of
        a parenthesized expression: `(T)`, `sizeof(T)`, `typeof(T)`), "type only" (Clang's ParseTypeName)."""
        kinds = [getattr(sym, "type", None) for sym in stack[-3:]]
        last, before = kinds[-1] if kinds else None, kinds[-2] if len(kinds) > 1 else None
        if last in (None, "$end", "translation_unit"):
            return "file"
        if self.in_knr_declarations(stack):
            return "knr"
        if last == "PARAM_OPEN" or (last == "," and before == "parameters"):
            return "parameter"
        if last == "members" or last == "{":
            return "member"
        if last in ("items", ":", "control_scope") or (last == "(" and before == "FOR"):
            return "block"
        return "type only" if last != "(" or before in self._TYPE_NAME_KEYWORDS else "type"

    def check_member_specifiers(self, symbol, place):
        """ParseSpecifierQualifierList: a storage class or function specifier in a member declaration or a type
        name is an error once the specifiers are read, before the declarator (audit9 Zc)."""
        if not self.tolerant and place in ("member", "type", "type only"):
            self.check_specifier_state(getattr(symbol, "spec_state", None))

    def p_gnu_implicit_specifiers(self, p):
        "specifiers : modifiers"
        # C89 implicit int after a storage class or qualifier: `static x;`, `const y = 1;` (GNU mode only).
        p.set_lexpos(0, p.lexpos(1))
        self.knr_specifiers(p.slice[1], p[1], p.stack)
        state = p.slice[0].spec_state = getattr(p.slice[1], "spec_state", None)
        place = self.specifiers_place(p.stack)
        at = self.lookahead_offset
        ends = self.source.startswith(";", at)
        if place == "type only" and not self.tolerant:
            raise self.error(at, "expected a type")     # (ParseSpecifierQualifierList, DSC_type_specifier)
        self.check_member_specifiers(p.slice[1], place)
        if place == "knr" and not self.tolerant and ends:
            pass                        # (`const;`: "declaration does not declare a parameter", p_declaration)
        elif not self.implicit_int_allowed(at):
            if not self.tolerant and ends and place in ("file", "block", "member"):
                pass                    # (`const;`: "declaration does not declare anything", p_declaration)
            elif self.tolerant:
                self.implicit_int(at)
            else:
                # (Clang reports it once the declarator is read, at its name: tokens_for_parse; audit9 Z)
                self.implicit_specifier_error = None
                self.implicit_place, self.implicit_begin = place, p.lexpos(1)
                if place in ("knr", "parameter"):
                    storage = next(((v, o) for v, o in (state or {}).get("mods", ()) if isinstance(v, str)
                                    and v in _STORAGE_CLASSES and v != "register"), None)
                    fspec = self.function_specifier(p.slice[1])
                    if storage is not None and place == "parameter":
                        self.implicit_specifier_error = storage[1], (
                            "'_Thread_local' is only allowed on variable declarations"
                            if storage[0] == "_Thread_local" else
                            "invalid storage class specifier in function declarator")
                    elif fspec is not None:
                        self.implicit_specifier_error = fspec[1], f"'{fspec[0]}' can only appear on functions"
                if self.lookahead_type in (",", ")", "=", ";") or (self.lookahead_type == ":" and place != "member"):
                    self.implicit_parameter_error(at, at)       # (no declarator: `f(const)`)
                self.modifier_implicit = "file" if place == "file" else "inner"
        # (`_Thread_local static x;`: two storage classes that go together; the others were rejected as they came)
        if self.tolerant and len(set(self.storage_classes(p[1])) - {"_Thread_local"}) > 1:
            raise self.error(p.lexpos(1), "incompatible storage-class specifiers")
        p[0] = p[1]
        if NO_SPECIFIERS in p[0]:
            p[0].remove(NO_SPECIFIERS)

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
        """aggregate : aggregate_keyword TAG_NAME %prec ENUM_BASE
                     | aggregate_keyword '{' members '}'
                     | aggregate_keyword TAG_NAME '{' members '}'"""
        p.set_lexpos(0, p.lexpos(1))
        tagged = p.slice[2].type == "TAG_NAME"
        p[0] = {"type": "StructSpecifier" if p[1] == "struct" else "UnionSpecifier",
                "tag": p[2] if tagged else None, "members": p[len(p)-2] if len(p) > 3 else None}
        if tagged:
            self.declare_tag(p, p[1], p[2])
        if len(p) > 3:
            self.aggregate_offsets[id(p[0])] = p.lexpos(2) if tagged else p.lexpos(1)     # (Clang: at the tag, else the keyword)

    def declare_tag(self, p, keyword, tag):
        """(for Clang's "must use 'struct' tag to refer to type 'k'": pipeline.visible_tag)"""
        scope = next((sym.scope for sym in reversed(p.stack) if hasattr(sym, "scope")), self.file_scope)
        scope[("tag", tag)] = keyword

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
            if len(p) == 3:
                self.attributes_without_name(p, "member")
                self.check_no_declarator(p)
            if self.tolerant:                   # (else p_field's, with the first declarator)
                self.check_restrict(p.slice[1], p[1], p.stack)
            if len(p) == 3 and not any(
                isinstance(spec, dict) and spec["type"] in {"StructSpecifier", "UnionSpecifier", "EnumSpecifier"}
                and spec["tag"] is None for spec in p[1]
            ):
                # (Clang's ParsedFreeStandingDeclSpec in a struct: `struct T;`, `enum E { A };`, `enum E : int;`,
                # `int;` declare no member — ext_no_declarators, an ExtWarn, at the specifiers)
                # (once the `;` is read: what is wrong in the specifiers comes first; spec 12.22.25 M4)
                try:
                    self.require_gnu(self.attribute_starts.get(p.lexpos(1), p.lexpos(1)),
                                     "declaration does not declare anything")
                except ValueError as error:
                    if not getattr(error, "pending_flush", False):
                        error.process_at, error.cut, error.completion = p.lexpos(2), p.lexpos(2) + 1, completion_of(p)
                    raise
            p[0] = {"type": "MemberDeclaration", "specifiers": p[1], "members": p[2] if len(p) == 4 else []}

    def p_field(self, p):
        """field : declarator
                 | declarator ':' conditional
                 | ':' conditional"""
        if len(p) > 2:
            # (a constant expression's typos, before ActOnField: audit9 Z)
            self.typos_corrected_in(self.start_of(p, len(p) - 1), p[1] if p.slice[1].type == "declarator" else None)
        entry = self.implicit_parameter
        if entry is not None and self.implicit_place == "member" and not self.tolerant:
            # (`struct { const *x : 3; };`: ActOnField, after the width)
            self.implicit_parameter = None
            self.implicit_parameter_error(entry[0], self.lookahead_offset)
        if not self.tolerant and p.slice[1].type == "declarator":
            def run_checks():
                if p.stack[-1].type == "specifiers":
                    try:
                        self.check_restrict(p.stack[-1], p.stack[-1].value, p.stack)
                    except ValueError as error:         # (before the declarator's chunks)
                        error.unacted = getattr(error, "unacted", frozenset()) | {self.name_offsets.get(id(node))}
                        raise
                self.identifier_list_error(p[1])
                self.report_prototypes(self.start_of(p, 1), self.name_offsets.get(id(node)))
            node = p[1]
            while node.get("type") != "Identifier":
                node = node["declarator"]
            self.act_on_declarator(run_checks, self.name_offsets.get(id(node)))
        p[0] = {"type": "Field", "declarator": p[1] if p.slice[1].type == "declarator" else None,
                "width": p[len(p)-1] if len(p) > 2 else None}

    def p_enumeration(self, p):
        """enumeration : ENUM TAG_NAME %prec ENUM_BASE
                       | ENUM '{' enumerators '}'
                       | ENUM '{' enumerators ',' '}'
                       | ENUM TAG_NAME '{' enumerators '}'
                       | ENUM TAG_NAME '{' enumerators ',' '}'"""
        p.set_lexpos(0, p.lexpos(1))
        tagged = p.slice[2].type == "TAG_NAME"
        if tagged:
            other = len(p) == 3 and self.referred_tag(p[2], p.stack) not in (None, "enum")
            if len(p) == 3 and not other and self.visible_tag(p[2], p.stack) not in (None, "enum"):
                self.declared_tag = p.lexpos(1)
            self.declare_tag(p, "enum", p[2])
            # enum tags in the scopes (key ("enum", tag)): `enum E` before any `enum E { … }` is a forward
            # reference, an extension Clang reports under -pedantic ("ISO C forbids forward references to 'enum'
            # types", at the tag); it declares the tag
            key = ("enum", p[2])
            # (a structure of that name: a tag of the wrong kind, Sema's error — no forward reference)
            known = other or key in self.file_scope or any(hasattr(sym, "scope") and key in sym.scope for sym in p.stack) \
                or self.enumerators_open(p[2], p.stack)
            if not known and len(p) == 3:
                try:
                    self.require_gnu(p.lexpos(2), "forward reference to an 'enum' type")
                except ValueError as error:         # (as it is read: the parameter it is of is not acted on)
                    place = self.parameter_begun(self._parser, p.lexpos(1))
                    error.unacted = getattr(error, "unacted", frozenset()) | {place} - {None}
                    raise
            scope = next((sym.scope for sym in reversed(p.stack) if hasattr(sym, "scope")), self.file_scope)
            if (len(p) > 3 or not known) and not other:
                scope[key] = None
        p[0] = {"type": "EnumSpecifier", "tag": p[2] if tagged else None,
                "enumerators": p[4 if tagged else 3] if len(p) > 3 else None}
        if p.slice[-2].type == ",":
            p[0]["trailingComma"] = True

    @staticmethod
    def enumerators_open(name, stack):
        """The body of `enum name { … }` is being read: its tag is declared."""
        return any(keyword.type == "ENUM" and tag.type == "TAG_NAME" and tag.value == name and brace.type == "{"
                   for keyword, tag, brace in zip(stack, stack[1:], stack[2:]))

    def referred_tag(self, name, stack):
        """visible_tag of `enum name`, but for one a `;` ends in a block: it declares a tag of that block (Sema::ActOnTag's
        TUK_Declaration), so that only a tag of the same scope is its; spec 12.22.25 M4."""
        if self.lookahead_type == ";" and self.lookahead_offset not in self.attribute_starts \
                and self.open_bracket([getattr(symbol, "type", None) for symbol in stack]) in ("{", "PARAM_OPEN"):
            scope = next((symbol.scope for symbol in reversed(stack) if hasattr(symbol, "scope")), self.file_scope)
            return scope.get(("tag", name))
        return self.visible_tag(name, stack)

    def p_fixed_enumeration(self, p):
        """enumeration : ENUM TAG_NAME ENUM_COLON enum_base %prec ENUM_BASE
                       | ENUM TAG_NAME ENUM_COLON enum_base '{' enumerators '}'
                       | ENUM TAG_NAME ENUM_COLON enum_base '{' enumerators ',' '}'
                       | ENUM ENUM_COLON enum_base '{' enumerators '}'
                       | ENUM ENUM_COLON enum_base '{' enumerators ',' '}'"""
        # A Clang extension in C (audit7 R7): `enum E : T { … }`, `enum E : T;` — an enumeration with a fixed
        # underlying type (Clang's ParseEnumSpecifier)
        p.set_lexpos(0, p.lexpos(1))
        tagged = p.slice[2].type == "TAG_NAME"
        colon = 3 if tagged else 2
        body = len(p) > colon + 2
        if tagged:
            self.declare_tag(p, "enum", p[2])
            # (a fixed enumeration is complete without its body: `enum E : int;` is no forward reference)
            scope = next((sym.scope for sym in reversed(p.stack) if hasattr(sym, "scope")), self.file_scope)
            scope[("enum", p[2])] = None
        # (without a body: the errors of Clang's ParseEnumSpecifier are the token stream's, end_of_enum_base)
        p[0] = {"type": "EnumSpecifier", "tag": p[2] if tagged else None,
                "enumerators": p[colon + 3] if body else None, "fixedType": p[colon + 1],
                "fixedColon": p.lexpos(colon)}
        if body and p.slice[-2].type == ",":
            p[0]["trailingComma"] = True

    def p_enum_base(self, p):
        """enum_base : builtin_specs %prec ENUM_BASE
                     | named_specs %prec ENUM_BASE"""
        state = getattr(p.slice[1], "spec_state", None)
        if p.slice[1].type == "builtin_specs" and state is not None:
            self.finish_type_specifiers(state)
        self.check_type_specifiers(p)
        colon = p.stack[-1]
        self.require_gnu(colon.lexpos, "enumeration types with a fixed underlying type are a Clang extension")
        p[0] = {"type": "TypeName", "specifiers": p[1], "declarator": None}

    def p_enumerator(self, p):
        """enumerator : ENUM_NAME
                      | ENUM_NAME '=' conditional"""
        if len(p) == 4:
            self.typos_corrected(self.start_of(p, 3))              # (a constant expression's typos: audit9 Z)
        name = {"type": "Identifier", "name": p[1]}
        self.declare(p.stack, name, False)
        p[0] = {"type": "Enumerator", "name": p[1], "value": p[3] if len(p) == 4 else None}

    def p_static_assertion(self, p):
        """static_assertion : _STATIC_ASSERT '(' conditional ',' string_literal ')' ';'
                            | _STATIC_ASSERT '(' conditional ')' ';'"""
        self.typos_corrected(p.lexpos(1))      # (the condition's typos, before the `)`'s extension: audit9 Z)
        if len(p) == 6:
            # C23, which Clang 18 accepts in C17 as an extension (pedantic: at the `)`)
            self.require_gnu(p.lexpos(4), "'_Static_assert' with no message")
        p[0] = {"type": "StaticAssertion", "test": p[3], "message": p[5] if len(p) == 8 else None}
        self.static_assert_offsets[id(p[0])] = p.lexpos(1)

    def p_atomic_type(self, p):
        "atomic_type : _ATOMIC '(' type_name ')'"
        p.set_lexpos(0, p.lexpos(1))
        p[0] = {"type": "AtomicType", "target": p[3]}

    def p_alignment(self, p):
        """alignment : _ALIGNAS '(' type_name ')'
                     | _ALIGNAS '(' conditional ')'"""
        p.set_lexpos(0, p.lexpos(1))
        if p.slice[3].type == "conditional":
            self.typos_corrected(p.lexpos(1), specifier=p.lexpos(1))  # (a constant expression's typos: audit9 Z)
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

    def check_function_parameters(self, parameters, opening, stack):
        """A function declarator's parameter list as Clang's GetFullTypeForDeclarator takes it: a parameter of
        type void must be the only one ("'void' must be the first and only parameter if specified", at where its
        name is or would be), unnamed ("argument may not have 'void' type", at the name) and unqualified ("'void' as
        parameter must not have type qualifiers", at the `(`).  (`()`, -Wstrict-prototypes: the graph analysis's
        strict mode rejects it, ``require_prototype``; spec §12.1.3.)"""
        if not parameters or parameters[0].get("type") == "Identifier":
            return
        variadic = parameters[-1].get("type") == "Ellipsis"
        listed = [param for param in parameters if param.get("type") == "Parameter"]
        for param in listed:
            declarator = param["declarator"]
            if declarator is not None and declarator.get("type") != "Identifier":
                continue
            specs = param["specifiers"]
            kept = [s for s in specs if not (isinstance(s, str) and self.keywords.get(s) in ("QUALIFIER", "STORAGE",
                                                                                              "STATIC"))]
            if not self.plain_void(kept, stack):
                continue
            if len(listed) != 1 or variadic:
                at = self.name_offsets.get(id(declarator)) if declarator is not None else \
                    self.parameter_offsets.get(id(param))
                self.chunk_error(at if at is not None else opening,
                                 "'void' must be the first and only parameter if specified", opening)
            elif declarator is not None:
                self.chunk_error(self.name_offsets.get(id(declarator), opening), "argument may not have 'void' type",
                                 opening)
            elif any(isinstance(s, str) and self.keywords.get(s) == "QUALIFIER" for s in specs):
                self.chunk_error(opening, "'void' as parameter must not have type qualifiers", opening)
            else:
                continue
            return

    def chunk_error(self, offset, message, chunk):
        """An error Clang makes as it builds the type of a declarator from its chunks (GetFullTypeForDeclarator), once
        the declarator is read: kept for the declarator that holds the ``chunk``'s place (report_prototypes); audit9
        Zg."""
        if self.tolerant:
            raise self.error(offset, message)
        self.pending_chunks.append((chunk, offset, message))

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
        if len(p) == 4:
            self.pointer_offsets[id(p[0])] = p.lexpos(1)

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
        if p[0]["size"] is not None:
            # (Parser::ParseBracketDeclarator corrects the bound's typos: `sizeof(int[u]) ?: 1` reports `u` first;
            # audit9 Z)
            self.typos_corrected_in(p.lexpos(1), getattr(p.stack[-1], "value", None))
        self.name_slots[id(p[0])] = p.lexpos(1)        # where a name would stand if it has none: the `[`
        size = p[0]["size"]
        if size is not None and _literal_value(size) == 0:
            # a zero-length array (GNU; Clang -pedantic-errors: "zero size arrays are an extension", at the size)
            try:
                self.require_gnu(_ARRAY_HEAD.match(self.source, p.lexpos(1) + 1).end(), "zero size array")
            except ValueError as error:
                # (BuildArrayType: the attributes and what follows them in Sema come later; audit9 Zg)
                node = getattr(p.stack[-1], "value", None)
                while isinstance(node, dict) and node.get("type") != "Identifier":
                    node = node.get("declarator")
                place = self.name_offsets.get(id(node)) if isinstance(node, dict) else self.parameter_begun(self._parser)
                if place is not None and not getattr(error, "pending_flush", False):
                    error.unacted = getattr(error, "unacted", frozenset()) | {("later", place)}
                raise

        if static or quals:
            self.parameter_arrays[id(p[0])] = p.lexpos(1)
        if star:
            p.set_lexpos(0, p.lexpos(3))
            opening = next((symbol for symbol in reversed(p.stack) if symbol.type == "PARAM_OPEN"), None)
            if opening is None:
                # Clang (Sema::BuildArrayType): at the `[`
                self.chunk_error(p.lexpos(1), "star modifier used outside of function prototype", p.lexpos(1) + 1)
            else:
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
            self.name_offsets[id(p[0])] = p.lexpos(1)
        elif len(p) == 3:
            p[0] = p[2]
            p[0]["declarator"] = p[1]
        elif p.slice[1].type == "(":
            p[0] = p[2]
        else:
            p[0] = {"type": "FunctionDeclarator", "declarator": p[1], "parameters": p[3]}
            if not p[3] and p.slice[3].type != "identifiers":
                self.require_prototype(p.lexpos(2))
            self.check_function_parameters(p[3], p.lexpos(2), p.stack)
            self.prototype_openings[id(p[0])] = p.slice[2]
            if p.slice[3].type == "identifiers":
                # (Clang's err_ident_list_in_fn_declaration is at the first identifier)
                self.identifier_lists[id(p[0])] = self.name_offsets.get(id(p[3][0]), p.lexpos(2)) if p[3]                     else p.lexpos(2)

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
            if not p[len(p)-2]:
                self.require_prototype(p.lexpos(len(p)-3))
            self.check_function_parameters(p[len(p)-2], p.lexpos(len(p)-3), p.stack)
            if len(p) == 4:          # where a name would stand (Clang): the token after the `(`
                self.name_slots[id(p[0])] = _SPACE.match(self.source, p.lexpos(1) + 1).end()

    def check_type_specifiers(self, p):
        self.check_specifier_state(getattr(p.slice[1], "spec_state", None) or {
            "mods": [(spec, p.lexpos(1)) for spec in p[1]]})

    def check_specifier_state(self, state):
        mods = (state or {}).get("mods", ())
        for kinds, what in (({"STORAGE", "STATIC"}, "storage class"), ({"FUNCTION_SPEC"}, "function specifier")):
            for specifier, offset in mods:
                if isinstance(specifier, str) and self.keywords.get(specifier) in kinds:
                    raise self.specifier_error(offset, f"type name does not allow {what} to be specified", state, [
                        (at, word) for word, at in mods if isinstance(word, str)
                        and self.keywords.get(word) in ("STORAGE", "STATIC", "FUNCTION_SPEC")])

    def p_type_name(self, p):
        """type_name : specifiers
                     | specifiers abstract_declarator"""
        self.check_type_specifiers(p)
        self.check_restrict(p.slice[1], p[1], p.stack)
        self.act_on_declarator(lambda: self.report_prototypes(p.lexpos(1)), None)
        p[0] = {"type": "TypeName", "specifiers": p[1], "declarator": p[2] if len(p) == 3 else None}

    def place_identifier(self, name, offset):
        """The place of an identifier-list name (an undeclared K&R parameter's Var is there: Clang's ParmVarDecl)."""
        self.positions[id(name)] = (offset, offset + len(name["name"]))
        self.alive.append(name)

    def p_identifiers(self, p):
        """identifiers : DECL_NAME
                       | identifiers ',' DECL_NAME"""
        name = {"type": "Identifier", "name": p[len(p)-1]}
        self.name_offsets[id(name)] = p.lexpos(len(p)-1)
        self.place_identifier(name, p.lexpos(len(p)-1))
        scope = next(sym.scope for sym in reversed(p.stack) if sym.type == "PARAM_OPEN")
        if name["name"] in scope:
            raise self.error(p.lexpos(len(p)-1), "duplicate identifier-list parameter")
        if self.is_typedef(name["name"], p.stack):
            raise self.error(p.lexpos(len(p)-1), f"unexpected type name '{name['name']}': expected identifier")
        scope[name["name"]] = KR_PENDING
        if len(p) == 2:
            p[0] = [name]
        else:
            p[1].append(name)
            p[0] = p[1]

    def p_parameters_opt(self, p):
        """parameters_opt : empty
                          | parameters
                          | parameters ',' ELLIPSIS
                          | ELLIPSIS"""
        if p.slice[1].type == "ELLIPSIS":
            # (GetFullTypeForDeclarator, once the declarator is read; C23 allows it)
            self.chunk_error(p.lexpos(1), "ISO C requires a named parameter before '...'", p.stack[-1].lexpos)
            p[0] = [{"type": "Ellipsis"}]
            return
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
        state = getattr(p.slice[1], "spec_state", None)
        fspec = self.function_specifier(p.slice[1])
        declarator = p[2] if len(p) == 3 else None
        node = declarator
        while node is not None and node.get("type") != "Identifier":
            node = node.get("declarator")
        at = self.name_offsets.get(id(node)) if node is not None else None
        own = at if at is not None else p.lexpos(1)         # (the builder's name for the declarator)

        def run_checks():
            # (ActOnParamDeclarator: the storage class and `inline`, the type, a name declared before)
            try:
                self.check_parameter_storage(p[1], next((o for v, o in (state or {}).get("mods", ()) if isinstance(
                    v, str) and v in _STORAGE_CLASSES and v != "register"), p.lexpos(1)))
                if fspec is not None:
                    raise self.error(fspec[1], f"'{fspec[0]}' can only appear on functions")
            except ValueError as error:             # (before the type)
                error.unacted = getattr(error, "unacted", frozenset()) | {own}
                raise
            try:
                self.check_restrict(p.slice[1], p[1], p.stack)
            except ValueError as error:
                error.unacted = getattr(error, "unacted", frozenset()) | {own}
                raise
            if declarator is not None and p.slice[2].type == "declarator":
                self.check_restrict_declarator(declarator, p[1], p.stack)
            if not self.tolerant and declarator is not None:
                self.identifier_list_error(declarator)
            entry = self.implicit_parameter
            if entry is not None and not self.tolerant and self.knr_function is None and entry[0] >= p.lexpos(1) \
                    and any(item[0] >= p.lexpos(1) for item in self.pending_chunks):
                self.implicit_parameter = None      # (ConvertDeclSpecToType, before the chunks)
                self.implicit_parameter_error(entry[0], self.lookahead_offset)
            self.report_prototypes(p.lexpos(1), own)
            if at in self.kind_errors:
                raise self.error(at, self.kind_errors.pop(at))
        self.allow_parameter_array(declarator)
        self.act_on_declarator(run_checks, own)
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
        if not self.tolerant and self.in_knr_declarations(p.stack):
            # (reported at its `;`: knr_token)
            p[0] = {"type": "Declaration", "specifiers": p[1], "declarators": []}
            return
        self.attributes_without_name(p, self.specifiers_place(p.stack))
        self.check_no_declarator(p)
        if not self.declares_tag_or_enumerators(p[1]) and not self.in_system_text(p.lexpos(1)):
            # GNU mode: `static T;` (T a typedef) declares nothing; GCC and Clang only warn (Clang
            # -pedantic-errors: "declaration does not declare anything" at the first specifier; -Wmissing-
            # declarations: `#pragma clang diagnostic error|ignored` decides, spec 12.22.10)
            self.no_name_extension(p, "declaration does not declare anything")
        self.end_extension(p)
        p[0] = {"type": "Declaration", "specifiers": p[1], "declarators": []}

    def attributes_without_name(self, p, place):
        """`[[x]] T;`, `[[]] struct s { … };`: attributes before a declaration that declares no name appertain to
        nothing.  Clang reports them once the specifiers are read, before their own Sema (ParsedFreeStandingDeclSpec):
        at file scope after the keyword of a tag ("misplaced attributes"), else at the `[[` (audit9 Zg)."""
        at = getattr(self, "c23_declarations", {}).get(p.lexpos(1))
        if at is None:
            return
        message, tag = "an attribute list cannot appear here", None
        if place == "file":
            tag = next((item for item in p[1] if isinstance(item, dict) and item.get("type") in (
                "StructSpecifier", "UnionSpecifier", "EnumSpecifier")), None)
        if tag is not None:
            keyword = {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum"}[tag["type"]]
            span = self.positions.get(id(tag))
            at = (span[0] if span is not None else self.source.find(keyword, p.lexpos(1))) + len(keyword)
            message = "misplaced attributes; expected attributes here"
        error = self.error(at, message)
        if not self.tolerant and not getattr(error, "pending_flush", False):
            # (what is wrong inside the specifiers, a member's array, comes first)
            error.pedantic, error.process_at = True, p.lexpos(2)
            error.cut, error.completion = p.lexpos(2) + 1, completion_of(p)
        raise error

    def no_name_extension(self, p, message):
        """An ExtWarn of ParsedFreeStandingDeclSpec, at the first specifier of the declaration (DS.getBeginLoc: `int
        typedef;`): what is wrong in the specifiers (`typedef struct s { int x[-1]; };`) comes first; audit9 Zg."""
        # (outside a block the attributes before them are among the specifiers: `__attribute__((unused)) T;` — for the
        # missing name of a typedef only after `__extension__`; spec 12.22.22)
        begin, marks = p.lexpos(1), getattr(self, "extension_marks", None)
        if marks and marks[-1][1] < begin or "typedef" not in message and self.specifiers_place(p.stack) == "file":
            begin = self.attribute_starts.get(begin, self.c23_starts.get(begin, begin))
        override = self.pragma_override(begin, message)
        if override == "error" or (override is None and not getattr(self, "gnu_extensions", False)):
            try:
                self.pedantic_error(begin, message)
            except ValueError as error:
                if not getattr(error, "pending_flush", False):
                    error.process_at, error.cut, error.completion = p.lexpos(2), p.lexpos(2) + 1, completion_of(p)
                raise

    def check_no_declarator(self, p):
        """Sema::ParsedFreeStandingDeclSpec: `restrict`, `inline`, `_Noreturn`, `typedef` in a declaration that
        declares no name (audit9 Zc)."""
        if self.tolerant:
            return
        symbol = p.slice[1]
        mods = (getattr(symbol, "spec_state", None) or {}).get("mods", ())
        for value, offset in mods:
            if value == "restrict":
                raise self.error(offset, "restrict requires a pointer or reference")
        fspec = self.function_specifier(symbol)
        if fspec is not None:
            raise self.error(fspec[1], f"'{fspec[0]}' can only appear on functions")
        if any(value == "typedef" for value, _ in mods) and not self.in_system_text(p.lexpos(1)):
            self.no_name_extension(p, "typedef requires a name")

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
        is_function = self.declares_function(decl["specifiers"], declarator, p.stack)
        if binding:
            if len(p) == 3:
                specs = [spec for spec in decl["specifiers"] if spec != "typedef"]
                if self.plain_void(specs, p.stack):
                    self.void_declarations.add(id(decl))
            if id(decl) in self.void_declarations and declarator["type"] == "Identifier":
                binding = "void"
            elif is_function:
                binding = "function"            # a function type: `fn_t f;` declares a function
            elif self.declares_pointer(decl["specifiers"], declarator, p.stack):
                binding = "pointer"             # (`restrict T` is valid only for a pointer type)
        # `inline` / `_Noreturn` (Clang: "can only appear on functions", at the specifier, once the declarator is
        # read): not on a typedef, an object or a pointer to function
        fspec = self.function_specifier(p.slice[1]) if len(p) == 3 else getattr(p.slice[1], "fspec", None)
        p.slice[0].fspec = fspec
        head_state = getattr(p.slice[1], "spec_state", None) if len(p) == 3 else getattr(p.slice[1], "head_state",
                                                                                         None)
        p.slice[0].head_state = head_state
        if head_state is not None and not binding:
            if is_function and self.declarator_name(declarator) == "main":
                # for the checks on main (graph.c_checks.check_main): where the type specifiers start (Clang's
                # getTypeSpecStartLoc), `inline`, `_Noreturn`
                starts = [head_state[k][1] for k in ("width", "sign", "complex", "type") if head_state[k]]
                mods = {}
                for value, offset in head_state["mods"]:
                    if isinstance(value, str):
                        mods.setdefault(value, offset)
                self.positions[("main", id(declarator))] = (min(starts) if starts else None, mods.get("inline"),
                                                            mods.get("_Noreturn"), mods.get("static"))
        definition = self.knr_definition_head(declarator, p.stack)
        start = self.start_of(p, len(p) - 1)
        if not self.tolerant and self.lookahead_type in ("{", "BLOCK_OPEN") \
                and self.specifiers_place(p.stack) == "block" and self.own_derivation(declarator) == "FunctionDeclarator":
            raise self.error(self.lookahead_offset, "function definition is not allowed here")  # (before Sema)
        stack = list(p.stack)

        def check():
            self.act_on_declarator(run_checks, name_at)

        def run_checks():
            # what Sema::ActOnDeclarator does once the declarator is read, in Clang's order: the specified type
            # (implicit int first), the declarator's chunks, then the storage class and `inline` (audit9 Zc)
            if len(p.slice) == 3 and not self.tolerant:
                self.implicit_declarator_error(stack)
            if first:
                try:
                    self.check_restrict(first, decl["specifiers"], stack)
                except ValueError as error:         # (of the specified type: before the declarator's)
                    error.unacted = getattr(error, "unacted", frozenset()) | {name_at}
                    raise
            if not self.in_knr_declarations(stack):
                self.identifier_list_error(declarator, definition)
            elif self.implicit_parameter is not None and any(item[0] >= (start or 0) for item in self.pending_chunks):
                self.implicit_parameter_error(self.implicit_parameter[0], self.lookahead_offset)
            self.report_prototypes(start, name_at)
            self.check_restrict_declarator(declarator, decl["specifiers"], stack)
            misplaced = fspec if fspec is not None and (binding or is_function is False) else None

            def not_a_function():
                error = self.error(misplaced[1], f"'{misplaced[0]}' can only appear on functions")
                error.type_made = True      # (the type attributes of the declarator were looked at; spec 12.22.25)
                return error
            if misplaced is not None and misplaced[0] == "_Noreturn":
                raise not_a_function()
            if head_state is not None and not binding:
                try:
                    self.check_storage_place(head_state, declarator, is_function, stack, misplaced)
                except CParseError as error:
                    error.type_made = True
                    raise
            if misplaced is not None:
                raise not_a_function()
            if name_at in self.kind_errors:
                raise self.error(name_at, self.kind_errors.pop(name_at))
        first = p.slice[1] if len(p) == 3 else None
        node = declarator
        while node is not None and node.get("type") != "Identifier":
            node = node.get("declarator")
        name_at = self.name_offsets.get(id(node))
        if self.in_knr_declarations(p.stack):
            self.allow_parameter_array(declarator)
        if definition and not self.tolerant:
            self.deferred_head = [check]        # (after the parameter declarations: tokens_for_parse)
        else:
            check()
        self.knr_head(declarator, decl["specifiers"], p.stack)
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
                error = self.error(attribute_end, "expected ';' after top level declarator")
                if not self.tolerant:
                    error.cut, error.completion = attribute_end, self.completion_here()
                raise error

    def p_declared_list(self, p):
        """declared_list : first_head
                         | first_head '=' initializer
                         | next_head
                         | next_head '=' initializer"""
        p[0] = p[1]
        p.slice[0].fspec = getattr(p.slice[1], "fspec", None)
        p.slice[0].head_state = getattr(p.slice[1], "head_state", None)
        if len(p) == 4:
            self.typos_corrected(self.start_of(p, 3))       # (an initializer is a full expression; audit9 Z)
            p[0]["declarators"][-1]["initializer"] = p[3]

    def p_initializer_item(self, p):
        """initializer_item : initializer
                            | designators '=' initializer"""
        # (Parser::ParseBraceInitializer corrects each element's typos, its designators' too, once it is read:
        # `(int){u} ?: 1` reports `u` first, `{ [u] = 1 ?: 2 }` the extension; audit9 Z)
        # (TreeTransform takes the value of a designated initializer before its designators: `{ [u] = v }`: `v`)
        self.typos_corrected(self.start_of(p, len(p) - 1))
        self.typos_corrected(self.start_of(p, 1))
        p[0] = p[1] if len(p) == 2 else {"type": "DesignatedInitializer", "designators": p[1], "value": p[3]}

    def p_gnu_designation(self, p):
        """initializer_item : LABEL_NAME ':' initializer
                            | '[' conditional ']' initializer
                            | '[' conditional ELLIPSIS conditional ']' initializer"""
        # (the extension is reported before the initializer is read)
        pending = getattr(self, "pending_undeclared", None)
        hidden = pending is not None and pending[0] >= p.lexpos(1)
        if hidden:
            self.pending_undeclared = None
        p[0] = self.gnu_designation(p)
        if hidden:
            self.pending_undeclared = pending
        self.typos_corrected(self.start_of(p, len(p) - 1))
        self.typos_corrected(p.lexpos(1))

    def gnu_designation(self, p):
        """GNU designations Clang accepts and reports under -pedantic (Parser::ParseInitializerWithPotentialDesignator):
        the old-style field designator `y: 1` (at the name) and an array designator without `=`, `[1] 2` (only one
        designator; at the initializer, where the `=` is missing).  Represented as the written-out forms."""
        if len(p) == 4:
            self.require_gnu(p.lexpos(1), "old-style field designator")
            designator = {"type": "FieldDesignator", "name": p[1]}
            self.positions[id(designator)] = (p.lexpos(1), p.lexpos(1) + len(p[1]))
        else:
            self.require_gnu(p.slice[-1].span[0], "missing '=' in designator")
            designator = {"type": "IndexDesignator", "index": p[2]} if len(p) == 5 else \
                {"type": "IndexDesignator", "index": p[2], "last": p[4]}
            self.positions[id(designator)] = (p.lexpos(1), p.lexpos(len(p) - 2) + 1)
        self.alive.append(designator)
        return {"type": "DesignatedInitializer", "designators": [designator], "value": p[len(p) - 1],
                "gnu_syntax": True}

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
        # (the extension is reported where the `...` is read: range_extension; the second bound is parsed as a
        # constant expression, its typos corrected at its end: `[u ... v] = w` reports `v`; audit9 Z)
        self.typos_corrected(self.start_of(p, 4))
        p[0] = {"type": "IndexDesignator", "index": p[2], "last": p[4]}

    def p_initializer(self, p):
        """initializer : assignment
                       | '{' initializers '}'
                       | '{' initializers ',' '}'"""
        p[0] = p[1] if len(p) == 2 else {"type": "InitializerList", "elements": p[2]}
