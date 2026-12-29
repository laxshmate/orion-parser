"""PLY grammar for preprocessed C translation units."""
import bisect
import itertools
import re
from threading import Lock, local
from types import SimpleNamespace

from ply import lex, yacc
from ply.lex import LexToken

from orionparser.languages.c_family import CFamilyPipeline, CParseError, stack_prefix
from .declarations import DeclarationRules, KR_PENDING, NO_SPECIFIERS
from .lexer import LexicalRules
from .system_headers import SOFT_TYPEDEFS, header_tokens


# Built-ins that take type names: keywords of Clang in every mode (-pedantic-errors accepts them)
_BUILTINS = {"__builtin_va_arg": "BUILTIN_VA_ARG", "__builtin_offsetof": "BUILTIN_OFFSETOF",
             "__builtin_types_compatible_p": "BUILTIN_TYPES_COMPATIBLE",
             "__builtin_convertvector": "BUILTIN_CONVERTVECTOR", "__builtin_vectorelements": "BUILTIN_VECTORELEMENTS",
             "__builtin_bit_cast": "BUILTIN_BIT_CAST"}
# GCC >= 7 knows these types; glibc then uses them, and otherwise typedefs them (`typedef float _Float32;`).
_FLOAT_N = frozenset({"_Float16", "__fp16", "__bf16", "_Float32", "_Float64", "_Float32x", "_Float64x", "_Float128x", "__float128"})
# … of which Clang 18 has these as keywords on x86_64 (in user code of every mode too)
_FLOAT_KEYWORDS = frozenset({"_Float16", "__fp16", "__bf16", "__float128"})


# (keywords in every mode: the C17 ones, Clang's reserved spellings, the builtin types; `typeof` and `asm` are
# keywords only in GNU mode — -fgnu-keywords — and identifiers in strict C17: KRRules.kr_not_name; audit9 Y)
_KR_NOT_NAMES = frozenset(LexicalRules.keywords) | {"__attribute__", "__attribute", "__asm", "__asm__", "__extension__",
                                                    "_Float16", "__fp16", "__bf16", "__float128"}


class _Kind:
    """A grammar symbol known by its type only."""
    __slots__ = ("type",)

    def __init__(self, kind):
        self.type = kind


class JournaledDict(dict):
    """dict that logs each assignment so a failed attempt can be rolled back (tolerant parsing)."""

    def __init__(self, *args):
        super().__init__(*args)
        self.log = []

    def __setitem__(self, key, value):
        self.log.append((key, key in self, self.get(key)))
        super().__setitem__(key, value)

    def mark(self):
        return len(self.log)

    def rollback(self, mark):
        while len(self.log) > mark:
            key, had, old = self.log.pop()
            if had:
                dict.__setitem__(self, key, old)
            else:
                self.pop(key, None)


class JournaledSet(set):
    def __init__(self, *args):
        super().__init__(*args)
        self.log = []

    def add(self, item):
        if item not in self:
            self.log.append(item)
        super().add(item)

    def mark(self):
        return len(self.log)

    def rollback(self, mark):
        while len(self.log) > mark:
            self.discard(self.log.pop())


class CGrammar(DeclarationRules, LexicalRules):
    start = "translation_unit"
    tolerant = False                  # journaled scopes + checkpoints for languages/c/recovery.py
    checkpoint_hook = None            # called with the first token of every external declaration
    lookahead_offset, lookahead_type = 0, None        # (the token read last; before the first one: none)
    assumed_types = frozenset()       # identifiers taken for typedef names (an unknown type)

    def p_block(self, p):
        """block : BLOCK_OPEN items '}'"""
        p[0] = {"type": "CompoundStatement", "items": p[2]}

    def p_items(self, p):
        """items : empty
                 | items statement
                 | items declaration"""
        if len(p) == 2:
            p[0] = []
        else:
            if p[2] is not None and p[2].get("type") == "LocalLabelDeclaration" and any(
                    item.get("type") != "LocalLabelDeclaration" for item in p[1]):
                # GNU: `__label__` only at the start of a block or statement expression (Clang: expected expression)
                raise self.error(self.local_label_offsets.get(id(p[2]), 0), "unexpected '__label__'")
            if self.statement_attributes:
                self.statement_read(self.start_of(p, 2))
            p[1].append(p[2])
            p[0] = p[1]

    def p_gnu_local_labels(self, p):
        """statement : GNU_LABEL local_label_list ';'
           local_label_list : asm_name
                            | local_label_list ',' asm_name"""
        if p.slice[0].type == "statement":
            scope = self.label_scopes[-1] if self.label_scopes else None
            labels = []
            if p.stack[-1].type != "items":
                # (a block item only: the body of `if` …, what follows a label is a statement in Clang's
                # ParseStatement, which begins no such declaration; spec 12.22.17 D2)
                raise self.error(p.lexpos(1), "expected expression")
            for name, offset in p[2]:
                if scope is None:
                    raise self.error(offset, "__label__ outside a block")
                if name in scope:
                    raise self.error(offset, f"reference to {name!r} is ambiguous")
                key = f"{name}@{offset}"
                scope[name] = key
                self.local_labels[key] = offset
                labels.append({"name": name, "key": key})
            p[0] = {"type": "LocalLabelDeclaration", "labels": labels}
            self.local_label_offsets[id(p[0])] = p.lexpos(1)
            for item, (_, offset) in zip(labels, p[2]):
                self.local_label_offsets[id(item)] = offset
        elif len(p) == 2:
            p[0] = [(p[1], p.lexpos(1))]
        else:
            p[0] = p[1] + [(p[3], p.lexpos(3))]

    def label_key(self, name):
        """The label a name refers to here: the innermost `__label__` declaration of it, else the function's."""
        for scope in reversed(self.label_scopes):
            if name in scope:
                return scope[name]
        return name

    def p_statement(self, p):
        """statement : block
                     | optional_expression ';'
                     | RETURN optional_expression ';'
                     | BREAK ';'
                     | CONTINUE ';'"""
        kind = p.slice[1].type
        if kind in ("optional_expression", "RETURN"):
            # (the end of a full expression: `u + ({ v; })` reports `v`; audit9 Z)
            self.typos_corrected(self.start_of(p, 1))
        if kind == "block":
            p[0] = p[1]
        elif kind == "optional_expression":
            p[0] = {"type": "ExpressionStatement", "expression": p[1]}
            annotation = self.c23_fallthrough.get(p.lexpos(2)) if p[1] is None else None
            if annotation is not None:
                p[0]["fallthrough"] = annotation       # `[[fallthrough]];` (audit6 R7, checked in _Flow)
        elif kind == "RETURN":
            p[0] = {"type": "ReturnStatement", "expression": p[2]}
        else:
            enclosing = {"WHILE", "FOR", "DO"} if kind == "CONTINUE" else {"WHILE", "FOR", "DO", "SWITCH"}
            if self.enclosing_control(p.stack, enclosing) is None:
                self.placed_error(p.lexpos(1), _OUTSIDE[p[1]])
            p[0] = {"type": p[1].capitalize() + "Statement"}

    def p_controlled(self, p):
        """controlled : control_scope statement
                      | control_scope declaration"""
        # (the body of `if` / `else` / `while` / `do` / `for` / `switch` may be a declaration: Clang 18 takes one in
        # C, in every mode and without a diagnostic; its scope is the body's own (C17 6.8.4p3, 6.8.5p5) — the
        # ``scope`` of control_scope, which goes with this reduction; spec 12.22.17 D2)
        p[0] = p[2]
        if self.statement_attributes:
            self.statement_read(self.start_of(p, 2))
        p.slice[0].default_offsets = getattr(p.slice[1], "default_offsets", None)

    def p_control_scope(self, p):
        "control_scope :"
        if len(p.stack) > 2 and p.stack[-1].type == ")" and p.stack[-3].type in ("(", ";"):
            # (the condition of `if` `while` `switch`, the last clause of `for`, is a full expression:
            # `if (u) return (v);` reports `u`; audit9 Z)
            self.typos_corrected(p.stack[-3].lexpos)
        p.slice[0].scope = {}
        p.slice[0].control = next(sym.type for sym in reversed(p.stack)
                                  if sym.type in {"IF", "ELSE", "WHILE", "DO", "FOR", "SWITCH"})

    @staticmethod
    def enclosing_control(stack, kinds):
        return next((sym for sym in reversed(stack) if getattr(sym, "control", None) in kinds), None)

    def p_label(self, p):
        """statement : LABEL_NAME ':' statement
                     | CASE conditional ':' statement
                     | DEFAULT ':' statement"""
        if self.statement_attributes:
            self.statement_read(self.start_of(p, len(p) - 1))
        if p.slice[1].type == "LABEL_NAME":
            key = self.label_key(p[1])
            if key in self.labels:
                # (a label is acted on after its statement: `L: { L: ; }` redefines it at the outer one)
                self.placed_error(p.lexpos(1), f"redefinition of label '{p[1]}'")
            self.labels[key] = p.lexpos(1)
            p[0] = {"type": "LabeledStatement", "label": p[1], "body": p[3]}
            if key != p[1]:
                p[0]["key"] = key
        else:
            switch = self.enclosing_control(p.stack, {"SWITCH"})
            if switch is None:
                # (`case` was reported at its `:`, tokens_for_parse; Sema::ActOnDefaultStmt comes after the body)
                self.after_statement(p, self.pedantic_error, p.lexpos(1),
                                     f"'{p[1]}' statement not in switch statement")
            elif p.slice[1].type == "DEFAULT":
                # checked when the switch ends (Clang's ActOnFinishSwitchStmt)
                if not hasattr(switch, "default_offsets"):
                    switch.default_offsets = []
                switch.default_offsets.append(p.lexpos(1))
            p[0] = {"type": "CaseStatement", "test": p[2] if len(p) == 5 else None, "body": p[len(p)-1]}

    def p_gnu_labeled_declaration(self, p):
        """statement : LABEL_NAME ':' declaration
                     | CASE conditional ':' declaration
                     | DEFAULT ':' declaration"""
        # C23, which Clang 18 accepts in C17 as an extension: a label right before a declaration.  It is reported
        # (DiagnoseLabelFollowedByDecl) once the declaration is read and acted on, at its first specifier,
        # before the label itself is acted on (spec 12.22.17 D2).
        self.label_before_declaration(p)
        self.p_label(p)

    def label_before_declaration(self, p):
        """`L: int x;`: Clang's DiagnoseLabelFollowedByDecl, at the declaration's first specifier; the attributes
        before it are a label's (`L: __attribute__((unused)) int x;`), but the declaration's after `case 1:`."""
        start = self.start_of(p, len(p) - 1)
        attributes = None
        if start is None:
            start = self.after_colon
        elif p.slice[1].type != "LABEL_NAME":
            start = (getattr(self, "attribute_starts", None) or {}).get(start, start)
        else:
            attributes = (getattr(self, "attribute_starts", None) or {}).get(start)
        try:
            self.after_statement(p, self.extension_warning, start,
                                 "label followed by a declaration is a C23 extension")
        except CParseError as error:
            if attributes is not None:
                error.later = attributes, start         # (the label's own attributes: acted on with the label)
            raise

    def extension_warning(self, offset, message):
        """An ExtWarn of Clang's: as require_gnu, but `__extension__` does not silence it (spec 12.22.16)."""
        override = self.pragma_override(offset, message)
        if override == "drop" or (override is None and getattr(self, "gnu_extensions", False)) \
                or self.in_system_text(offset):
            return
        self.pedantic_error(offset, message)

    def after_statement(self, p, report, *args):
        """``report(*args)``, an error Clang makes when the statement or declaration the production ``p`` ends with
        has been read and acted on (and after which it goes on): what is wrong inside that comes first — the text up
        to its end, completed, is what source_map._semantic_error_before builds."""
        try:
            report(*args)
        except CParseError as error:
            span = getattr(p.slice[len(p) - 1], "span", None)
            if span is not None and getattr(error, "pedantic", False) and not getattr(error, "pending_flush", False):
                error.process_at = error.cut = span[1]
                error.completion = completion(p.parser, p.parser.statestack)
            raise

    def p_goto(self, p):
        "statement : GOTO LABEL_NAME ';'"
        key = self.label_key(p[2])
        self.goto_targets.setdefault(key, p.lexpos(2))
        p[0] = {"type": "GotoStatement", "label": p[2]}
        if key != p[2]:
            p[0]["key"] = key

    @staticmethod
    def at_external_start(parser, kind="TYPE"):
        """True if, once the parser has reduced for a ``kind`` token, nothing of a new external
        declaration is on the stack yet (only the translation unit so far)."""
        if kind not in parser.action[parser.statestack[-1]]:
            return False
        states = parser.statestack.copy()
        symbols = [symbol.type for symbol in parser.symstack]
        while True:
            action = parser.action[states[-1]].get(kind)
            if action is None:
                return False
            if action >= 0:
                return symbols in (["$end"], ["$end", "translation_unit"])
            rule = parser.productions[-action]
            if rule.len:
                del states[-rule.len:]
                del symbols[-rule.len:]
            states.append(parser.goto[states[-1]][rule.name])
            symbols.append(rule.name)

    def implicit_int_allowed(self, offset=None):
        """C89 implicit int: Clang 18 rejects it in C17 (ext_missing_type_specifier / ext_param_not_declared,
        DefaultError); only the lenient tier (-Wno-error=implicit-int, GNU mode) takes it (spec §12.8), and the
        tolerant analysis (§13), which keeps what it can, as it keeps an undeclared identifier."""
        if getattr(self, "collect_pedantic", None) is not None:
            return True                 # (source_map's ordering pass reads on: the declaration is int's)
        if offset is not None and self.pragma_override(
                offset, "type specifier missing, defaults to 'int'; ISO C99 and later do not support implicit int") == "drop":
            return True                 # (`#pragma clang diagnostic ignored "-Wimplicit-int"`: Clang parses on with int)
        return getattr(self, "gnu_extensions", False) and (getattr(self, "lenient", False) or self.tolerant)

    @staticmethod
    def defer_implicit_int():
        """Implicit int is reported when the declarator ends (Clang acts on it then), not at its first token."""
        return True

    def implicit_int(self, offset, at=None):
        """Clang's ext_missing_type_specifier (DefaultError: Clang parses on with int): reported when the declarator
        is complete — ``at``, the token that completes it — so a constraint error inside the declarator (a
        parameter's) comes first (the CParseError's ``pedantic`` / ``process_at``, source_map's ordering)."""
        try:
            self._implicit_int(offset)
        except CParseError as error:
            error.pedantic = True
            error.process_at = at if at is not None else offset
            if at is not None and not self.tolerant:
                error.cut, error.completion = at, self.completion_here()
            error.implicit_int = not getattr(error, "pending_flush", False)
            # (Sema has not gone past the specifiers of this declarator: its other errors come later; audit9 Z)
            error.unacted = getattr(error, "unacted", frozenset()) | {offset}
            raise

    # What may follow an identifier taken for the name being declared (Clang's isValidAfterIdentifierInDeclarator)
    _AFTER_DECLARED_NAME = frozenset({"[", "(", ")", ";", ",", "=", "{", ":", "GNU_ASM", "C23_ATTRIBUTE"})
    # The parentheses of a type name Clang parses with DSC_type_specifier (ParseTypeName): no implicit int there
    _TYPE_NAME_KEYWORDS = frozenset({"_ATOMIC", "_ALIGNAS", "BUILTIN_OFFSETOF", "BUILTIN_TYPES_COMPATIBLE",
                                     "BUILTIN_BIT_CAST"})

    def unknown_type_name(self, token, following, parser):
        """Clang's Parser::ParseImplicitInt: ``token``, an identifier that names no type, stands where declaration
        specifiers go on and no type specifier came yet.  It is the declared name (the type is int) only if
        ``following`` may follow a declarator's name; else it is taken for a type name Clang does not know,
        reported at once ("unknown type name", or "must use 'struct' tag"); a type name of its own (`_Generic(…, x:
        1)`, `_Atomic(x)`) never has an implicit int (audit9 Zc)."""
        if self.stack_prefix(parser, "NAME") is not None:
            return                          # (an expression may stand here too: no declaration)
        symbols = _symbols_before(parser, "TYPEDEF_NAME")
        begin = None
        if symbols[-1:] == ["modifiers"]:
            begin = parser.symstack[len(symbols) - 1]
            symbols.pop()
        elif symbols[-1:] in (["old_head"], ["implicit_old_head"], ["old_declarations"]):
            return                          # (no declaration specifier: ParseKNRParamDeclarations stops)
        last, before = symbols[-1] if symbols else None, symbols[-2] if len(symbols) > 1 else None
        type_only = last == "ENUM_COLON" or (last == "(" and before in self._TYPE_NAME_KEYWORDS) \
            or (last == "," and before not in ("parameters", "PARAM_OPEN"))
        if not type_only and following is not None and following.type in self._AFTER_DECLARED_NAME \
                and self.attribute_starts.get(following.lexpos, -1) <= token.lexpos \
                and not (following.type == "GNU_ASM" and following.after_attribute is not None
                         and following.after_attribute[0] > token.lexpos):
            return
        self.check_pending_modifier(parser.symstack)
        tag = self.visible_tag(token.value, parser.symstack)
        error = self.attribute_error(parser, token, token.lexpos, f"must use '{tag}' tag to refer to type "
                                     f"'{token.value}'" if tag else f"unknown type name '{token.value}'")
        # (nothing of this declaration is acted on yet: source_map's ordering)
        error.begins = begin.lexpos if begin is not None else token.lexpos
        if last == "ENUM_COLON":            # (`enum s : u`: the tag is acted on once its underlying type is read)
            error.begins = next((sym.lexpos for sym in reversed(parser.symstack) if sym.type == "ENUM"), error.begins)
        raise error

    def visible_tag(self, name, stack):
        """`struct` / `union` / `enum`: the keyword of the visible tag ``name``, else None."""
        key = ("tag", name)
        for symbol in reversed(stack):
            if hasattr(symbol, "scope") and key in symbol.scope:
                return symbol.scope[key]
        return self.file_scope.get(key)

    def _implicit_int(self, offset):
        undeclared = self.undeclared_kr_parameter(offset)
        if undeclared is not None:
            # `f(a, b) char *b; { … }`: Clang reports the parameter that is not declared first (the K&R
            # declarations are finished before the function definition starts: ActOnFinishKNRParamDeclarations)
            raise self.error(undeclared[0], f"parameter '{undeclared[1]}' was not declared, defaults to 'int'; "
                                            f"ISO C99 and later do not support implicit int")
        raise self.error(offset, "type specifier missing, defaults to 'int'; ISO C99 and later do not support "
                                 "implicit int")

    _KR_TOKEN = re.compile(r'(?m)^[ \t]*#[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|[A-Za-z_$][\w$]*|\S')

    def undeclared_kr_parameter(self, offset):
        """For an external declaration starting at ``offset`` with implicit int that is a K&R function definition,
        `f(a, b) char *b; {`, the last parameter of its identifier list its declarations do not declare (Clang reports from the end): (offset,
        name), else None.  (Read from the text: a parameter is declared when its name is a token of the
        declarations before the `{`.)"""
        if self.tolerant:
            return None
        tokens = (m for m in self._KR_TOKEN.finditer(self.source, offset) if not m.group().lstrip().startswith("#"))
        name = next(tokens, None)
        if name is None or not re.fullmatch(r"[A-Za-z_$][\w$]*", name.group()):
            return None
        opening = next(tokens, None)
        if opening is None or opening.group() != "(":
            return None
        parameters = []
        while True:
            item = next(tokens, None)
            if item is None or not re.fullmatch(r"[A-Za-z_$][\w$]*", item.group()):
                return None
            if self.kr_not_name(item.group()):
                # (Clang's isFunctionDeclaratorIdentifierList: a keyword or a type name first is a parameter type
                # list, `f(__int128_t) {` - implicit int; after it, ParseFunctionDeclaratorIdentifierList wants an
                # identifier: "expected identifier" at a keyword, "unexpected type name" at a type name; audit9 Y)
                if not parameters:
                    return None
                if item.group() not in _KR_NOT_NAMES and (item.group() in SOFT_TYPEDEFS or self.is_typedef(
                        item.group(), self._kr_stack())):
                    raise self.error(item.start(), f"unexpected type name '{item.group()}': expected identifier")
                raise self.error(item.start(), "expected identifier")
            parameters.append(item)
            separator = next(tokens, None)
            if separator is None or separator.group() not in (",", ")"):
                return None
            if separator.group() == ")":
                break
        declared, depth, recent = set(), 0, []
        for token in tokens:
            text = token.group()
            if text in (";", ",", "__asm__", "__asm") and not recent:
                return None                     # (`f(a, b);`, `f(a, b) __asm__("g") int a;`: a declaration)
            if text == ")" and not recent:
                continue                        # (`(f(a)) {`)
            tagged = any(word in ("struct", "union", "enum") for word in recent[-2:])
            recent.append(text)
            if text == "{" and depth == 0 and not tagged:
                break
            if text == "__extension__" and depth == 0:
                # (no declaration specifier: Parser::ParseKNRParamDeclarations stops there, the parameters are
                # finished — one not declared yet is reported; audit9 Y)
                break
            if text in ("(", "[") or (text == "{" and tagged) or (text == "{" and depth):
                depth += 1
            elif text in (")", "]", "}"):
                depth -= 1
            elif text in ("{", "}", "=") and depth == 0:
                return None                     # (not a function definition)
            declared.add(text)
        else:
            return None
        # the last one: ActOnFinishKNRParamDeclarations walks the identifier list from its end
        last = next((p for p in self.kr_report_order(parameters) if p.group() not in declared), None)
        return None if last is None else (last.start(), last.group())

    def kr_not_name(self, word):
        """``word`` cannot name a parameter of a K&R identifier list: a keyword of the mode (`typeof` / `asm` only
        in GNU mode) or a visible type name (a typedef, a typedef name Clang predeclares)."""
        gnu = getattr(self, "gnu_extensions", False)
        if word in _KR_NOT_NAMES or (gnu and word in ("typeof", "asm")):
            return True
        from .system_headers import _KEYWORDS
        if word in SOFT_TYPEDEFS:       # (a predeclared typedef name, unless the program declares the name)
            return not self.user_declared(word, self._kr_stack()) or self.is_typedef(word, self._kr_stack())
        return word in _KEYWORDS or self.is_typedef(word, self._kr_stack())

    def _kr_stack(self):
        parser = getattr(self, "_parser", None)
        return parser.symstack if parser is not None else []

    def unexpected(self, offset):
        match = re.match(r"[A-Za-z_$][\w$]*|\S", self.source[offset:offset + 200])
        raise self.error(offset, f"unexpected {match[0] if match else 'end of file'!r}")

    def star_parameter_offset(self, parameters, fallback):
        """Where Clang reports a `[*]` in a function definition's parameter: the first parameter whose declarator
        has one (outside the parameter lists of a declarator inside it), at its name or where the name would be."""
        for param in parameters:
            if param.get("type") != "Parameter":
                continue
            node = param.get("declarator")
            while node is not None and node.get("type") != "Identifier":
                if node.get("type") == "ArrayDeclarator" and node.get("star"):
                    name = self.declarator_name(param["declarator"])
                    if name is None:
                        return self.parameter_offsets.get(id(param), fallback)
                    identifier = param["declarator"]
                    while identifier.get("type") != "Identifier":
                        identifier = identifier["declarator"]
                    span = self.positions.get(id(identifier))
                    return span[0] if span else fallback
                node = node.get("declarator")
        return fallback

    def require_gnu(self, offset, what):
        """A GNU / C23 extension that Clang 18 accepts in C17 and reports only under -pedantic.  The strict parse
        (``gnu_extensions=False``) stands for Clang ``-std=c17 -pedantic-errors`` (spec §12.1): it rejects the
        extension unless Clang would stay silent there too — inside a system header (line marker flag 3) or
        under ``__extension__`` (the operand of the operator, or the declaration it starts)."""
        message = f"GNU extension ({what}) outside GNU mode"
        override = self.pragma_override(offset, message)       # (`#pragma GCC|clang diagnostic`: spec 12.22.5)
        if override == "drop" or (override is None and getattr(self, "gnu_extensions", False)) \
                or self.pedantic_silenced(offset, what):
            return
        self.pedantic_error(offset, message)

    declared_tag = None         # (the last `enum name` that a `;` ends: a declaration, whatever an outer tag of that name is)

    outer_override = None       # (the text is a part of another unit, an attribute's argument: that unit's answer)

    def pragma_override(self, offset, message):
        """"error" / "drop" / None: what the `#pragma GCC|clang diagnostic` before ``offset`` makes of a diagnostic
        (graph/c_diag_pragmas.py)."""
        if self.outer_override is not None:
            return self.outer_override(offset, message)
        cached = getattr(self, "_diag_pragmas", None)
        if cached is None or cached[0] is not self.source:
            from orionparser.graph.c_diag_pragmas import DiagPragmas
            cached = self._diag_pragmas = (self.source, DiagPragmas(self.source))
        return cached[1].override(offset, message) if cached[1] else None

    def pedantic_error(self, offset, message):
        """An extension Clang -pedantic-errors reports and parses all the same: the CParseError is marked
        ``pedantic`` (source_map's ordering then reads on past it, ``collect_pedantic``, to find a constraint
        error Clang's Sema reports before it); while that pass reads, the diagnostic is only collected."""
        found = getattr(self, "collect_pedantic", None)
        if found is not None:
            found.append((offset, message))
            return
        error = self.error(offset, message)
        error.pedantic = True
        # (of an expression: as it is read, though a bit-field's width could end there)
        error.unacted = getattr(error, "unacted", frozenset()) | self.declarators_in_progress(reading=True)
        raise error

    def placed_error(self, offset, message):
        """An error of Sema that Clang goes on after, made as the token now read is met: what is wrong before it in the
        function comes first (`{ int *x = 1.5; } break;`; audit9 Zg)."""
        if self.tolerant:
            raise self.error(offset, message)
        try:
            self.pedantic_error(offset, message)
        except CParseError as error:
            if not getattr(error, "pending_flush", False):
                error.process_at = max(offset, self.lookahead_offset)
            raise

    def default_error(self, offset, message):
        """A DefaultError warning of Clang's parser that no oracle mode turns off: an error, but not in a system
        header (line marker flag 3), where warnings are not reported."""
        flags = getattr(self, "marker_flags", None)
        if flags:
            at = bisect.bisect_right(flags, (offset, 2)) - 1
            if at >= 0 and flags[at][1]:
                return
        raise self.error(offset, message)

    def require_prototype(self, offset, at_once=False):
        """A function declarator without parameters, `()` (C17 6.7.6.3p14): Clang -pedantic-errors reports
        -Wstrict-prototypes at its `(` (spec §12.1.3, the strict mode of the graph analysis; ``strict_prototypes``),
        except in a system header or under ``__extension__``."""
        message = "a function declaration without a prototype is deprecated in all versions of C"
        override = self.pragma_override(offset, message)
        if override == "drop" or self.pedantic_silenced(offset):
            return
        if override is None and (not getattr(self, "strict_prototypes", False) or getattr(self, "gnu_extensions", False)):
            return
        if self.tolerant or at_once:
            self.pedantic_error(offset, message)
        else:
            self.pending_prototypes.append((offset, message))

    def report_prototypes(self, start, name=None):
        """-Wstrict-prototypes of the declarators read from ``start`` on: Sema reports it once it has built the type of
        the declarator that holds them (GetFullTypeForDeclarator, after implicit int and the chunks: `static f()
        int a;`, `int f()[-1];`); audit9 Zc.  Before it, the errors of the chunks themselves (chunk_error): the last
        chunk's first."""
        chunks = [item for item in self.pending_chunks if start is None or item[0] >= start]
        if not self.tolerant and start is not None:
            # (`int x[static 2] 5;`: an array that is not a parameter's outermost one)
            for key, at in list(self.parameter_arrays.items()):
                if at >= start:
                    del self.parameter_arrays[key]
                    chunks.append((at, at, "array qualifiers and static require an outermost parameter array"))
        if chunks:
            self.pending_chunks = [item for item in self.pending_chunks if item not in chunks]
            chunk, offset, message = max(chunks)
            error = self.error(offset, message)
            if not getattr(error, "pending_flush", False) and name is not None:
                error.acted_from = chunk        # (the chunks after it, and what is checked of it before)
                error.unacted = getattr(error, "unacted", frozenset()) | {name}
            raise error
        found = [item for item in self.pending_prototypes if start is None or item[0] >= start]
        self.pending_prototypes = [item for item in self.pending_prototypes if item not in found]
        for offset, message in found:
            try:
                if getattr(self, "collected_checks", None) is not None:
                    raise self.error(offset, message)       # (noted by act_on_declarator)
                self.pedantic_error(offset, message)
            except CParseError as error:
                error.process_at = max(offset, self.lookahead_offset)
                # (its type is built, its attributes are not looked at yet)
                place = name if name is not None else self.parameter_begun(self._parser, start)
                error.unacted = getattr(error, "unacted", frozenset()) | {("later", place)} - {("later", None)}
                raise

    def in_system_text(self, offset):
        """``offset`` is in a system header (line marker flag 3): no warning is reported there."""
        flags = getattr(self, "marker_flags", None)
        at = bisect.bisect_right(flags, (offset, 2)) - 1 if flags else -1
        return at >= 0 and bool(flags[at][1])

    def pedantic_silenced(self, offset, what=None):
        if self.in_system_text(offset):
            return True
        if what in _EXTENSION_WARNINGS:
            return False
        parser = getattr(self, "_parser", None)
        if any(mark[1] < offset and not self.declaration_ended(parser, mark, offset)
               for mark in getattr(self, "extension_marks", None) or ()):
            return True
        return parser is not None and any(symbol.type == "GNU_EXTENSION" for symbol in parser.symstack)

    @staticmethod
    def declaration_ended(parser, mark, offset):
        """The declaration of the extension mark ``mark`` (the height of its first symbol on the parser's stack, its
        offset) is read to its end, the token at ``offset`` is the next one's (it is not reduced yet:
        `__extension__ typedef int T; [[]] int x;`; spec 12.22.22)."""
        stack = parser.symstack[mark[0]:] if parser is not None else ()
        if not stack or stack[-1].type not in (";", "}") or not mark[1] < getattr(stack[-1], "lexpos", -1) < offset:
            return False
        opened = [sym.type for sym in stack if sym.type in ("{", "FUNCTION_OPEN", "}")]
        if stack[-1].type == ";":
            return opened.count("}") == len(opened) - opened.count("}")
        return opened[:-1] == ["FUNCTION_OPEN"]

    def end_extension(self, p):
        """A declaration (external, block item, member, parameter) is reduced: the ``__extension__`` dropped
        before it no longer silences pedantic checks.  (A mark after it, the lookahead's, is the next one's.)  What it
        covered is kept for the graph builder's checks (``extension_silences``; spec 12.22.21)."""
        marks = getattr(self, "extension_marks", None)
        if not marks:
            return
        last = p.slice[-1]
        end = last.lexpos + 1 if isinstance(last, LexToken) else (getattr(last, "span", None) or (0, None))[1]
        kept = []
        while marks and marks[-1][0] >= len(p.stack):
            mark = marks.pop()
            if end is not None and mark[1] >= end:
                kept.append(mark)
            elif end is not None:
                self.positions.setdefault(("extension_spans",), []).append((mark[1], end))
        marks.extend(reversed(kept))

    def p_gnu_case_range(self, p):
        """statement : CASE conditional ELLIPSIS conditional ':' statement
                     | CASE conditional ELLIPSIS conditional ':' declaration"""
        # (the extension is reported where the `...` is read: range_extension; a `case` outside a switch at its `:`)
        if p.slice[6].type == "declaration":
            self.label_before_declaration(p)
        p[0] = {"type": "CaseStatement", "test": p[2], "last": p[4], "body": p[6]}

    def range_extension(self, token, parser):
        """The GNU range at a `...` token, reported as Clang's parser reads it — before anything in the last value,
        a lexical extension of its first token too (`case 1 ... 0b10:`; audit9 Z).  A case range (Parser::
        ParseCaseStatement) after the first value was acted on — Sema::ActOnCaseExpr, its typos corrected:
        `case u ... 2:` the undeclared `u` first; `case 1 ... u:`, `case 1 ... ({ 2; }):` the extension first
        (audit9 Y).  A range designator (Parser::ParseInitializerWithPotentialDesignator) before its element's
        typos are corrected: `{ [u ... 1] = 1 }` the extension first (audit9 Z)."""
        # (called once the parser has shifted the `...`: its first value is reduced, its identifiers looked up)
        symbols = [symbol.type for symbol in parser.symstack[-3:]]
        if symbols == ["CASE", "conditional", "ELLIPSIS"]:
            self.typos_corrected(parser.symstack[-3].lexpos)
            self.require_gnu(token.lexpos, "case range")
        elif symbols == ["[", "conditional", "ELLIPSIS"]:
            self.expression_goes_on = True
            try:
                self.require_gnu(token.lexpos, "range designator")
            finally:
                self.expression_goes_on = False

    def p_gnu_conditional(self, p):
        "conditional : logical_or '?' ':' conditional"
        # (the extension is reported where the `:` is read: tokens_for_parse)
        p[0] = {"type": "ConditionalExpression", "test": p[1], "consequent": None, "alternate": p[4]}

    def p_gnu_types_compatible(self, p):
        "primary : BUILTIN_TYPES_COMPATIBLE '(' type_name ',' type_name ')'"
        p[0] = {"type": "BuiltinExpression", "name": p[1], "arguments": [p[3], p[5]]}

    def p_gnu_computed_goto(self, p):
        "statement : GOTO '*' expression ';'"
        # (the extension is reported where the `*` is read: tokens_for_parse)
        self.typos_corrected(self.start_of(p, 3))
        p[0] = {"type": "GNUComputedGoto", "target": p[3]}

    # -- GNU asm (https://gcc.gnu.org/onlinedocs/gcc/Extended-Asm.html, Basic Asm) ----------------------------
    # `asm-keyword asm-qualifiers ( template [: outputs [: inputs [: clobbers [: goto-labels]]]] ) ;`
    # The keyword token GNU_ASM comes from the header adapter (`__asm__` / `__asm`, in system headers or GNU
    # mode) or from tokens_for_parse (`asm`, GNU mode only); it reaches the parser only where a statement or an
    # external declaration may start (an asm label of a declarator is dropped before).
    def p_gnu_asm_statement(self, p):
        "statement : GNU_ASM asm_qualifiers '(' asm_body ')' ';'"
        qualifiers = p[2]
        body = p[4]
        # the parser's checks: ordinary string literals, in the order written
        self.check_plain_literal(body["template"])
        for operand in body["outputs"] + body["inputs"]:
            self.check_plain_literal(operand["constraint"])
        for clobber in body["clobbers"]:
            self.check_plain_literal(clobber)
        p[0] = {"type": "GNUAsmStatement", "keyword": p[1], "qualifiers": qualifiers, **body}
        if self.defer_asm:
            # (Sema::ActOnGCCAsmStmt, one operand after the other: the graph builder's check_asm, which knows the
            # types; spec 12.22.21)
            self.positions[("asm", id(p[0]))] = {
                "end": p.lexpos(5) + 1, "template": self.literal_spot(body["template"])[0],
                "operands": [self.asm_spots.get(id(o), (0, 0)) for o in body["outputs"] + body["inputs"]],
                "clobbers": [self.literal_spot(c)[0][0] for c in body["clobbers"]],
                # (an `asm goto` with a `:` and no labels: where the fourth `:` is expected)
                "missing": p.lexpos(5) if "goto" in qualifiers and not body["basic"] and body["labels"] is None
                else None,
                "labels": self.asm_spots.get(id(body["labels"]), ())}
        else:
            self.check_asm(body)
        keys = [self.label_key(name) for name in body["labels"] or ()]
        if keys != list(body["labels"] or ()):
            p[0]["label_keys"] = keys

    def p_gnu_asm_external(self, p):
        "external : GNU_ASM '(' string_literal ')' ';'"
        self.asm_strings[id(p[3])] = p.slice[3].part_offsets
        self.check_plain_literal(p[3])
        p[0] = {"type": "GNUFileScopeAsm", "keyword": p[1], "template": p[3]}

    # What Clang checks without knowing the target, in Clang's order (the parser, then Sema::ActOnGCCAsmStmt), each
    # error at the place Clang gives: ordinary string literals; the output constraints
    # (TargetInfo::validateOutputConstraint) and lvalues; the input constraints (validateInputConstraint: matching
    # constraints by number or [name]); the clobbers; the operand references of the template
    # (GCCAsmStmt::AnalyzeAsmString); one input per tied output; the number of alternatives; unique operand and
    # label names.  The constraint letters and register names of a target, and what needs types (a const or bit-field
    # output, an enumerator or function as output), are not checked: spec §12.8.1.
    def literal_spot(self, literal):
        """(offsets of the parts, offset of the token after the literal) of a string literal node of an asm."""
        offsets = self.asm_strings.get(id(literal), [0])
        last = offsets[-1] + len(literal["parts"][-1])
        return offsets, re.compile(r"\s*").match(self.source, last).end()

    def check_plain_literal(self, literal):
        for part in literal["parts"]:
            if part[:part.index('"')]:
                self.plain_string(part, self.literal_spot(literal)[1])

    defer_asm = False           # (the parse of a unit whose graph is built with the checks on)

    def check_asm(self, body):
        """The checks of an asm statement that need no types, for a parse without the graph builder's checks (the
        tolerant analysis, a plain parse)."""
        spots = self.asm_spots
        outputs, inputs = body["outputs"], body["inputs"]
        infos = []
        for operand in outputs:
            at, expression_at = spots.get(id(operand), (0, 0))
            constraint = _constraint_text(operand["constraint"])
            info = _output_constraint(constraint)
            if info is None:
                raise self.error(at, f"invalid output constraint {constraint!r} in asm")
            infos.append(info)
            expression = operand["expression"]
            if expression["type"] == "CastExpression":
                continue        # (the graph builder's check_asm_operands: its place depends on the types)
            if not _lvalue_shape(expression):
                raise self.error(expression_at, "invalid lvalue in asm output")
        names = [o["name"] for o in outputs]
        tied = {}
        for operand in inputs:
            at, expression_at = spots.get(id(operand), (0, 0))
            constraint = _constraint_text(operand["constraint"])
            target = _input_constraint(constraint, infos, names)
            if target is False:
                raise self.error(at, f"invalid input constraint {constraint!r} in asm")
            if target is not None:
                tied.setdefault(target, []).append(expression_at)
        for clobber in body["clobbers"]:
            if _constraint_text(clobber) == "":
                raise self.error(self.literal_spot(clobber)[0][0], "unknown register name '' in asm")
        labels = body["labels"] or []
        operand_names = {o["name"] for o in outputs + inputs if o["name"] is not None} | set(labels)
        if not body["basic"]:
            count = len(outputs) + len(inputs) + len(labels) + sum(1 for info in infos if info["readwrite"])
            chars, offsets = _literal_chars(body["template"], self.literal_spot(body["template"])[0])
            problem = _asm_template_problem(chars, count, operand_names)
            if problem:
                message, index = problem
                raise self.error(offsets[min(index, len(offsets) - 1)] if offsets else 0, message)
        for target, places in tied.items():
            if len(places) > 1:
                raise self.error(places[1], f"more than one input constraint matches the same output '{target}'")
        alternatives = None
        for operand in outputs + inputs:
            count = _constraint_text(operand["constraint"]).count(",") + 1
            if alternatives is None:
                alternatives = count
            elif count != alternatives:
                raise self.error(spots.get(id(operand), (0, 0))[1],
                                 f"asm constraint has an unexpected number of alternatives: {alternatives} vs {count}")
        seen = set()
        for operand in outputs + inputs:
            if operand["name"] is not None:
                if operand["name"] in seen:
                    raise self.error(spots.get(id(operand), (0, 0))[1],
                                     f"duplicate use of asm operand name {operand['name']!r}")
                seen.add(operand["name"])
        for label, offset in zip(labels, spots.get(id(body["labels"]), [0] * len(labels))):
            if label in seen:
                raise self.error(offset, f"duplicate use of asm operand name {label!r}")
            seen.add(label)

    def p_asm_qualifiers(self, p):
        """asm_qualifiers : empty
                          | asm_qualifiers QUALIFIER
                          | asm_qualifiers FUNCTION_SPEC
                          | asm_qualifiers GOTO"""
        if len(p) == 2:
            p[0] = []
            return
        word = p[2]
        if word not in ("volatile", "inline", "goto"):
            raise self.error(p.lexpos(2), f"{word!r} is not an asm qualifier")
        if word in p[1]:
            raise self.error(p.lexpos(2), f"duplicate asm qualifier {word!r}")
        p[0] = p[1] + [word]

    def p_asm_body(self, p):
        """asm_body : string_literal
                    | string_literal ':' asm_operands
                    | string_literal ':' asm_operands ':' asm_operands
                    | string_literal ':' asm_operands ':' asm_operands ':' asm_clobbers
                    | string_literal ':' asm_operands ':' asm_operands ':' asm_clobbers ':' asm_labels"""
        n = len(p)
        self.asm_strings[id(p[1])] = p.slice[1].part_offsets
        # (Parser::ParseAsmStatement: with `goto` and a `:`, the labels must be there (check_asm) — `asm goto("…")` is taken —,
        # without it a fourth `:` is not the `)` expected)
        goto = len(p.stack) > 1 and isinstance(p.stack[-2].value, list) and "goto" in p.stack[-2].value
        if n > 8 and not goto:
            raise self.error(p.lexpos(8), "expected ')'")
        p[0] = {"template": p[1], "basic": n == 2,
                "outputs": p[3] if n > 2 else [], "inputs": p[5] if n > 4 else [],
                "clobbers": p[7] if n > 6 else [], "labels": p[9] if n > 8 else None}

    def p_asm_operands(self, p):
        """asm_operands : empty
                        | asm_operand_list
           asm_operand_list : asm_operand
                            | asm_operand_list ',' asm_operand"""
        if len(p) == 2:
            p[0] = [] if p[1] is None else (p[1] if isinstance(p[1], list) else [p[1]])
        else:
            p[1].append(p[3])
            p[0] = p[1]

    def p_asm_operand(self, p):
        """asm_operand : string_literal '(' expression ')'
                       | '[' asm_name ']' string_literal '(' expression ')'"""
        if len(p) == 5:
            p[0] = {"type": "GNUAsmOperand", "name": None, "constraint": p[1], "expression": p[3]}
        else:
            p[0] = {"type": "GNUAsmOperand", "name": p[2], "constraint": p[4], "expression": p[6]}
        opening = p.lexpos(len(p) - 3)          # the `(` before the expression
        self.typos_corrected(self.start_of(p, len(p) - 2))      # (CorrectDelayedTyposInExpr of each operand)
        match = re.compile(r"\s*").match(self.source, opening + 1)
        self.asm_spots[id(p[0])] = (p.lexpos(len(p) - 4), match.end())
        self.asm_strings[id(p[len(p) - 4])] = p.slice[len(p) - 4].part_offsets

    def p_asm_clobbers(self, p):
        """asm_clobbers : empty
                        | asm_clobber_list
           asm_clobber_list : string_literal
                            | asm_clobber_list ',' string_literal"""
        if len(p) == 2:
            if p[1] is None:
                p[0] = []
            elif p.slice[1].type == "string_literal":
                self.asm_strings[id(p[1])] = p.slice[1].part_offsets
                p[0] = [p[1]]
            else:
                p[0] = p[1]
        else:
            self.asm_strings[id(p[3])] = p.slice[3].part_offsets
            p[1].append(p[3])
            p[0] = p[1]

    def p_asm_labels(self, p):
        """asm_labels : asm_label_list
           asm_label_list : asm_name
                          | asm_label_list ',' asm_name"""
        if p.slice[0].type == "asm_labels":
            p[0] = p[1]
            self.asm_spots[id(p[1])] = p.slice[1].label_offsets
            return
        offset = p.lexpos(len(p) - 1)
        name = p[len(p) - 1]
        self.goto_targets.setdefault(self.label_key(name), offset)
        if len(p) == 2:
            p[0] = [name]
            p.slice[0].label_offsets = [offset]
        else:
            p[1].append(name)
            p[0] = p[1]
            p.slice[0].label_offsets = p.slice[1].label_offsets + [offset]

    def p_asm_name(self, p):
        """asm_name : NAME
                    | TYPEDEF_NAME"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = p[1]

    def p_gnu_label_address(self, p):
        "primary : AND LABEL_NAME"
        self.require_gnu(p.lexpos(1), "label address")
        key = self.label_key(p[2])
        self.goto_targets.setdefault(key, p.lexpos(2))
        p[0] = {"type": "GNULabelAddress", "label": p[2]}
        if key != p[2]:
            p[0]["key"] = key

    def p_gnu_empty_compound_literal(self, p):
        "postfix : '(' type_name ')' '{' '}'"
        self.require_gnu(p.lexpos(4), "empty initializer")
        p[0] = {"type": "CompoundLiteral", "target": p[2], "elements": []}

    def p_switch(self, p):
        "statement : SWITCH '(' expression ')' controlled"
        defaults = list(getattr(p.slice[5], "default_offsets", None) or ())     # (as they are read to their end)
        if len(defaults) > 1:
            # Clang walks the labels last to first and reports the first default it meets after another one:
            # the last default but one, each added once its statement is read (ActOnFinishSwitchStmt)
            self.placed_error(defaults[-2], "multiple default labels in one switch")     # (ActOnFinishSwitchStmt)
        p[0] = {"type": "SwitchStatement", "test": p[3], "body": p[5]}

    def p_if(self, p):
        """statement : IF '(' expression ')' controlled %prec IF
                     | IF '(' expression ')' controlled ELSE controlled"""
        p[0] = {"type": "IfStatement", "test": p[3], "consequent": p[5], "alternate": p[7] if len(p) == 8 else None}

    def p_loop(self, p):
        """statement : WHILE '(' expression ')' controlled
                     | DO controlled WHILE '(' expression ')' ';'"""
        if p.slice[1].type == "DO":
            self.typos_corrected(p.lexpos(4))
        if p.slice[1].type == "WHILE":
            p[0] = {"type": "WhileStatement", "test": p[3], "body": p[5]}
        else:
            p[0] = {"type": "DoWhileStatement", "test": p[5], "body": p[2]}

    def p_for(self, p):
        """statement : FOR '(' for_init optional_expression ';' optional_expression ')' controlled
           for_init : declaration
                    | optional_expression ';'"""
        if p.slice[0].type == "for_init":
            if len(p) == 3:
                self.typos_corrected(self.start_of(p, 1))
            p[0] = p[1]
            if p[1] is not None and p[1].get("type") == "StaticAssertion":
                # C17 6.8.5p3 wants a declaration of objects there; Clang 18 rejects `_Static_assert` in every mode
                # ("expected identifier or '('", at the keyword)
                raise self.error(self.static_assert_offsets.get(id(p[1]), 0), "expected identifier or '('")
            if p[1] is not None and p[1].get("type") == "Declaration":
                found = self.for_declaration_error(p[1])
                if found is not None and self.tolerant:
                    raise self.error(*found)
                p.slice[0].for_error = found
        else:
            p[0] = {"type": "ForStatement", "init": p[3], "test": p[4], "update": p[6], "body": p[8]}
            found = getattr(p.slice[3], "for_error", None)
            if found is not None:           # (Sema::ActOnForStmt, once the whole statement is read)
                self.after_statement(p, self.pedantic_error, *found)

    def for_declaration_error(self, declaration):
        """(offset, message) if the first clause of a `for` declares what is no variable of its own (C17 6.8.5p3), or
        None."""
        if not declaration["declarators"]:
            # (specifiers alone: a tag they declare or name is a declaration of no variable — at the tag, or at
            # the keyword of one without; `for (int;;)` declares nothing, a warning reported before)
            at = self.tag_place(declaration["specifiers"])
            return (at, "non-variable declaration in 'for' loop") if at is not None else None
        storage = self.storage_classes(declaration["specifiers"])
        if "typedef" in storage:
            return self.declared_name_offset, "non-variable declaration in 'for' loop"
        if "static" in storage or "extern" in storage:
            return self.declared_name_offset, "declaration of non-local variable in 'for' loop"
        if "_Thread_local" in storage and getattr(self, "collect_pedantic", None) is None:
            raise self.error(self.declared_name_offset, "'_Thread_local' variables must have global storage")
        return None

    def tag_place(self, specifiers):
        """Where the tag of a struct / union / enum specifier among ``specifiers`` stands (its keyword when it has
        none), or None."""
        for spec in specifiers:
            if isinstance(spec, dict) and spec.get("type") in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier"):
                span = (getattr(self, "positions", None) or {}).get(id(spec))
                if span is None:
                    return self.declared_name_offset
                if spec.get("tag"):
                    found = re.compile(r"\b" + re.escape(spec["tag"]) + r"\b").search(self.source, span[0] + 4)
                    return found.start() if found is not None else span[0]
                return span[0]
        return None

    def p_optional(self, p):
        """optional_expression : empty
                               | expression
           optional_assignment : empty
                               | assignment"""
        p[0] = p[1]

    def p_empty(self, p):
        "empty :"
        p[0] = None

    def p_expression(self, p):
        """expression : assignment
                      | expression ',' assignment"""
        p[0] = p[1] if len(p) == 2 else {"type": "CommaExpression", "left": p[1], "right": p[3]}

    def p_assignment(self, p):
        """assignment : conditional
                      | conditional '=' assignment
                      | conditional ASSIGN_OP assignment"""
        # (any conditional expression on the left, as Clang parses it: one that is not an lvalue is a semantic
        # error — "expression is not assignable", "assignment to cast is illegal" — not a syntax error)
        p[0] = p[1] if len(p) == 2 else {"type": "AssignmentExpression", "operator": p[2], "left": p[1], "right": p[3]}

    def p_conditional(self, p):
        """conditional : logical_or
                       | logical_or '?' expression ':' conditional"""
        p[0] = p[1] if len(p) == 2 else {"type": "ConditionalExpression", "test": p[1], "consequent": p[3], "alternate": p[5]}

    def p_binary(self, p):
        """logical_or : logical_and
                      | logical_or OR logical_and
           logical_and : bit_or
                       | logical_and AND bit_or
           bit_or : bit_xor
                  | bit_or '|' bit_xor
           bit_xor : bit_and
                   | bit_xor '^' bit_and
           bit_and : equality
                   | bit_and '&' equality
           equality : relation
                    | equality EQUAL relation
           relation : shift
                    | relation '<' shift
                    | relation '>' shift
                    | relation COMPARE shift
           shift : additive
                 | shift SHIFT additive
           additive : multiplicative
                    | additive '+' multiplicative
                    | additive '-' multiplicative
           multiplicative : cast
                          | multiplicative '*' cast
                          | multiplicative '/' cast
                          | multiplicative '%' cast"""
        p[0] = p[1] if len(p) == 2 else {"type": "BinaryExpression", "operator": p[2], "left": p[1], "right": p[3]}

    def p_cast(self, p):
        """cast : unary
                | '(' type_name ')' cast"""
        if len(p) == 5:
            self.typos_corrected(p.lexpos(3))
        p[0] = p[1] if len(p) == 2 else {"type": "CastExpression", "target": p[2], "operand": p[4]}

    def p_unary(self, p):
        """unary : postfix
                 | INC cast
                 | DEC cast
                 | '+' cast
                 | '-' cast
                 | '*' cast
                 | '&' cast
                 | '!' cast
                 | '~' cast
                 | SIZEOF unary
                 | SIZEOF '(' type_name ')'
                 | _ALIGNOF '(' type_name ')'
                 | _ALIGNOF unary"""
        if len(p) == 3 and p.slice[1].type == "_ALIGNOF":
            # GNU: `_Alignof` of an expression (Clang's ext_alignof_expr, pedantic: at the keyword)
            self.require_gnu(p.lexpos(1), "'_Alignof' applied to an expression")
        if len(p) == 2:
            p[0] = p[1]
        else:
            p[0] = {"type": "UnaryExpression", "operator": p[1], "operand": p[len(p)-2] if len(p) == 5 else p[2],
                    "prefix": True}

    def p_gnu_real(self, p):
        "unary : GNU_REAL cast"
        # (the token exists only in GNU mode and system headers: the header adapter makes it)
        p[0] = {"type": "UnaryExpression", "operator": p[1], "operand": p[2], "prefix": True}

    def p_gnu_extension(self, p):
        "unary : GNU_EXTENSION cast"
        p[0] = {"type": "UnaryExpression", "operator": "__extension__", "operand": p[2], "prefix": True}

    _DECLARATION_START = frozenset({"TYPE", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC", "STRUCT", "UNION",
                                    "ENUM", "_ALIGNAS", "_ATOMIC", "_STATIC_ASSERT", "GNU_TYPEOF"})

    def check_extension_in_parameters(self, token, parser):
        """`__extension__` where a parameter starts: no declaration specifier of Clang's (only an external
        declaration, a block item, a member or an expression may start with it) - "expected parameter declarator"
        in a parameter type list, "expected identifier" after a `,` of a K&R identifier list; audit9 Y."""
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        if not kinds:
            return
        if kinds[-1] == "PARAM_OPEN":
            raise self.error(token.lexpos, "expected parameter declarator")
        if kinds[-1] == "," and len(kinds) > 2:
            if kinds[-2] == "identifiers" and kinds[-3] == "PARAM_OPEN":
                raise self.error(token.lexpos, "expected identifier")
            if kinds[-2] == "parameters" and kinds[-3] == "PARAM_OPEN":
                raise self.error(token.lexpos, "expected parameter declarator")
            if kinds[-2] == "declared_list" and self.in_knr_declarations(parser.symstack[:-2]):
                raise self.error(token.lexpos, "expected identifier or '('")
        self.not_a_parameter_declaration(token, parser)

    def not_a_parameter_declaration(self, token, parser):
        """``token`` (`__extension__`, `[[`) cannot start a parameter declaration of a K&R definition nor its body
        (Clang's isDeclarationSpecifier): "expected function body after function declarator"; audit9 Z."""
        if self.tolerant:
            return
        if self.knr_function is not None:
            if self.knr_between_declarations(parser):
                self.knr_undeclared(parser, token.lexpos)
                raise self.no_function_body(parser, token, self.knr_function)
        elif token.type == "GNU_EXTENSION" and self.stack_prefix(parser, "FUNCTION_OPEN") is not None \
                and self.reading_function_declarator(parser):
            raise self.no_function_body(parser, token, self.declarator_read(parser)[1])

    def no_function_body(self, parser, token, name_at):
        """The error at ``token`` after the declarator of the function whose name is at ``name_at``: Sema has not acted
        on it, its attributes are not looked at (`int f(a) __attribute__((aligned(3))) __extension__ int a;`; spec
        12.22.22)."""
        error = self.attribute_error(parser, token, token.lexpos, "expected function body after function declarator")
        if not getattr(error, "pending_flush", False):
            error.unacted = getattr(error, "unacted", frozenset()) | {name_at}
        return error

    def gnu_extension_run(self, token, tokens, parser):
        """A run of ``__extension__`` (GNU mode only; the header adapter drops them in strict C17).

        As in Clang: where an expression cannot start (file scope, a member list, a parameter list) the
        markers are dropped; at the start of a block item they are dropped before a declaration, and
        otherwise the first one is the unary operator ``__extension__`` (Clang consumes the rest of the
        run, ParseExpressionWithLeadingExtension); inside an expression every one is an operator.
        Returns the next token to process and the (possibly extended) token stream."""
        import itertools
        run = [token]
        following = next(tokens, None)
        while following is not None and following.type == "GNU_EXTENSION":
            run.append(following)
            following = next(tokens, None)
        keep, listed = [], []
        if following is not None and following.type == "C23_ATTRIBUTE" and not self.tolerant:
            block = self.stack_prefix(parser, "RETURN") is not None \
                and parser.symstack[-1].type not in (":", "ELSE", "DO", "control_scope", ")", "(")
            if block or self.at_external_start(parser):
                # (a block item, `__extension__ [[]] int x;`: ParseCompoundStatementBody reads the attributes after the
                # `__extension__`, which does not silence them, then a declaration or an expression; at file scope
                # they are specifiers; audit9 Zg)
                if block and self.c23_extension(following):
                    self.pedantic_error(following.lexpos, "[[]] attributes are a C23 extension")
                following.after_extension = True
                while following is not None and following.type == "C23_ATTRIBUTE":
                    listed.append(following)
                    following = next(tokens, None)
                starts = following is not None and (
                    following.type in self._DECLARATION_START
                    or (following.type == "NAME" and self.is_typedef(following.value, parser.symstack)))
                if block and not starts:
                    listed = []                 # (an expression: they are read and dropped)
        if not listed and not self.tolerant and self.stack_prefix(parser, "RETURN") is None \
                and self.stack_prefix(parser, "TYPEDEF_NAME") is not None:
            symbols = _symbols_before(parser, "TYPEDEF_NAME")
            place = "type" if symbols[-2:] == ["_ALIGNAS", "("] else self.specifiers_place(
                [_Kind(kind) for kind in symbols])
            if place == "type only":
                raise self.error(token.lexpos, "expected a type")
            if place in ("type", "block") and self.stack_prefix(parser, "GNU_EXTENSION") is not None:
                keep = run              # (`(__extension__ int)1`, `for (__extension__ int i;;)`: the operator)
        if not keep and not listed and self.stack_prefix(parser, "GNU_EXTENSION") is not None:
            if self.stack_prefix(parser, "STORAGE") is not None:      # the start of a block item or of a body
                # (Clang reads `__extension__` before a declaration only at a block item, ParseCompoundStatement-
                # Body; the body of `if` …, what follows a label and the first clause of `for` begin an expression)
                before = parser.symstack[-1].type
                declaration = before not in (":", "ELSE", "DO", "control_scope", ")", "(") and following is not None and (
                    following.type in self._DECLARATION_START
                    or (following.type == "NAME" and self.is_typedef(following.value, parser.symstack)))
                keep = [] if declaration else run[:1]
            else:
                keep = run
        for item in keep:
            item.decided = True
        if not keep:
            # dropped before a declaration (or where no expression can start): it silences the pedantic
            # checks of that declaration (Clang -pedantic-errors), until the declaration is reduced
            start = _stack_height(parser, "TYPE")
            if start is not None:
                self.extension_marks.append((start, token.lexpos))
        rest = keep + listed + ([following] if following is not None else [])
        tokens = itertools.chain(rest, tokens)
        return next(tokens, None), tokens

    def p_compound_literal(self, p):
        """postfix : '(' type_name ')' '{' initializers '}'
                   | '(' type_name ')' '{' initializers ',' '}'"""
        p[0] = {"type": "CompoundLiteral", "target": p[2], "elements": p[5]}

    def p_postfix(self, p):
        """postfix : primary
                   | postfix '[' expression ']'
                   | postfix '(' ')'
                   | postfix '(' arguments ')'
                   | postfix '.' MEMBER_NAME
                   | postfix ARROW MEMBER_NAME
                   | postfix INC
                   | postfix DEC"""
        if len(p) == 2:
            p[0] = p[1]
        elif len(p) == 3:
            p[0] = {"type": "UnaryExpression", "operator": p[2], "operand": p[1], "prefix": False}
        elif p[2] == "[":
            # (the base's typos too — `u[0] ?: 1`, `__builtin_shufflevector(a, u, 0, 1, 2, 3)[0] ?: 1`: the
            # undeclared `u` first; not those before the base — `v + p[0] ?: 1`: the extension first; audit9 Y, Z)
            self.typos_corrected(self.start_of(p, 1), p.lexpos(4))
            p[0] = {"type": "SubscriptExpression", "base": p[1], "index": p[3]}
        elif p[2] == "(":
            p[0] = {"type": "CallExpression", "callee": p[1], "arguments": p[3] if len(p) == 5 else []}
        else:
            p[0] = {"type": "MemberExpression", "operator": p[2], "base": p[1], "member": p[3]}

    def p_gnu_statement_expression(self, p):
        "primary : '(' GNU_BLOCK_OPEN items '}' ')'"
        p[0] = {"type": "GNUStatementExpression", "body": {"type": "CompoundStatement", "items": p[3]}}

    def p_gnu_typeof(self, p):
        """type_specifier : GNU_TYPEOF '(' expression ')'
                          | GNU_TYPEOF '(' type_name ')'"""
        p.set_lexpos(0, p.lexpos(1))
        if p.slice[3].type == "expression":
            # (Parser::ParseTypeofSpecifier corrects the operand's typos: `sizeof(__typeof__(u)) ?: 1` reports `u`
            # first; audit9 Z)
            self.typos_corrected(p.lexpos(1), specifier=p.lexpos(1))
        p[0] = {"type": "GNUTypeof", "operand": p[3]}

    def p_builtin(self, p):
        """primary : BUILTIN_VA_ARG '(' assignment ',' type_name ')'
                   | BUILTIN_CONVERTVECTOR '(' assignment ',' type_name ')'
                   | BUILTIN_OFFSETOF '(' type_name ',' offset_member ')'"""
        p[0] = {"type": "BuiltinExpression", "name": p[1], "arguments": [p[3], p[5]]}
        if p.slice[1].type == "BUILTIN_CONVERTVECTOR":
            self.convertvector_type(p)
        if p.slice[1].type == "BUILTIN_OFFSETOF":
            for spec in p[3]["specifiers"]:
                if isinstance(spec, dict) and spec.get("members") is not None and id(spec) in self.aggregate_offsets:
                    # Clang -pedantic-errors: "defining a type within '__builtin_offsetof' is a Clang extension"
                    self.require_gnu(self.aggregate_offsets[id(spec)], "type defined in __builtin_offsetof")

    def offsetof_definition(self, parser, previous_token):
        """A struct / union / enum defined in the type name of `__builtin_offsetof` (Clang -pedantic-errors:
        "defining a type within '__builtin_offsetof' is a Clang extension", at the tag name, else the keyword):
        reported as Sema::ActOnTag acts on the definition's `{`, before anything inside it or later
        (`__builtin_offsetof(struct { int a[u]; }, a)`; audit9 Z)."""
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        if "BUILTIN_OFFSETOF" not in kinds:
            return
        at = len(kinds) - 1 - kinds[::-1].index("BUILTIN_OFFSETOF")
        if kinds[at + 1:at + 2] != ["("] or any(k in ("{", ",", "(", ")") for k in kinds[at + 2:]):
            return
        self.require_gnu(previous_token.lexpos, "type defined in __builtin_offsetof")

    def convertvector_type(self, p):
        """Sema::ActOnConvertVectorExpr checks `__builtin_convertvector(e, T)` as the `)` is read, before the typos
        of ``e`` are corrected — an operand with an undeclared identifier is dependent and only the type is checked:
        a type that is surely no vector (no typedef name, no attribute, no typeof; or a pointer, array or function)
        is reported at the builtin before the identifier (`__builtin_convertvector(u, int) ?: 1`; audit9 Z).
        Without such an identifier the graph builder checks both (check_convertvector)."""
        pending = getattr(self, "pending_undeclared", None)
        operand = getattr(p.slice[3], "span", None)
        target = getattr(p.slice[5], "span", None)
        if pending is None or pending[2] or operand is None or target is None \
                or not operand[0] <= pending[0] < operand[1]:
            return
        text = self.source[target[0]:target[1]]
        if re.search(r"__attribute__|typeof|_Atomic|__auto_type", text):
            return
        if p[5].get("declarator") is None and any(
                isinstance(spec, dict) and spec.get("type") == "TypedefName" for spec in p[5].get("specifiers") or ()):
            return
        raise CParseError(self.source, p.lexpos(1), "second argument to __builtin_convertvector must be of vector "
                                                    "type")

    def p_builtin_bit_cast(self, p):
        "primary : BUILTIN_BIT_CAST '(' type_name ',' expression ')'"
        # (Clang's BuiltinBitCastExpr, a keyword in C too: the type, then the operand — audit9 U)
        p[0] = {"type": "BuiltinExpression", "name": p[1], "arguments": [p[3], p[5]]}

    def p_builtin_vectorelements(self, p):
        """primary : BUILTIN_VECTORELEMENTS '(' type_name ')'
                   | BUILTIN_VECTORELEMENTS unary"""
        # (Clang 18's UnaryExprOrTypeTrait: the number of elements of a vector type, or of an expression's - a
        # parenthesized one or not, as sizeof's; audit9 Z)
        p[0] = {"type": "BuiltinExpression", "name": p[1], "arguments": [p[3] if len(p) == 5 else p[2]]}

    def p_offset_member(self, p):
        """offset_member : MEMBER_NAME
                         | offset_member '.' MEMBER_NAME
                         | offset_member '[' expression ']'"""
        if len(p) == 2:
            p[0] = {"type": "Identifier", "name": p[1]}
        elif p[2] == ".":
            p[0] = {"type": "MemberExpression", "base": p[1], "member": p[3], "operator": "."}
        else:
            p[0] = {"type": "SubscriptExpression", "base": p[1], "index": p[3]}

    def p_generic(self, p):
        "primary : _GENERIC '(' assignment generic_control ',' associations ')'"
        # (and those of the associations' expressions once the selection is read: `_Generic(p, int: u) ?: 1`)
        self.typos_corrected(p.lexpos(1))
        p[0] = {"type": "GenericSelection", "expression": p[3], "associations": p[6]}

    def p_generic_control(self, p):
        "generic_control :"
        # (Parser::ParseGenericSelectionExpression corrects the typos of the controlling expression once it is
        # read: an undeclared identifier in it comes before anything in the associations or after the `)` —
        # `_Generic(u, int: 1) ?: 1`; audit9 Y)
        self.typos_corrected(p.stack[-2].lexpos)
        p[0] = None

    def p_association(self, p):
        """association : type_name ':' assignment
                       | DEFAULT ':' assignment"""
        p.set_lexpos(0, p.lexpos(1))
        self.typos_corrected(self.start_of(p, 3))       # (each association's: ParseGenericSelectionExpression)
        p[0] = {"type": "GenericAssociation", "target": None if p.slice[1].type == "DEFAULT" else p[1],
                "expression": p[3]}

    def p_primary(self, p):
        """primary : NAME
                   | NUMBER
                   | CHARACTER
                   | string_literal
                   | '(' expression ')'"""
        if len(p) == 4:
            self.typos_corrected(p.lexpos(1), p.lexpos(3))
            p[0] = p[2]
        elif p.slice[1].type == "NAME":
            p[0] = {"type": "Identifier", "name": p[1]}
            if not self.is_declared(p[1], p.stack) and not _implicitly_declared(p[1]):
                if self.tolerant or getattr(self, "keep_undeclared", False):
                    # (for the checks of an expression that depends on it: c_decls.names_unresolved)
                    self.positions[("undeclared", id(p[0]))] = True
                    self.alive.append(p[0])
                else:
                    self.undeclared(p.slice[1])
        elif p.slice[1].type == "string_literal":
            p[0] = p[1]
        else:
            p[0] = {"type": {"NUMBER": "NumericLiteral", "CHARACTER": "CharacterLiteral"}[p.slice[1].type],
                    "raw": p[1]}

    def p_string_literal(self, p):
        """string_literal : STRING
                          | string_literal STRING"""
        literal = p[len(p)-1]
        prefix = literal[:literal.index('"')]
        previous = p.slice[1].prefix if len(p) == 3 else ""
        if previous and prefix and previous != prefix:
            raise self.error(p.lexpos(2), "incompatible string literal encoding prefixes")
        p.slice[0].prefix = prefix or previous
        p.set_lexpos(0, p.lexpos(1))
        if len(p) == 2:
            p[0] = {"type": "StringLiteral", "parts": [p[1]]}
            p.slice[0].part_offsets = [p.lexpos(1)]
        else:
            p[1]["parts"].append(p[2])
            p[0] = p[1]
            p.slice[0].part_offsets = p.slice[1].part_offsets + [p.lexpos(2)]

    stack_prefix = staticmethod(stack_prefix)

    def name_binding(self, name, stack):
        for symbol in reversed(stack):
            if hasattr(symbol, "scope") and name in symbol.scope and symbol.scope[name] is not KR_PENDING:
                return symbol.scope[name]
        return self.file_scope.get(name, name in self.assumed_types)

    @staticmethod
    def at_declarator_end(parser):
        if any(symbol.type in ("old_head", "implicit_old_head") for symbol in parser.symstack) and \
                not any(symbol.type == "FUNCTION_OPEN" for symbol in parser.symstack):
            return False        # a K&R parameter declaration takes no asm label (Clang rejects it)
        return CGrammar._declarator_end(parser)

    @staticmethod
    def _declarator_end(parser):
        """True if the parser has just read the declarator of a declaration (an initializer ``=`` could follow:
        the reductions for ``=`` end with ``first_head`` / ``next_head`` on top), where GCC and Clang take an asm
        label.  Not after a parameter, a member, an expression or a function declarator about to get a body."""
        states = parser.statestack.copy()
        symbols = [symbol.type for symbol in parser.symstack]
        while True:
            action = parser.action[states[-1]].get("=")
            if action is None:
                return False
            if action >= 0:
                return symbols[-1] in ("first_head", "next_head", "implicit_head")
            rule = parser.productions[-action]
            if rule.len:
                del states[-rule.len:]
                del symbols[-rule.len:]
            states.append(parser.goto[states[-1]][rule.name])
            symbols.append(rule.name)

    def asm_label(self, token):
        """An asm label ``__asm__("name")``; its errors are the parser's, before the declarator is acted on."""
        try:
            self.read_asm_label(token)
        except CParseError as error:
            if self.tolerant or getattr(error, "implicit_int", False):
                raise
            if not hasattr(error, "cut"):
                error.cut, error.completion = token.lexpos, self.completion_here()
            raise self.before_declarator(error)

    def read_asm_label(self, token):
        """An asm label ``__asm__("name")`` (dropped; noted among the extensions as before): no qualifier, one
        ordinary string literal (adjacent ones concatenated)."""
        if token.asm_qualifiers:
            first = token.asm_qualifiers[0]
            raise self.error(first.lexpos, f"meaningless '{first.value}' on asm outside function")
        group = token.asm_group
        after = next((item for item in group[1:] if item.type != "STRING"), None)    # (the token after the string)
        if len(group) < 3 or group[-1].type != ")" or after is not group[-1]:
            self.unexpected(after.lexpos if after is not None else token.lexpos)
        for item in group[1:-1]:
            self.plain_string(item.value, after.lexpos)
        if len(group) > 2 and not self.tolerant \
                and not "".join(_constraint_text({"parts": [item.value]}) for item in group[1:-1]):
            raise self.error(group[-1].lexpos, "cannot use an empty string literal in 'asm'")
        if len(group) > 2:
            self.register_variable("".join(_constraint_text({"parts": [item.value]}) for item in group[1:-1]),
                                   group[1].lexpos, group[-1].lexpos)
        sink, record = token.asm_record
        if not getattr(token, "asm_noted", False):
            token.asm_noted = True
            sink.append(record)

    def register_variable(self, name, offset, end):
        """The asm label of a `register` variable names a register of the target (Sema::ActOnVariableDeclarator,
        isValidGCCRegisterName, at the string), at file scope on x86-64 one a global variable may have; Clang goes
        on, so an earlier error of the declarator comes first; spec 12.22.17."""
        parser = getattr(self, "_parser", None)
        stack = parser.symstack if parser is not None else []
        specifiers = next((sym.value if sym.type == "specifiers" else sym.value.get("specifiers")
                           for sym in reversed(stack) if getattr(sym, "type", None) == "specifiers"
                           or getattr(sym, "type", None) == "declared_list" and isinstance(sym.value, dict)), None)
        if not isinstance(specifiers, list) or "register" not in specifiers or self.reading_function_declarator(parser):
            return
        self.declarator_without_type(offset)
        if not name:
            raise self.error(end, "cannot use an empty string literal in 'asm'")
        from orionparser.graph.c_types import _asm_register_target, _valid_clobber
        if name in ("memory", "cc", "unwind") or not _valid_clobber(name):
            self.register_error = offset, f"unknown register name '{name}' in asm"
        elif _asm_register_target() == "x86_64" and name not in ("esp", "ebp", "rsp", "rbp") \
                and not any(getattr(sym, "type", None) == "FUNCTION_OPEN" for sym in stack):
            self.register_error = offset, f"register '{name}' unsuitable for global register variables on this target"

    def report_register(self, at):
        """The register name's error (register_variable), as ``at``, the token after the label and the attributes that
        follow it, is read: what Sema checks before the label — `inline`, the type, the attributes — comes first."""
        if self.register_error is None:
            return
        found, self.register_error = self.register_error, None
        try:
            self.pedantic_error(*found)
        except CParseError as error:
            if not getattr(error, "pending_flush", False):
                error.acts_first, error.process_at = True, at
                error.cut, error.completion = at, self.completion_here()
            raise

    def plain_string(self, literal, offset):
        prefix = literal[:literal.index('"')]
        if prefix:
            kind = "wide" if prefix == "L" else "unicode"
            raise self.error(offset, f"cannot use {kind} string literal in 'asm'")

    def is_typedef(self, name, stack):
        return bool(self.name_binding(name, stack))

    def undeclared(self, token):
        """An identifier no declaration names (Clang 18, C17): an error where it stands ("use of undeclared
        identifier"; a call: "call to undeclared function", DefaultError in Clang 18).  Only the lenient tier
        (``lenient``, GNU mode, spec §12.8) keeps a call, as an implicit function declaration.  The tolerant
        analysis and the all-branch graph of §12.12 (``keep_undeclared``: a configuration may leave a macro
        undefined) keep the others as Unresolved symbols."""
        stack = self._parser.symstack[-2:] if getattr(self, "_parser", None) is not None else []
        if [symbol.type for symbol in stack] == ["specifiers", ":"] and not self.tolerant:
            # (`struct { enum s : u; }`: Clang takes the name it does not know for the underlying type of the enumeration,
            # whose tag is acted on after it; spec 12.22.25)
            last = stack[0].value[-1] if len(stack[0].value or ()) == 1 else None
            if self.lookahead_type in (";", "(", "NAME", "DECL_NAME", "TYPE") and isinstance(last, dict) and last.get("type") == "EnumSpecifier" and last.get("enumerators") is None:
                self.declared_tag = ((getattr(self, "positions", None) or {}).get(id(last)) or (None,))[0]
        end = token.lexpos + len(getattr(token, "spelling", None) or token.value)
        if self.source.startswith("(", _skip_layout(self.source, end)):
            # (`#pragma GCC|clang diagnostic ignored|warning "-Wimplicit-function-declaration"`: an implicit
            # declaration; `error` makes it an error again under the lenient tier: spec 12.22.5)
            override = self.pragma_override(token.lexpos, "call to undeclared function")
            if override == "drop":
                return
            if override is None and getattr(self, "gnu_extensions", False) and getattr(self, "lenient", False):
                return              # (-Wno-error=implicit-function-declaration: an implicit declaration)
            if token.value.startswith(_IMPLICIT_PREFIXES) and getattr(token, "in_system", False):
                return              # (a DefaultError warning: Clang shows none in a system header)
            if token.value.startswith("__builtin_"):
                # (Clang's warn_builtin_unknown, in -Wimplicit-function-declaration: DefaultError)
                raise self.error_at_once(token.lexpos, f"use of unknown builtin '{token.value}'")
            raise self.error_at_once(token.lexpos, f"call to undeclared function '{token.value}'; ISO C99 and later do "
                                                   f"not support implicit function declarations")
        message = f"use of undeclared identifier '{token.value}'"
        if getattr(token, "statement_start", False) and getattr(self, "_parser", None) is not None:
            tag = self.visible_tag(token.value, self._parser.symstack)
            if tag:         # (Sema::ClassifyName: isTagTypeWithMissingTag; audit9 Zc)
                message = f"must use '{tag}' tag to refer to type '{token.value}'"
        if getattr(token, "statement_start", False) or getattr(self, "_parser", None) is None:
            raise self.error_at_once(token.lexpos, message)     # (Clang's ClassifyName: at once)
        # Clang reports an undeclared identifier inside an expression through a delayed typo correction (a
        # TypoExpr, Sema::CorrectTypoDelayed): when its full expression is complete — after an error met inside
        # that expression (`int x = q + ;`: "expected expression" first).  Kept until then (see error()).
        pending = getattr(self, "pending_undeclared", None)
        if pending is None:
            self.pending_undeclared = (token.lexpos, message, False)
            self.pending_unacted = frozenset()
            self.pending_knr = self.knr_function is not None
            self.typo_bound = None
            self.later_undeclared = []
        elif not pending[2] and not self.pending_in_progress(pending[0]):
            # (its full expression ended before this one began: Clang has reported it — a declarator, a declaration
            # or a statement further on never comes first; audit9 Z)
            self.pending_undeclared = (pending[0], pending[1], True)
        elif not pending[2]:
            # (a later one may be corrected first: `u + (int){v}` reports `v` — audit9 Z)
            self.later_undeclared.append((token.lexpos, message))

    def check_redeclared_kind(self, token, parser):
        """A name declared again in the same scope as another kind of symbol — a typedef name as an object,
        function or enumerator, or the other way round: Clang's "redefinition of 'x' as different kind of symbol",
        at the name (before anything after the declarator is read)."""
        stack = parser.symstack
        owner = next((sym for sym in reversed(stack) if hasattr(sym, "scope")), None)
        scope = owner.scope if owner is not None else self.file_scope
        if token.value not in scope or (owner is not None and owner.type in ("old_head", "implicit_old_head")):
            return                      # (a K&R parameter's declaration: knr_head)
        previous = scope[token.value]
        if previous is None:
            return
        if token.type == "ENUM_NAME":
            declaring_typedef = False
        else:
            # the specifiers of this declaration: reduced (a list, a declaration dict) or still tokens
            found, declaring_typedef = False, False
            for sym in reversed(stack):
                if sym.type in ("specifiers", "builtin_specs", "named_specs", "modifiers"):
                    found, declaring_typedef = True, declaring_typedef or "typedef" in sym.value
                    break
                if sym.type in ("declared_list", "first_head", "next_head") and isinstance(sym.value, dict):
                    found = True
                    declaring_typedef = "typedef" in (sym.value.get("specifiers") or ())
                    break
                if sym.type in ("TYPE", "QUALIFIER", "STORAGE", "STATIC", "FUNCTION_SPEC", "TYPEDEF_NAME",
                                "type_specifier", "modifier", "aggregate", "enumeration", "alignment"):
                    found = True
                    declaring_typedef = declaring_typedef or sym.value == "typedef"
                    continue
                if sym.type in ("*", "qualifiers", "qualifier_list"):
                    continue
                break
            if not found:
                return
            # a member of a struct / union: members have their own name space
            types = [sym.type for sym in stack]
            for i in range(len(types) - 1, -1, -1):
                if types[i] in ("FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN", "PARAM_OPEN", "FOR"):
                    break
                if types[i] in ("members", "{"):
                    if _member_list_open(types[:i + 1]):
                        return
                    break
        if bool(previous) != declaring_typedef:
            message = f"redefinition of '{token.value}' as different kind of symbol"
            if self.tolerant or token.type == "ENUM_NAME":
                raise self.error(token.lexpos, message)
            # (Sema's, once the declarator is read: declarations.p_declaration_head, p_parameter; audit9 Zc)
            self.kind_errors[token.lexpos] = message

    def check_keyword_name(self, token, parser):
        """A builtin that is a keyword of Clang's (`__builtin_vectorelements`, `__builtin_LINE` …) where a name is
        declared: Clang's parser does not take it for an identifier (audit9 U S3) - "expected identifier or '('"
        for a declarator, "invalid parameter name" for a parameter's (in parentheses there: "expected ')'"), the
        member and enumerator messages of their places."""
        kind = token.type
        if kind == "MEMBER_NAME":
            raise self.error(token.lexpos, "expected member name or ';' after declaration specifiers")
        if kind == "ENUM_NAME":
            raise self.error(token.lexpos, "expected identifier")
        if kind != "DECL_NAME":
            return
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        opened = max((i for i, k in enumerate(kinds) if k == "PARAM_OPEN"), default=None)
        if opened is not None and not any(k in ("FUNCTION_OPEN", "BLOCK_OPEN", "{") for k in kinds[opened:]):
            if "(" in kinds[opened + 1:]:
                raise self.error(token.lexpos, "expected ')'")
            raise self.error(token.lexpos, f"invalid parameter name: '{token.value}' is a keyword")
        raise self.error(token.lexpos, "expected identifier or '('")

    def is_declared(self, name, stack):
        """Some visible declaration names ``name`` (an object, function, enumerator, parameter or typedef)."""
        for symbol in reversed(stack):
            if hasattr(symbol, "scope") and name in symbol.scope and symbol.scope[name] is not KR_PENDING:
                return True
        return name in self.file_scope or name in self.assumed_types

    def user_declared(self, name, stack):
        """The program itself declares ``name`` in a scope that is open (not Clang's predeclared typedef)."""
        for symbol in reversed(stack):
            if hasattr(symbol, "scope") and name in symbol.scope and symbol.scope[name] is not KR_PENDING:
                return True
        return name in self.file_scope

    def classify_name(self, token, parser):
        fallback = "NAME"
        for kind in ("TYPEDEF_NAME", "DECL_NAME", "MEMBER_NAME", "TAG_NAME", "ENUM_NAME", "NAME"):
            prefix = self.stack_prefix(parser, kind)
            if prefix is None:
                continue
            if kind in {"TYPEDEF_NAME", "NAME"}:
                is_type = self.is_typedef(token.value, parser.symstack[:prefix])
                fallback = "TYPEDEF_NAME" if is_type else "NAME"
                if is_type != (kind == "TYPEDEF_NAME"):
                    continue
            return kind
        return fallback

    def definition_declarator(self, head, offset):
        if self.tolerant and self.storage_classes(head["specifiers"]) not in ([], ["static"], ["extern"]):
            raise self.error(offset, "invalid function definition storage class")
        node = head["declarators"][0]["declarator"]
        constructor = None
        while node["type"] != "Identifier":
            constructor, node = node, node["declarator"]
        if not constructor or constructor["type"] != "FunctionDeclarator":
            # Clang (Parser::ParseDeclGroup): a declarator that is no function's, followed by a declaration
            # specifier or `{`, is taken for a missing `;` (at the end of the previous token); the declaration up
            # to there is acted on first (`int z[-1] int y;`: the negative size; audit9)
            if not self.tolerant and constructor is not None:
                self.identifier_list_error(head["declarators"][0]["declarator"])    # (`int (*f)(a) { }`)
            error = self.after_previous_error(offset, "expected ';' after top level declarator")
            error.cut, error.completion = offset, ";"
            raise error
        return constructor

    _EXPRESSION_SYMBOLS = frozenset({"NAME", "primary", "postfix", "unary", "cast", "multiplicative", "additive",
                                     "shift", "relation", "equality", "bit_and", "bit_xor", "bit_or", "logical_and",
                                     "logical_or", "conditional", "assignment", "expression", "optional_expression",
                                     "optional_assignment"})

    _EXPRESSION_PARTS = frozenset({"arguments", "designators", "designator", "offset_member"})

    def error(self, pos, message):
        """A CParseError — or the pending "use of undeclared identifier" (undeclared()) when its full expression
        is complete: Clang has reported it by then, before anything found later."""
        pending = getattr(self, "pending_undeclared", None)
        if pending is not None and (pending[2] or not self.pending_in_progress(pending[0]) or
                                    (self.expression_complete() and not getattr(self, "expression_goes_on",
                                                                                False))):
            self.pending_undeclared = None
            self.later_undeclared = []
            error = CParseError(self.source, pending[0], pending[1])
            error.pending_flush = True
            error.unacted = self.pending_unacted
            # (what Sema acted on before the typo was corrected ends by then: source_map's ordering; audit9 Zc)
            error.typo_end = self.typo_bound if pending[2] else pos
            error.knr = self.pending_knr
        else:
            error = CParseError(self.source, pos, message)
            error.knr = getattr(self, "knr_function", None) is not None
        error.raised_at = self.lookahead_offset
        error.declared_tag = self.declared_tag
        unacted = self.unacted_declarators() | self.declarators_in_progress()
        if unacted:
            error.unacted = getattr(error, "unacted", frozenset()) | unacted
        return error

    def declarators_in_progress(self, reading=False):
        """The places for the graph builder of what is not acted on where the parser is: the declarators and the parameters
        without a name with an open bracket (`void h(void a[y ?: 1]);`), the bit-field whose width is being read (``reading``:
        though it could end here); spec 12.22.25 M5."""
        if self.tolerant or getattr(self, "_parser", None) is None:
            return frozenset()
        width = self.member_in_width()
        if width is not None and not reading and self.stack_prefix(self._parser, ";") is not None:
            width = None                    # (the width is read: the member is acted on)
        return self.open_declarators() | self.open_parameters() | (frozenset() if width is None else frozenset((width,)))

    def open_declarators(self):
        """The places of the names of the declarators with an open bracket (`int f(int x[2 3])`: `f` and `x`)."""
        parser = getattr(self, "_parser", None)
        stack, found, opened = parser.symstack if parser is not None else [], set(), []
        for at, symbol in enumerate(stack):
            if symbol.type in ("[", "PARAM_OPEN", "("):
                opened.append((symbol.type, at))
            elif symbol.type in ("]", ")") and opened:
                opened.pop()
        for kind, at in opened:
            before = stack[at - 1]
            if kind == "(" or before.type not in ("DECL_NAME", "direct"):
                continue
            node = before.value
            while isinstance(node, dict) and node.get("type") != "Identifier":
                node = node.get("declarator")
            place = before.lexpos if before.type == "DECL_NAME" else self.name_offsets.get(id(node))
            if place is not None:
                found.add(place)
        return frozenset(found)

    def unacted_declarators(self):
        """The places of the names of the declarators Sema has not seen yet: that of a K&R definition whose
        parameter declarations are being read (p_old_head), those whose parameter list is open."""
        found = {self.knr_function} if getattr(self, "knr_function", None) is not None else set()
        parser = getattr(self, "_parser", None)
        stack = parser.symstack if parser is not None else []
        # (a list whose `)` is read, not reduced yet, is open no more: `int x(void)(void) 5`; audit9 Zg)
        closed = max((i for i, symbol in enumerate(stack) if symbol.type == "PARAM_OPEN"), default=None) \
            if stack and stack[-1].type == ")" and "(" not in [symbol.type for symbol in stack[-3:-1]] else None
        for at, (before, symbol) in enumerate(zip(stack, stack[1:]), 1):
            node = getattr(before, "value", None) if symbol.type == "PARAM_OPEN" and at != closed else None
            while isinstance(node, dict) and node.get("type") != "Identifier":
                node = node.get("declarator")
            if isinstance(node, dict) and id(node) in getattr(self, "name_offsets", ()):
                found.add(self.name_offsets[id(node)])
        return frozenset(found)

    def error_at_once(self, offset, message):
        """An error Clang reports while the expression goes on (an undeclared function called, an identifier that
        starts a statement): before a typo still delayed in that expression (`u + f(1)`: `f` first), after one of
        an earlier full expression; audit9 Z."""
        self.expression_goes_on = True
        try:
            error = self.error(offset, message)
            error.unacted = getattr(error, "unacted", frozenset()) | self.declarators_in_progress(reading=True)
            return error
        finally:
            self.expression_goes_on = False

    def pending_in_progress(self, offset):
        """The expression that holds the identifier at ``offset`` is still being read (a symbol of it is on the
        parser's stack)."""
        parser = getattr(self, "_parser", None)
        if parser is None:
            return False
        positions = getattr(self, "positions", None) or {}
        stack = parser.symstack
        for at, sym in enumerate(stack):
            after = stack[at + 1].type if at + 1 < len(stack) else None
            if after == ";" or (after == ")" and (stack[at - 1].type == ";" or stack[at - 1].type == "(" and
                                                  stack[at - 2].type in ("IF", "WHILE", "SWITCH"))):
                continue                # (a full expression that has ended: a condition, a clause of `for`)
            if sym.type in self._EXPRESSION_PARTS:
                # (a call's arguments, an element's designators, an offsetof's member: the expression goes on —
                # `g(u, 1 ?: 2)`, `{ [u] = 1 ?: 2 }` report the extension first; audit9 Z)
                span = getattr(sym, "span", None)
                if span is not None and span[0] <= offset < span[1]:
                    return True
                continue
            if sym.type not in self._EXPRESSION_SYMBOLS:
                continue
            if sym.type == "NAME":
                if getattr(sym, "lexpos", None) == offset:
                    return True
                continue
            span = positions.get(id(sym.value)) if isinstance(sym.value, dict) else None
            if span is not None and span[0] <= offset < span[1]:
                return True
        return False

    def expression_complete(self):
        """The expression read so far is complete (an end of it could come now: Clang's ParseExpression stops at
        the token and the full expression's typos are reported first)."""
        parser = getattr(self, "_parser", None)
        kinds = [sym.type for sym in parser.symstack] if parser is not None else []
        if "BUILTIN_VA_ARG" in kinds:
            at = len(kinds) - 1 - kinds[::-1].index("BUILTIN_VA_ARG")
            if "," in kinds[at:] and ")" not in _open_brackets(kinds[at:]) and _open_brackets(kinds[at:])[:1] == ["("]:
                return False            # (the type of `__builtin_va_arg(u, int char)` is read before `u` is looked at)
        return parser is not None and any(self.stack_prefix(parser, kind) is not None
                                          for kind in (";", ")", "]", ",", "}", ":"))

    def typos_corrected(self, start, closing=None, specifier=None):
        """A construct that ends here, from ``start``, has Clang correct the typos inside it
        (CorrectDelayedTyposInExpr): a parenthesized expression, a cast's operand, a subscript with its base, an
        element of braces, an array bound, a `typeof` operand, a bit-field width, an enumerator's value, an
        `_Alignas` operand, a `_Static_assert` condition.  The first undeclared identifier inside it is reported
        then, before anything later — before an undeclared identifier that came earlier but is still delayed, in
        the same full expression (`u + (int){v}`: `v` first; one of an earlier full expression was reported when
        that ended, see undeclared; audit9 Z).  ``closing``: the offset of the bracket that ends it (what Sema acts on
        later may end there too: `{ [y] = p[u] }`)."""
        pending = getattr(self, "pending_undeclared", None)
        if pending is None or pending[2] or start is None:
            return
        if closing is None:
            # (the GNU attributes the lexer dropped before the token are not read yet: `int x[u]
            # __attribute__((aligned(u)));`; audit9 Zg)
            closing = self.lookahead_offset
            attributes = self.attribute_starts.get(closing, closing)
            if attributes > pending[0]:
                closing = attributes
        # (the declarators whose parameter list, or K&R parameter declarations, it stands in are not acted on yet)
        self.pending_unacted |= self.unacted_declarators() | self.declarators_in_progress(reading=True)
        if specifier is not None and getattr(self, "_parser", None) is not None:        # (nor the parameter it is of)
            self.pending_unacted |= {self.parameter_begun(self._parser, specifier)} - {None}
        if pending[0] >= start:
            self.pending_undeclared = (pending[0], pending[1], True)
            self.typo_bound = closing
            return
        later = next((item for item in getattr(self, "later_undeclared", ()) if item[0] >= start), None)
        if later is not None:
            self.pending_undeclared = (later[0], later[1], True)
            self.typo_bound = closing

    def typos_corrected_in(self, start, declarator, symbol=None):
        """typos_corrected for a construct of a declarator (an array bound): Sema has not acted on that declarator
        (``declarator``: what is read of it so far) when the typo is reported (`int f()[u];`; audit9 Zc)."""
        done = (getattr(self, "pending_undeclared", None) or (None, None, True))[2]
        self.typos_corrected(start)
        pending = getattr(self, "pending_undeclared", None)
        if pending is not None and start is not None and pending[0] >= start:
            done = False                    # (corrected in it at once: `x : (u = 1)`)
        while isinstance(declarator, dict) and declarator.get("type") != "Identifier":
            declarator = declarator.get("declarator")
        if not done and pending is not None and pending[2] and isinstance(declarator, dict):
            self.pending_unacted |= {self.name_offsets.get(id(declarator))}
        elif not done and pending is not None and pending[2] and getattr(symbol, "type", None) == "DECL_NAME":
            self.pending_unacted |= {symbol.lexpos}
        elif not done and pending is not None and pending[2] and getattr(self, "_parser", None) is not None:
            # (no name: the builder's name for the declarator is where the declaration starts)
            first = next((sym for sym in reversed(self._parser.symstack) if sym.type == "specifiers"), None)
            if first is not None and isinstance(getattr(first, "lexpos", None), int):
                self.pending_unacted |= {first.lexpos}
                colon = next((sym for sym in reversed(self._parser.symstack[-2:]) if sym.type == ":"), None)
                colon = self.source.rfind(":", 0, start or 0) if colon is None else colon.lexpos
                if colon >= 0 and not self.source[colon + 1:start].strip():
                    self.pending_unacted |= {colon}             # (a bit-field: at its `:`)

    @staticmethod
    def start_of(p, index):
        """Where the ``index``-th symbol of a production starts (a token's offset, a reduced symbol's span), or
        None."""
        symbol = p.slice[index]
        if isinstance(symbol, LexToken):
            return symbol.lexpos
        span = getattr(symbol, "span", None)
        return span[0] if span is not None else None

    def flush_undeclared(self):
        """The pending undeclared identifier at the end of the unit (no error came after it)."""
        pending = getattr(self, "pending_undeclared", None)
        if pending is not None:
            self.pending_undeclared = None
            error = CParseError(self.source, pending[0], pending[1])
            error.pending_flush = True
            error.unacted = self.pending_unacted | self.declarators_in_progress()
            error.typo_end = self.typo_bound
            error.knr = self.pending_knr
            error.declared_tag = self.declared_tag
            raise error

    def after_previous_error(self, offset, message):
        """A syntax error Clang reports with ExpectAndConsume: at the end of the previous token (its
        getLocForEndOfToken; the current token, ``offset``, when that place is inside a macro expansion: see
        source_map._recorded_error_message)."""
        if message.startswith("expected ';'") and not self.tolerant and self.extraneous_bracket(offset):
            return self.error(offset, f"extraneous '{self.source[offset]}' before ';'")
        end = getattr(self, "previous_end", None)
        if end is not None and offset in (getattr(self, "attribute_starts", None) or {}) \
                and self.attribute_starts[offset] >= end:
            # (GNU attributes the lexer dropped stand right before ``offset``: Clang's previous token is their
            # closing `)` - `int z __attribute__((aligned(4))) 5;`; audit9 D3)
            end = offset
            while end > 0 and self.source[end - 1].isspace():
                end -= 1
        if end is None or end > offset:
            return self.error(offset, message)
        error = self.error(end, message)
        if not getattr(error, "pending_flush", False):
            error.after_previous = offset
        return error

    def extraneous_bracket(self, offset):
        """A `)` or `]` right before the `;` that ends a declaration, an expression statement or `_Static_assert`
        (Parser::ExpectAndConsumeSemi: "extraneous ')' before ';'", at the bracket; `return`, `break`, `goto`, a
        member declaration want just the `;`); audit9 Zg."""
        parser = getattr(self, "_parser", None)
        if parser is None or self.source[offset:offset + 1] not in (")", "]") \
                or not self.source.startswith(";", _skip_layout(self.source, offset + 1)):
            return False
        symbols = _symbols_before(parser, ";")
        if symbols[-1:] == ["optional_expression"]:
            return symbols[-2:-1] != ["RETURN"]
        return symbols[-1:] in (["declared_list"], ["implicit_declared"]) \
            or symbols[-1:] == [")"] and "_STATIC_ASSERT" in symbols[-7:]

    def reading_function_declarator(self, parser):
        """The declarator being read declares a function: the derivation nearest its name is a parameter list
        (`f(void)`, `f(x)`; not `(*f)(void)`)."""
        return self.declarator_read(parser)[0]

    def declarator_read(self, parser):
        """(whether the declarator being read declares a function, the offset of its name or None)."""
        stack = parser.symstack
        kinds = [getattr(sym, "type", None) for sym in stack]
        # (the declarator starts after the specifiers or a `,` that no parameter list holds; what stands in the
        # brackets of its arrays, `x[static 2]`, `x[sizeof(int)]`, is not its start: audit9 Zg)
        first = max((i for i, k in enumerate(kinds) if k in ("$end", "translation_unit", "items", "members", "{")),
                    default=0)
        opened = next((i for i in range(first, len(kinds)) if kinds[i] == "["), len(kinds))
        start = max((i for i, k in enumerate(kinds) if k in (
            "specifiers", "builtin_specs", "named_specs", "modifiers", "$end", "translation_unit", "items", "declared_list",
            "old_head", "implicit_old_head", "old_declarations", "TYPE", "TYPEDEF_NAME", "TAG_NAME", "STORAGE", "STATIC",
            "FUNCTION_SPEC") and "PARAM_OPEN" not in kinds[:i] and i < opened), default=0)
        for at in range(start + 1, len(stack)):
            if kinds[at] not in ("DECL_NAME", "direct", "declarator", "first_head", "next_head", "implicit_head"):
                continue
            node = stack[at].value
            if isinstance(node, dict) and node.get("declarators"):
                node = node["declarators"][-1]["declarator"]
            nearest = None
            while isinstance(node, dict) and node.get("type") != "Identifier":
                nearest, node = node.get("type"), node.get("declarator")
            name = stack[at].lexpos if kinds[at] == "DECL_NAME" else self.name_offsets.get(id(node))
            if nearest is None:
                return kinds[at + 1:at + 2] == ["PARAM_OPEN"], name
            return nearest == "FunctionDeclarator", name
        return False, None

    @staticmethod
    def inside_declarator(parser):
        """A bracket of the declarator being read is open (`void (x struct`, `int x[2 3]`): it is not acted on."""
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        start = max((i for i, k in enumerate(kinds) if k in ("specifiers", "declared_list")), default=0)
        rest = kinds[start + 1:]
        if any(k in ("first_head", "next_head", "implicit_head", "{", "FUNCTION_OPEN", "BLOCK_OPEN") for k in rest):
            return False
        return sum(1 if k in ("(", "[", "PARAM_OPEN") else -1 if k in (")", "]") else 0 for k in rest) > 0

    def expected_after_previous(self, token, after_declarator=False):
        """The message of Clang's ExpectAndConsume when the parser stops at ``token`` where Clang expects a `;`
        (after an expression statement, a declaration, a return / break / continue / goto / do-while statement,
        a member declaration, `_Static_assert`), the `:` of a case label, or a `,` between enumerators; None
        elsewhere (a `)` or `]` Clang reports at the token itself, the `;` of a `for` header, the common typos `:`
        and `,` for `;`).  ``after_declarator``: whatever ``token`` is, the end of the file (None) too."""
        parser = getattr(self, "_parser", None)
        kind = token.type if token is not None else "$end"
        if parser is None or not after_declarator and kind in (":", ",", "$end"):
            return None
        states = list(parser.statestack)

        def takes(kind):
            stack = states.copy()
            for _ in range(10000):
                action = parser.action[stack[-1]].get(kind)
                if action is None:
                    return False
                if action >= 0:
                    return True
                rule = parser.productions[-action]
                if rule.len:
                    del stack[-rule.len:]
                follow = parser.goto[stack[-1]].get(rule.name)
                if follow is None:
                    return False
                stack.append(follow)
            return False
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        top = kinds[-1] if kinds else None
        if not after_declarator:
            separator = self.builtin_separator(parser, kinds, takes)
            if separator is not None:
                return separator
        if top in _SPECIFIERS_ONLY or top == ")" and specifier_closed(parser) or (top == "}" and any(k in ("aggregate_keyword", "ENUM") for k in kinds[-5:-1])):
            return None     # (declaration specifiers alone: "expected identifier or '('" … at the token)
        if takes("FUNCTION_OPEN") and kind not in _DECLARATION_SPECIFIER_TOKENS                 and self.reading_function_declarator(parser):
            # Clang's ParseDeclGroup: a file-scope declarator of a function followed by anything that is neither
            # `;` `,` `=` nor a declaration specifier: "expected function body after function declarator", at
            # the token (`typeof(g) a;` without GNU keywords: `typeof(g)` is a K&R declarator)
            return None
        if top == "RETURN":
            return None     # (Parser::ParseReturnStatement parses an expression unless a `;` follows: "expected
            #                  expression" at the token — `return int ?: 1;`, `return __typeof__(u) ?: 1;`; audit9 Z)
        if takes(";"):
            if takes("RETURN"):
                # the start of a statement (`{`, after a statement or a label, the body of `if` / `while` / `for`):
                # the `;` would be an empty statement; Clang parses an expression statement there and reports the
                # token itself ("expected expression")
                return None
            last_for = max((i for i, k in enumerate(kinds) if k == "FOR"), default=None)
            if after_declarator and _symbols_before(parser, ";")[-1:] == ["declared_list"]:
                return "expected ';'"
            if last_for is not None and self.for_header(kinds, last_for):
                return None                     # ("expected ';' in 'for' statement specifier": at the token)
            return "expected ';'"
        if takes(":"):
            case = max((i for i, k in enumerate(kinds) if k in ("CASE", "DEFAULT")), default=-1)
            question = max((i for i, k in enumerate(kinds) if k == "?"), default=-1)
            if case > question:
                return f"expected ':' after '{'case' if kinds[case] == 'CASE' else 'default'}'"
            return None
        if kind in ("NAME", "ENUM_NAME", "DECL_NAME", "TYPEDEF_NAME") and takes(",") and takes("}"):
            enum = max((i for i, k in enumerate(kinds) if k == "ENUM"), default=-1)
            if enum >= 0 and "{" in kinds[enum:] and "}" not in kinds[enum:]:
                return "missing ',' between enumerators"
        return None

    @staticmethod
    def for_header(kinds, at):
        """The parentheses of the `for` at ``at`` are open on the parser's stack ``kinds``."""
        rest = kinds[at + 1:]
        return rest[:1] == ["("] and sum(1 if k in ("(", "PARAM_OPEN") else -1 if k == ")" else 0 for k in rest) > 0

    @staticmethod
    def builtin_separator(parser, kinds, takes):
        """"expected ','" / "expected ':'" where a builtin with a syntax of its own misses the `,` after an argument,
        or an association of `_Generic` its `:` (ExpectAndConsume: at the end of the previous token), else None."""
        depth = 0
        for at in range(len(kinds) - 1, 0, -1):
            if kinds[at] in (")", "]", "}"):
                depth += 1
            elif kinds[at] in ("(", "[", "{", "PARAM_OPEN", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
                if depth:
                    depth -= 1
                    continue
                if kinds[at] != "(":
                    return None
                if "?" in kinds[at:]:
                    return None
                before, commas = parser.symstack[at - 1], kinds[at:].count(",")
                if before.type == "_GENERIC":
                    return "expected ':'" if commas and takes(":") else "expected ','" if takes(",") and not commas \
                        else None
                value = before.value
                value = value.get("name") if isinstance(value, dict) else value
                if (before.type.startswith("BUILTIN_") and before.type != "BUILTIN_TYPES_COMPATIBLE" and not commas and takes(",")) or (
                        value == "__builtin_choose_expr" and takes(",") and commas + sum(
                            len(sym.value) - 1 for sym in parser.symstack[at:] if sym.type == "arguments") < 2):
                    return "expected ','"
                return None
        return None

    def reset_scopes(self):
        make_dict, make_set = (JournaledDict, JournaledSet) if self.tolerant else (dict, set)
        self.file_scope = make_dict()
        self.prototype_openings = make_dict()
        self.parameter_arrays = make_dict()
        self.identifier_lists = make_dict()
        self.void_parameters = make_set()
        self.void_declarations = make_set()
        self.implicit_start = None       # the name's offset of a file-scope declaration with implicit int
        self.c23_starts = make_dict()    # the offset of a token -> that of the `[[ ]]` before it
        self.acts_first = self.implicit_pending = False
        self.pending_unacted, self.pending_knr, self.typo_bound = frozenset(), False, None
        self.knr_function = None         # the name's offset of the K&R definition whose declarations are read
        self.knr_names = {}              # its parameters: declared yet?
        self.modifier_implicit = None    # declaration specifiers without a type were reduced (p_gnu_implicit_specifiers)
        self.implicit_parameter = None   # (offset, paren depth, bracket depth, named) of such a declaration in a
        #                                  block or among K&R parameter declarations
        self.implicit_place = self.implicit_begin = None     # (declarations.specifiers_place, where it starts)
        self.implicit_specifier_error = None         # (offset, message): its storage class or `inline` (of a parameter)
        self.statement_attributes = {}   # start of a statement -> (offset, message) of an attribute (after_attributes)
        self.kind_errors = {}            # offset of a declared name -> "redefinition … as different kind of symbol"
        self.pending_chunks = []         # (place, offset, message): errors of declarator chunks (chunk_error)
        self.declared_tag = None
        self.pending_prototypes = []     # (offset, message): -Wstrict-prototypes not reported yet (report_prototypes)
        self.deferred_head = []          # Sema's errors of a K&R definition's declarator (declaration_head_checks)

    def journals(self):
        return (self.file_scope, self.prototype_openings, self.parameter_arrays, self.identifier_lists,
                self.void_parameters, self.void_declarations)

    @staticmethod
    def closes_tag_body(kinds):
        """The parser's stack ``kinds`` (symbol types) ends with the `}` of a struct / union / enum body."""
        if not kinds or kinds[-1] != "}":
            return False
        at = len(kinds) - 2
        while at > 0 and kinds[at] not in ("{", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN", "}"):
            at -= 1
        return at > 0 and kinds[at] == "{" and kinds[at - 1] in ("TAG_NAME", "aggregate_keyword", "ENUM", "STRUCT",
                                                                 "UNION")

    def attributes_end_declarator(self, token, parser, c23=False):
        """GNU attributes right after a declarator's name or array (`int a __attribute__((x)) [2]`) end it: Clang
        reads them after the whole declarator (ParseDeclarator), so what follows - a `[`, a `(`, a C23 list - is
        a syntax error, as at the end of a declaration (audit9 D3): "expected ')'" in a parameter list (at the
        token), at the attributes in a parenthesized declarator (`(*p __attribute__((x)))`), else "expected ';'"
        after them; the declaration up to there is acted on first (the completion at the cut, as p_error)."""
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        opener = self.open_bracket(kinds)
        if not c23 and token.type == ")" and opener != "(":
            return                          # (the `)` of a parameter list: the attributes end the parameter)
        entry = self.implicit_parameter
        if entry is not None and opener in ("PARAM_OPEN", "tag", "{") and not self.tolerant and token.type != ")" \
                and tuple(entry[1:3]) in (tuple(self.depths[:2]), (self.depths[0] - (token.type != "["),
                                                                   self.depths[1] - (token.type == "["))):
            self.implicit_parameter = None      # (the parameter is acted on: its implicit int first)
            self.implicit_parameter_error(entry[0], token.lexpos)
        self.typos_at_error(None)
        declared = self.knr_function is not None and opener is None and not self.tolerant and not c23
        if declared:                        # (a parameter declaration of a K&R definition: acted on)
            if entry is not None:
                self.implicit_parameter = None
                self.implicit_parameter_error(entry[0], token.lexpos)
            saved = parser.symstack[:], parser.statestack[:]
            try:
                self.reduce_for(";")
            finally:
                parser.symstack[:], parser.statestack[:] = saved
        self.act_on_open_parameter(token)
        if not c23 and token.type == ")":
            error = self.error(self.attribute_starts[token.lexpos], "expected ')'")
        else:
            end = token.lexpos
            while end > 0 and self.source[end - 1].isspace():
                end -= 1
            self.previous_end = end         # (the end of the GNU attributes: Clang's previous token)
            if opener is None and not c23 and self.reading_function_declarator(parser):
                error = self.error(token.lexpos, "expected function body after function declarator")
                error = error if declared else self.before_declarator(error)
            elif opener in ("PARAM_OPEN", "("):
                error = self.error(token.lexpos, "expected ')'")
            elif opener == "tag":
                error = self.after_previous_error(token.lexpos, "expected ';' at end of declaration list")
            elif opener is not None:
                error = self.after_previous_error(token.lexpos, "expected ';' at end of declaration")
            else:
                error = self.after_previous_error(token.lexpos, "expected ';' after top level declarator")
        error.cut = token.lexpos
        error.completion = completion(parser, parser.statestack)
        # (the text cut there is complete: no other analysis, which would read the `[` with the declarator)
        error.unacted = getattr(error, "unacted", frozenset()) | {-1}
        if declared and not getattr(error, "pending_flush", False):
            error.knr, error.process_at = True, token.lexpos
        raise error

    @staticmethod
    def open_bracket(kinds):
        """The innermost bracket open on the parser's stack ``kinds``: "PARAM_OPEN" / "(" , "tag" (a struct /
        union / enum body), "{" (a block, a function body), or None (file scope)."""
        depth = 0
        for at in range(len(kinds) - 1, 0, -1):
            kind = kinds[at]
            if kind in (")", "}", "]"):
                depth += 1
            elif kind in ("PARAM_OPEN", "(", "[", "{", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
                if depth:
                    depth -= 1
                    continue
                if kind == "{":
                    return "tag" if kinds[at - 1] in ("TAG_NAME", "aggregate_keyword", "ENUM", "STRUCT",
                                                      "UNION") else "{"
                return "{" if kind in ("BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN") else kind
        return None

    def completion_here(self):
        parser = getattr(self, "_parser", None)
        return completion(parser, parser.statestack) if parser is not None else None

    def attribute_error(self, parser, token, pos, message):
        """A CParseError of a [[]] attribute list at ``token``: the parse is cut there and completed as at any
        syntax error, so that a constraint error of what comes before (the body of the tag the attributes follow)
        is found first, as Clang's Sema acts on it before the attributes are read (audit9)."""
        error = self.error(pos, message)
        error.cut = token.lexpos
        error.completion = completion(parser, parser.statestack)
        return error

    _ATTRIBUTE_NAME = re.compile(r"\s*[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)?")

    def unclosed_attributes(self, first):
        """(offset, message) where Clang stops in the attribute list `[[` at ``first`` that is not closed
        (ParseCXX11AttributeSpecifier: names with a `,` between them, then `]]`; at the end of the previous token)."""
        at = first
        for _ in range(2):                      # (the two `[`, or the digraphs `<:`)
            at = _skip_layout(self.source, at)
            at += 2 if self.source.startswith("<:", at) else 1
        while True:
            name = self._ATTRIBUTE_NAME.match(self.source, at)
            if name is not None:
                at = name.end()
                opened = _skip_layout(self.source, at)
                if self.source.startswith("(", opened):
                    depth, at = 0, opened
                    while at < len(self.source):
                        depth += {"(": 1, ")": -1}.get(self.source[at], 0)
                        at += 1
                        if depth == 0:
                            break
            following = _skip_layout(self.source, at)
            if self.source.startswith(",", following):
                at = following + 1
            elif self.source.startswith("]", following):
                return following + 1, "expected ']'"
            else:
                return at, "expected ','" if name is not None else "expected ']'"

    def tag_end_error(self, parser, end, tag):
        """The missing `;` after the `}` at ``end`` of a tag's body: what Sema found in the body comes first (`struct z {
        int a __attribute__((aligned(n))); } 5;`; spec 12.22.22)."""
        error = self.error(end, f"expected ';' after {tag}")
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        start = max((i for i, k in enumerate(kinds) if k in ("ENUM", "STRUCT", "UNION", "aggregate_keyword")), default=0)
        based = start > 1 and kinds[start - 1] == "ENUM_COLON"      # (`enum E : enum F { X } {`: E is not made)
        if not self.tolerant and not hasattr(error, "cut") and not based:
            text = completion(parser, parser.statestack)
            if text is not None:
                error.cut, error.completion = end, text
        return error

    def before_declarator(self, error, parameter=True):
        """``error``, reported before Sema acts on the declarator being read (``parameter``: nor on the parameter)."""
        read = self.parameter_begun(self._parser)
        for name in (self.declarator_read(self._parser)[1], read if parameter else None):
            if name is not None and (parameter or name != read):
                error.unacted = getattr(error, "unacted", frozenset()) | {name}
        return error

    def c23_extension(self, token):
        """The `[[` at ``token`` is reported as an extension (-Wc23-extensions)."""
        override = self.pragma_override(token.lexpos, "[[]] attributes are a C23 extension")
        return override != "drop" and (override == "error" or not getattr(self, "gnu_extensions", False)) \
            and not getattr(token, "in_system", False) and not self.pedantic_silenced(token.lexpos)

    def not_made_before(self, parser, error):
        """Note in ``error``, of a `[[ ]]` after a chunk or a specifier, the parameter and the type name it stands in: they
        are not made yet (source_map; spec 12.22.24 L9)."""
        self.type_name_not_made(parser, error, at_once=False)
        place = self.parameter_begun(parser)
        if place is not None:
            error.unacted = getattr(error, "unacted", frozenset()) | {place}

    @staticmethod
    def chunk_begin(parser):
        """The offset of the bracket that opens the chunk read last."""
        depth = 0
        for symbol in reversed(parser.symstack):
            depth += (symbol.type in (")", "]", "}")) - (symbol.type in ("(", "[", "{", "PARAM_OPEN"))
            if depth == 0:
                return getattr(symbol, "lexpos", None)
        return None

    def c23_attributes(self, token, following, tokens, parser, previous):
        """`[[ ... ]]` (system_headers._c23_attribute_groups): C23 attributes, which Clang 18 takes in C17 as an
        extension (-Wc23-extensions; the strict mode is -pedantic-errors: "[[]] attributes are a C23 extension" at
        the first `[[`).  In GNU mode they are dropped like `__attribute__` (their names are kept on what the
        declaration declares) where Clang's parser takes them - the start of a declaration or a statement, after
        a declarator's name, an enumerator, `struct` / `union` / `enum`, at a parameter - and Clang's errors are
        reproduced for the others (spec §12.19).  Returns (the token after them, the token stream)."""
        c23_message = "[[]] attributes are a C23 extension"
        if self.c23_extension(token) and not self.tolerant and (
                [sym.type for sym in parser.symstack[-3:]] == ["PARAM_OPEN", "identifiers", ")"]):
            try:
                self.pedantic_error(token.lexpos, c23_message)      # (as the `[[` is read, before its place is judged)
            except CParseError as error:
                raise self.before_declarator(error)
        self.not_a_parameter_declaration(token, parser)
        if self.initializer_list_read(parser):
            self.p_error(token)
        if [sym.type for sym in parser.symstack[-3:]] == ["PARAM_OPEN", "identifiers", ")"] and not self.tolerant:
            # (`f(a) [[x]] int a;`: a function declarator with an identifier list takes no attributes; audit9 Z)
            raise self.before_declarator(self.attribute_error(parser, token, token.lexpos,
                                                              "an attribute list cannot appear here"))
        group = [token]
        nxt = following if following is not None else next(tokens, None)
        while nxt is not None and nxt.type == "C23_ATTRIBUTE":
            group.append(nxt)
            nxt = next(tokens, None)
        stack = parser.symstack
        kinds = [getattr(sym, "type", None) for sym in stack]
        if "_STATIC_ASSERT" in kinds and kinds[-1] == ")" and kinds[kinds.index("_STATIC_ASSERT") + 1:].count("(") \
                and self.stack_prefix(parser, ";") is not None:
            raise self.after_previous_error(token.lexpos, "expected ';' after '_Static_assert'")
        if previous in ("DECL_NAME", "]", ")") and token.lexpos in (getattr(self, "attribute_starts", None) or {}) \
                and self.stack_prefix(parser, "DECL_NAME") is None:
            # `int z __attribute__((aligned(4))) [[gnu::cold]];`: Clang reads C23 attributes right after the
            # declarator's name (ParseDirectDeclarator), not after the GNU ones that end a declarator (audit9 D3)
            self.attributes_end_declarator(token, parser, c23=True)
        if (kinds[-3:] == ["(", "declarator", ")"] or kinds[-1] == "," and kinds[-2:-1] in (
                ["declared_list"], ["member_list"]) or self.stack_prefix(parser, "INC") is not None
                and self.stack_prefix(parser, "NUMBER") is None) and not self.tolerant:
            # (`(x) [[y]]`, `int a, [[y]] b;`, `g[[0]]`: refused before the attributes are read as such, ProhibitCXX11Attributes; audit9 Zc)
            error = self.error(token.lexpos, "an attribute list cannot appear here")
            text = completion(parser, parser.statestack)
            width = self.member_in_width()
            if text is not None and not getattr(error, "pending_flush", False) and width is not None:
                # (after a width: what is wrong before that member comes first)
                error.cut, error.completion = token.lexpos, text
                error.unacted = getattr(error, "unacted", frozenset()) | {width}
                # (it is read as a subscript of the last operand: before the operators that hold it, `1 / 0 [[x]]`)
                height = _stack_height(parser, "INC")
                last = parser.symstack[height - 1] if height else None
                error.operand = (getattr(last, "span", None) or (getattr(last, "lexpos", None),))[0]
            elif text is not None and not getattr(error, "pending_flush", False) and self.stack_prefix(parser, "INC") is None:
                error.cut, error.completion = token.lexpos, text        # (what is wrong before that declarator comes first)
                self.before_declarator(error)
            raise error
        if self.c23_extension(token):
            try:
                self.pedantic_error(token.lexpos, c23_message)
            except CParseError as error:
                # (cut and completed as at a syntax error: a constraint error of what comes before, a tag's body,
                # is found first; the attributes may be an error of their own later, audit9)
                error.cut = token.lexpos
                error.completion = completion(parser, parser.statestack)
                # (reported as the parser reads it: the declarator is not acted on, nor the parameter)
                error.unacted = getattr(error, "unacted", frozenset()) | {self.declarator_read(parser)[1]}
                self.not_made_before(parser, error)
                raise
        attributes = [a for t in group for a in t.attributes]
        self._c23_check_arguments(attributes)
        after_extension = getattr(token, "after_extension", False) and self.at_external_start(parser)
        if after_extension and nxt is not None and nxt.type == ";":
            self.extension_warning(token.lexpos, "declaration does not declare anything")
        # (in a block, a member list, a parameter list the GNU attributes before the `[[` begin the specifiers; after a
        # label they are the label's: spec 12.22.22)
        among = token.lexpos in self.attribute_starts and not self.at_external_start(parser) and previous in (
            "{", "}", ";", "FUNCTION_OPEN", "BLOCK_OPEN", "PARAM_OPEN", "(", ")", ",", "ELSE", "DO")
        if (after_extension or among) and not self.tolerant and nxt is not None and (nxt.type in (
                "TYPE", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC", "_ALIGNAS", "_STATIC_ASSERT") or nxt.type ==
                "_ATOMIC" and not self.source.startswith("(", _skip_layout(self.source, nxt.lexpos + len("_Atomic")))):
            # (ParseDeclarationSpecifiers: attributes among the specifiers are those of the type specifier after them)
            raise self.error(token.lexpos if nxt.type != "_STATIC_ASSERT" else nxt.lexpos,
                             "an attribute list cannot appear here" if nxt.type != "_STATIC_ASSERT" else
                             "expected identifier or '('")
        decl_specifiers = {"TYPE", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC", "STRUCT", "UNION", "ENUM",
                           "_ALIGNAS", "_ATOMIC", "GNU_TYPEOF", "TYPEDEF_NAME"}

        def starts_declaration(t):
            return t is not None and (t.type in decl_specifiers or t.type == "_STATIC_ASSERT" or (
                t.type == "NAME" and self.is_typedef(t.value, stack)))
        in_block = self.stack_prefix(parser, "RETURN") is not None
        start = in_block or (previous in (None, ";", "{", "}", "BLOCK_OPEN", "FUNCTION_OPEN")
                             and self.stack_prefix(parser, "TYPE") is not None)
        if previous == "}" and self.closes_tag_body(kinds):
            # (after the body of a struct / union / enum specifier: the attributes appertain to its type, Clang's
            # "'packed' attribute cannot be applied to types" - not the start of a declaration; audit9 D3)
            start = False
        place = None
        if kinds[-2:] == ["FOR", "("] and not starts_declaration(nxt) and not self.tolerant:
            raise self.error(token.lexpos, "an attribute list cannot appear here")
        if after_extension:
            place = "type"
        elif start:
            if nxt is not None and nxt.type == "_STATIC_ASSERT":
                raise self.error(token.lexpos, "an attribute list cannot appear here")
            if starts_declaration(nxt):
                place = "declaration"
            elif in_block:
                place = "statement"
            else:
                place = "declaration"            # (an attribute declaration `[[x]];`, a member, a parameter)
        elif previous in ("DECL_NAME", "ENUM_NAME"):
            place = "declaration"
        elif previous in ("STRUCT", "UNION", "ENUM"):
            place = "tag"
        elif previous in ("(", "PARAM_OPEN", ",") and self.stack_prefix(parser, "TYPE") is not None:
            place = "declaration"
        elif previous in decl_specifiers or previous == "TAG_NAME" or (previous == "}" and self.stack_prefix(
                parser, "DECL_NAME") is not None):
            if starts_declaration(nxt) or (nxt is not None and nxt.type == "NAME"
                                           and self.stack_prefix(parser, "TYPEDEF_NAME") is not None
                                           and self.is_typedef(nxt.value, stack)):
                raise self.error(token.lexpos, "an attribute list cannot appear here")
            place = "type"
        elif (previous == "*" and self.stack_prefix(parser, "DECL_NAME") is not None) or (
                previous in ("]", ")") and self.stack_prefix(parser, "PARAM_OPEN") is not None):
            place = "chunk"                 # (on a declarator chunk: a pointer, array or function type)
        else:
            raise self.error(token.lexpos, "an attribute list cannot appear here")
        tokens = self._c23_check_place(attributes, place, token, nxt, tokens, parser)
        for t in group:
            t.c23_record.append({"spelling": self.source[t.lexpos:t.end], "offset": t.lexpos, "place": place})
        self.previous_end = group[-1].end        # (Clang's previous token: the `]` that closes them)
        return nxt, tokens

    # The C23 / GNU / Clang attributes that appertain to statements, and those that go on types (Clang 18)
    _STATEMENT_ATTRIBUTES = frozenset({"fallthrough", "likely", "unlikely", "nomerge", "musttail", "noinline",
                                       "always_inline", "suppress", "assume", "opencl_unroll_hint"})
    _TYPE_ATTRIBUTES = frozenset({"vector_size", "address_space", "noderef", "annotate_type", "btf_type_tag",
                                  "ext_vector_type", "matrix_type", "neon_vector_type", "neon_polyvector_type",
                                  "arm_sve_vector_bits", "riscv_rvv_vector_bits", "objc_gc", "objc_ownership",
                                  "cmse_nonsecure_call", "preserve_most", "preserve_all", "noescape"})

    @staticmethod
    def _c23_known(attribute):
        """Clang knows the attribute (its __has_c_attribute is not 0)."""
        from .cpp.clang_predefined import TABLES
        table = TABLES["x86_64-linux-gnu"]["has"]["c_attribute"]
        scope = attribute["scope"]
        key = attribute["name"] if scope is None else f"{scope}::{attribute['name']}"
        return bool(table.get(key))

    @staticmethod
    def _c23_plain(attribute):
        name = attribute["name"]
        return name[2:-2] if len(name) > 4 and name.startswith("__") and name.endswith("__") else name

    def _c23_check_arguments(self, attributes):
        """Clang's errors on the arguments of the standard attributes (ParseCXX11AttributeArgs)."""
        for attribute in attributes:
            if attribute["scope"] is not None or attribute["args"] is None:
                continue
            name = self._c23_plain(attribute)
            paren, args = attribute["args"]
            if name in ("maybe_unused", "fallthrough", "noreturn", "_Noreturn", "unsequenced", "reproducible"):
                raise self.error(paren, f"attribute '{attribute['name']}' cannot have an argument list")
            if name in ("deprecated", "nodiscard") and args and args[0].type != "STRING_LITERAL" \
                    and not str(args[0].value).startswith(('"', 'L"', 'u"', 'U"', 'u8"')):
                raise self.error(args[0].lexpos, f"expected string literal as argument of '{name}' attribute")

    def declares_no_name(self, at, stack):
        """The declaration at ``at`` has specifiers only, up to its `;` (`const T;`, `struct s;`)."""
        text = re.match(r"[\w$\s]*", self.source[at:])[0]
        words = text.split()
        if not words or self.source[at + len(text):at + len(text) + 1] != ";":
            return False
        if words[-1] in self.keywords or len(words) > 1 and words[-2] in ("struct", "union", "enum"):
            return True
        return self.is_typedef(words[-1], stack) and all(
            self.keywords.get(word) in ("QUALIFIER", "STORAGE", "STATIC", "FUNCTION_SPEC") for word in words[:-1])

    def _c23_check_place(self, attributes, place, token, nxt, tokens, parser):
        """Clang's errors for an attribute where it does not appertain (Sema), at the attribute (its scope)."""
        if place == "declaration" and nxt is not None:
            # (an error if the declaration declares no name: attributes_without_name, once its specifiers are read)
            self.c23_declarations[nxt.lexpos] = token.lexpos
        ahead = []                           # tokens read past ``nxt`` (given back to the stream at the end)

        def peek(k):
            while len(ahead) < k:
                ahead.append(next(tokens, None))
            return ahead[k - 1]
        for attribute in attributes:
            name = self._c23_plain(attribute)
            known = self._c23_known(attribute)
            label = attribute["name"] if attribute["scope"] is None else name
            if place == "chunk" and attribute["scope"] in ("gnu", "__gnu__"):
                # (Clang's processTypeAttrs: a [[gnu::...]] declaration attribute on a declarator chunk is
                # ignored with a warning, "attribute 'x' ignored, because it cannot be applied to a type")
                continue
            if place in ("type", "chunk") and known and name not in self._TYPE_ATTRIBUTES:
                if place == "chunk" and not self.tolerant \
                        and self.open_bracket([sym.type for sym in parser.symstack]) != "PARAM_OPEN":
                    # (ConvertDeclSpecToType, before the chunks' attributes)
                    if self.implicit_parameter is not None:
                        self.implicit_parameter_error(self.implicit_parameter[0], token.lexpos)
                    if self.implicit_start is not None:
                        self.implicit_int(self.implicit_start, token.lexpos)
                error = self.attribute_error(parser, token, attribute["offset"],
                                             f"'{label}' attribute cannot be applied to types")
                if place == "type" and not self.tolerant:
                    self.not_made_before(parser, error)
                if place == "chunk":        # (while the declarator's type is made, the last chunk's first)
                    error.unacted = getattr(error, "unacted", frozenset()) | {self.declarator_read(parser)[1]}
                    if not self.tolerant:
                        error.after_specified = parser.symstack[-1].type in ("*", "qualifiers", "qualifier_list", "]", ")") \
                            and not specifier_closed(parser)
                        self.not_made_before(parser, error)
                        if parser.symstack[-1].type in ("]", ")") and not specifier_closed(parser) \
                                and not getattr(error, "pending_flush", False):
                            # (the attribute is read once the chunk it stands after is made, and those outside that one)
                            error.acted_from = self.chunk_begin(parser)
                raise error
            if place == "declaration" and known and name == "fallthrough":
                if nxt is not None and self.declares_no_name(nxt.lexpos, parser.symstack):
                    continue                        # (`[[fallthrough]] T;`: the error is attributes_without_name's)
                raise self.error(attribute["offset"], f"'{label}' attribute cannot be applied to a declaration")
            if place == "statement" and nxt is not None and nxt.type == "NAME" \
                    and peek(1) is not None and peek(1).type == ":":
                continue                            # (on a label: `[[maybe_unused]] L:`)
            # (`[[noreturn]]` on what is no function: the graph builder's check_noreturn_appertains, which knows
            # the declared types — `fn_t f;` declares a function)
            if place == "statement" and known and (name not in self._STATEMENT_ATTRIBUTES or name == "fallthrough" and (
                    nxt is None or nxt.type != ";")):
                message = f"'{label}' attribute cannot be applied to a statement" if name != "fallthrough" else \
                    f"'{label}' attribute is only allowed on empty statements"
                if self.tolerant or nxt is None:
                    raise self.error(attribute["offset"], message)
                # (Sema::ActOnAttributedStmt: once the statement is read; audit9 Zc)
                self.statement_attributes.setdefault(nxt.lexpos, (attribute["offset"], message))
                continue
            if place == "statement" and known and name == "fallthrough":
                if self.enclosing_control(parser.symstack, {"SWITCH"}) is None:
                    raise self.error(attribute["offset"], "fallthrough annotation is outside switch statement")
                # (whether a case label follows is Clang's AnalysisBasedWarnings on the CFG, when the function ends:
                # the empty statement keeps the annotation's place, `fallthrough`, for the graph builder's _Flow)
                self.c23_fallthrough[nxt.lexpos] = token.lexpos
        return itertools.chain([t for t in ahead if t is not None], tokens) if ahead else tokens

    def tokens_for_parse(self, tokens, parser, resume=False):
        self.labels = {}
        self.goto_targets = {}
        self.after_colon = 0
        self.lookahead_offset, self.lookahead_type = 0, None        # (the token read last)
        self.after_asm_label, self.register_error = False, None
        self.asm_spots = {}
        self.asm_strings = {}
        self.label_scopes = []           # per open block: {name: key} of its `__label__` declarations
        self.local_labels = {}           # key -> offset of the declaration (must be defined in the function)
        self.local_label_offsets = {}
        self.declared_name_offset = 0
        self.attribute_label = None
        self.c23_fallthrough = {}        # offset of the `;` of a `[[fallthrough]];` -> offset of its `[[`
        self.c23_declarations = {}       # start of a declaration -> offset of the `[[ ]]` before it
        self.extension_marks = []        # stack heights of declarations that `__extension__` starts
        depth = self.depths = [0, 0, 0]  # open ( [ { (Clang's bracket depths)
        self.parameter_offsets = {}      # id of an unnamed parameter dict -> where its name would stand
        self.name_offsets = {}           # id of a declarator's Identifier dict -> where the name stands
        self.pointer_offsets = {}        # id of a PointerDeclarator -> where its `*` stands
        self.name_slots = {}             # id of an abstract declarator dict -> where a name would stand
        self.static_assert_offsets = {}  # id of a StaticAssertion -> offset of its tag name, else its keyword
        self.aggregate_offsets = {}      # id of a struct / union specifier with members -> offset of its tag name, else its keyword
        previous_offset = 0
        self._parser = parser
        braces = []                      # per open brace: True if it opened a block
        tag_keywords = []                # per open struct / union / enum body: its keyword
        previous_keyword = previous_tag = None
        previous_token = None
        close_pending = False
        if not resume:
            self.reset_scopes()
        hook = self.checkpoint_hook
        following = None
        previous = None
        implicit = None                  # (offset, paren depth, bracket depth) of an implicit-int declaration
        enum_head = False                # the tokens read last are `enum` or `enum tag`
        enum_base = False                # an `enum E :` was read whose enumeration is not reduced yet
        token = next(tokens, None)
        while token is not None:
            pedantic = getattr(token, "pedantic", None)
            if pedantic is not None:
                override = self.pragma_override(*pedantic)       # (`#pragma GCC|clang diagnostic`: spec 12.22.5)
                if override != "drop" and (override == "error" or not getattr(self, "gnu_extensions", False)) \
                        and not self.pedantic_silenced(pedantic[0]):
                    self.pedantic_error(*pedantic)    # a lexical GNU extension in the strict parse (lexer.py)
            if token.type == "BROKEN_GROUP" and getattr(token, "asm_group", None) and not self.tolerant \
                    and self.stack_prefix(parser, "GNU_ASM") is not None:
                token.type, token.lex_error = "GNU_ASM", None       # (an asm statement whose `)` is missing: the parser finds where)
            if token.type == "BROKEN_GROUP":
                offset, message = token.lex_error
                if self.inside_declarator(parser) and self.open_bracket(
                        [getattr(sym, "type", None) for sym in parser.symstack]) in ("(", "["):
                    self.p_error(token)             # (nothing of the kind may stand there: `int (x __attribute__`)
                kinds = [sym.type for sym in parser.symstack[-4:]]
                if kinds[-1:] == ["TYPE"] and not self.tolerant:
                    # (`int char __attribute__(aligned) x;`: what the specifiers before it say of each other)
                    saved = parser.symstack[:], parser.statestack[:]
                    try:
                        self.reduce_for(";")
                    except CParseError as error:
                        if "cannot combine with previous" in error.message:
                            raise
                    finally:
                        parser.symstack[:], parser.statestack[:] = saved
                if self.stack_prefix(parser, "INC") is not None and self.stack_prefix(parser, "NUMBER") is None:
                    self.p_error(token)             # (after an expression)
                if not getattr(token, "asm_group", None) and not self.tolerant and self.type_name_chunk_read(parser):
                    raise self.type_name_unclosed(parser, token.lexpos)
                self.typos_at_error(token)
                if kinds[-3:] == ["PARAM_OPEN", "identifiers", ","]:
                    offset, message = token.lexpos, "expected identifier"       # (`f(a, __attribute__) int a;`)
                elif kinds == ["PARAM_OPEN", "identifiers", ",", "DECL_NAME"]:
                    offset, message = token.lexpos, "expected ')'"
                elif self.stack_prefix(parser, "NUMBER") is not None and self.stack_prefix(parser, "TYPE") is None:
                    offset, message = token.lexpos, "expected expression"
                elif getattr(token, "asm_opening", False):
                    if self.knr_function is not None and not self.tolerant and self.stack_prefix(parser, ";") is not None \
                            and self.stack_prefix(parser, "TYPE") is None:
                        self.p_error(token)         # (a parameter's declaration in a K&R definition takes no asm label)
                    if self.pending_chunks and not self.tolerant and kinds[-1] in (")", "]") and (
                            self.knr_function is not None or not self.at_declarator_end(parser)):
                        self.p_error(token)         # (the declarator is acted on first: `int f(int x(...) __asm__)`)
                    if braces and braces[-1] is None and kinds[-1] in ("DECL_NAME", "direct", "declarator", ")", "]"):
                        self.p_error(token)         # (a member takes no asm label: `struct { int x __asm__; }`)
                    if self.stack_prefix(parser, "GNU_ASM") is None and not self.at_declarator_end(parser):
                        # (no asm may stand here at all: `enum asm`, `for (asm i;;)`)
                        offset, message = token.lexpos, "expected expression" if self.stack_prefix(
                            parser, "NUMBER") is not None else "expected identifier or '('"
                    elif self.stack_prefix(parser, "RETURN") is not None:
                        message = "expected 'volatile', 'inline', 'goto', or '('"
                missing = getattr(token, "missing_close", None) if message.startswith("unclosed") else None
                if missing is not None and kinds[-2:] == ["declared_list", ","] \
                        and self.in_knr_declarations(parser.symstack[:-2]):
                    # (`int f(a, b) int a, __attribute__((x)…`: no attributes there)
                    missing, offset, message = None, token.lexpos, "expected identifier or '('"
                if missing is not None:
                    offset, message = missing[0], "expected ')'"
                elif message.startswith("unclosed") and getattr(token, "asm_group", None) and not token.asm_qualifiers \
                        and token.asm_group[1:2] and self.at_declarator_end(parser):
                    # (an asm label: `int x __asm__("r" = 5;`)
                    offset, message = next((item.lexpos for item in token.asm_group[1:] if item.type != "STRING"),
                                           len(self.source)), "expected ')'" \
                        if token.asm_group[1].type == "STRING" else "expected string literal in 'asm'"
                error = self.error(offset, message)
                error.cut, error.completion = token.lexpos, completion(parser, parser.statestack)
                if missing is not None and error.completion is not None:
                    # (the attributes read so far, closed: the errors of their arguments come first)
                    error.after_previous = missing[2]
                    error.cut, error.completion = offset - (missing[1] == 1), ")) " + error.completion
                raise self.before_declarator(error, parameter=not getattr(token, "asm_opening", False) or (
                    self.parameter_read(parser)[0] is None and getattr(self, "gnu_extensions", False)))
            if getattr(token, "lex_error", None) is not None:
                raise self.error(*token.lex_error)  # an error after a reported extension (lexer.py t_NUMBER)
            if token.type == "GNU_EXTENSION" and close_pending and braces and braces[-1] is None:
                # (`struct S { … } __extension__ x;`: no specifier follows a definition, see valid_after_tag_body)
                end = previous_token.lexpos + len(getattr(previous_token, "spelling", None) or "}")
                raise self.tag_end_error(parser, end, previous_tag)
            if token.lexpos in self.attribute_starts and not self.tolerant:
                self.after_attributes(token, parser, previous, previous_token)
            if token.type == "GNU_EXTENSION" and not getattr(token, "decided", False):
                self.check_extension_in_parameters(token, parser)
                token, tokens = self.gnu_extension_run(token, tokens, parser)
                if token is None:
                    break
                continue
            if token.type == "C23_ATTRIBUTE":
                begin = token.lexpos
                token, tokens = self.c23_attributes(token, following, tokens, parser, previous)
                following = None
                if token is None:
                    break
                self.c23_starts[token.lexpos] = begin
                continue
            if (token.type == ";" and self.stack_prefix(parser, ";") is None
                    and (self.stack_prefix(parser, "TYPE") or 99) <= 2):
                # an empty declaration (stray `;`) at file scope: Clang's -Wextra-semi, an extension (an error with
                # -pedantic-errors or under a `#pragma clang diagnostic error`; audit9 W 7).
                message = "extra ';' outside of a function"
                override = self.pragma_override(token.lexpos, message)
                self.empty_declaration_seen = True      # (Clang's EmptyDecl: the unit is not empty)
                if override == "error" or (override is None and not getattr(self, "gnu_extensions", False)):
                    # (an `__extension__` that starts the definition before it has ended)
                    if not self.in_system_text(token.lexpos) and not any(
                            mark[1] >= (previous_token.lexpos if previous_token is not None else 0)
                            for mark in self.extension_marks):
                        self.pedantic_error(token.lexpos, message)
                token = following if following is not None else next(tokens, None)
                following = None
                continue
            if token.type == ";" and self.stack_prefix(parser, ";") is None \
                    and _member_list_open(_symbols_before(parser, "TYPE")):
                # an extra `;` in a member list: Clang accepts it (-pedantic-errors: "extra ';' inside a struct")
                self.require_gnu(token.lexpos, "extra ';' inside a struct or union")
                token = following if following is not None else next(tokens, None)
                following = None
                continue
            if token.type == "}" and previous == ":" and parser.symstack[-1].type == ":" \
                    and self.stack_prefix(parser, ";") is not None:
                # A label (`l:`, `case 1:`, `default:`) at the end of a compound statement: C23, accepted by
                # Clang 18 in C17 as an extension (pedantic, at the `}`).  Clang's AST gives the label a NullStmt at
                # the `:`; so does Orion, with an empty statement made at the colon.
                self.require_gnu(token.lexpos, "label at end of compound statement")
                empty = LexToken()
                empty.type = empty.value = ";"
                empty.lineno, empty.lexpos = token.lineno, previous_offset
                empty.synthetic = True
                previous = ";"
                yield empty
            if token.type == "}" and getattr(self, "gnu_extensions", False) and not self.tolerant \
                    and self.stack_prefix(parser, "}") is None \
                    and _symbols_before(parser, ";")[-1:] == ["member_list"]:
                # (`struct s { int a }`: the last `;` of a member list may be missing, an extension — ext_expected_semi_
                # decl_list; the strict parse stops at the `}`; audit9 Zc)
                made = LexToken()
                made.type = made.value = ";"
                made.lineno, made.lexpos = token.lineno, token.lexpos
                made.synthetic = True
                previous = ";"
                yield made
            if close_pending:            # the `}` before this token has been read: its block's labels end here
                close_pending = False
                opened = braces.pop() if braces else False
                if opened:
                    self.label_scopes.pop()
                elif opened is None and not self.valid_after_tag_body(
                        token, following if following is not None else (following := next(tokens, None))):
                    # Clang (Parser::ParseClassSpecifier / ParseEnumSpecifier): a definition followed by a token that
                    # cannot follow a type specifier is taken for a missing `;`, reported at the end of the `}`
                    end = previous_token.lexpos + len(getattr(previous_token, "spelling", None) or "}")
                    raise self.tag_end_error(parser, end, previous_tag)
            if self.after_asm_label:
                self.report_register(token.lexpos)
            if self.after_asm_label and token.type not in ("=", ",", ";"):
                # after an asm label: an initializer, the next declarator or the end of the declaration
                # (`int f(void) __asm__("g") { … }` is no function definition: Clang rejects it too)
                self.after_label_error(token, parser)
            self.declarator_labelled = self.after_asm_label
            self.after_asm_label = False
            if token.type == "GNU_ASM":
                if self.stack_prefix(parser, "GNU_ASM") is not None:
                    # a GNU asm statement / file-scope asm: the qualifiers and the parenthesized group are parsed
                    if token.after_attribute is not None:
                        raise self.error(token.after_attribute[0], "an attribute list cannot appear here")
                    tokens = itertools.chain(token.asm_group, [following] if following is not None else [], tokens)
                    following = None
                elif self.at_declarator_end(parser):
                    if token.after_attribute is None or self.tolerant or self.reading_function_declarator(parser):
                        self.asm_label(token)       # (else not read: a `;` is wanted there, declaration_head)
                    self.after_asm_label = True
                    self.previous_end = max((item.lexpos + len(item.value) for item in token.asm_group
                                             if isinstance(item.value, str)), default=self.previous_end)
                    if token.after_attribute is not None:
                        # Clang takes attributes before the asm label only after a function's declarator: the
                        # declaration head checks it once the declarator is reduced
                        self.attribute_label = token.after_attribute[1]
                    ended = token.after_attribute[1] if token.after_attribute is not None else None
                    token = following if following is not None else next(tokens, None)
                    following = None
                    if token is None:
                        self.report_register(len(self.source))
                    elif ended is not None and self.attribute_label is not None and not self.tolerant \
                            and not self.reading_function_declarator(parser):
                        token.default_argument = ended      # (the declarator is read up to there)
                    continue
                elif self.knr_function is not None and self.stack_prefix(parser, ";") is not None \
                        and "PARAM_OPEN" not in [sym.type for sym in parser.symstack][-2:]:
                    raise self.knr_missing_semicolon(token.lexpos, parser)
                else:
                    if not self.tolerant:
                        self.name_shifted()
                        self.implicit_start = implicit[0] if implicit is not None else None
                        if self.implicit_parameter is not None and self.stack_prefix(parser, "PARAM_OPEN") is not None:
                            self.implicit_parameter_error(self.implicit_parameter[0], token.lexpos)
                        self.p_error(token)
                    self.unexpected(token.lexpos)       # `return __asm__("x") 1;`, a parameter, a member …
            if token.type == "NAME" and token.value == "__declspec" and not self.tolerant:
                if following is None:
                    following = next(tokens, None)
                if following is not None and following.type == "(":
                    if parser.symstack[-1].type == ";":
                        # (the declaration before it is acted on first: `[[deprecated]] T; __declspec(…) int x;`)
                        self.lookahead_offset, self.lookahead_type = token.lexpos, "TYPE"
                        token.type = "TYPE"
                        yield token
                    # Clang knows the keyword and rejects it without -fdeclspec / -fms-extensions, there
                    raise self.error(token.lexpos, "'__declspec' attributes are not enabled; use '-fdeclspec' or "
                                                   "'-fms-extensions' to enable support for __declspec attributes")
            if enum_base and token.type != "{":
                self.end_of_enum_base(token, parser)
            if token.type == "NAME":
                token.statement_start = self.stack_prefix(parser, "RETURN") is not None
                builtin = _BUILTINS.get(token.value)
                if builtin and self.stack_prefix(parser, builtin) is not None:
                    if following is None:
                        following = next(tokens, None)
                    if following is not None and (following.type == "(" or builtin == "BUILTIN_VECTORELEMENTS"):
                        token.type = builtin          # (a keyword of Clang 18: also without its `(`)
                if token.type == "NAME" and self.stack_prefix(parser, "LABEL_NAME") is not None:
                    if following is None:
                        following = next(tokens, None)
                    if previous in ("GOTO", "AND") or (following and following.type == ":"):
                        token.type = "LABEL_NAME"       # (`&&l`: the strict parse reports the extension there)
                if token.type == "NAME" and token.value in _FLOAT_N and (
                        getattr(token, "in_system", False) or token.value in _FLOAT_KEYWORDS) \
                        and not self.is_typedef(token.value, parser.symstack):
                    if following is None:
                        following = next(tokens, None)
                    # `typedef float _Float32;` declares it (right after specifiers); `f(_Float32, int)` uses it
                    # (a keyword of Clang's outside a system header is the type: `typedef _Float16;`)
                    declared = ((getattr(token, "in_system", False) or token.value not in _FLOAT_KEYWORDS)
                                and following is not None and following.type in {";", ","}
                                and previous in {"TYPE", "TYPEDEF_NAME", "QUALIFIER", "STORAGE"}
                                and self.stack_prefix(parser, "DECL_NAME") is not None)
                    token.type = "DECL_NAME" if declared else "TYPE"
                if token.type == "NAME" and token.value in SOFT_TYPEDEFS \
                        and not self.user_declared(token.value, parser.symstack) \
                        and self.stack_prefix(parser, "TYPEDEF_NAME") is not None:
                    token.type = "TYPE"         # (Clang's predeclared typedef name, where a type name may stand)
                if token.type == "NAME":
                    token.type = self.classify_name(token, parser)
                    if token.value in _KEYWORD_BUILTINS and not self.tolerant:
                        self.check_keyword_name(token, parser)
                    if token.type in ("DECL_NAME", "ENUM_NAME") and not self.tolerant:
                        self.check_redeclared_kind(token, parser)
                    if token.type in ("DECL_NAME", "NAME", "MEMBER_NAME") and following is None \
                            and token.lexpos in self.attribute_starts and not self.tolerant:
                        following = next(tokens, None)
                    if token.type in ("DECL_NAME", "NAME", "MEMBER_NAME") and token.lexpos in self.attribute_starts \
                            and (following is None or following.type != "(" or token.type != "NAME"
                                 or self.stack_prefix(parser, "RETURN") is None) \
                            and self.attributes_begin_declaration(token, parser, previous, previous_token):
                        if self.is_declared(token.value, parser.symstack) \
                                and self.stack_prefix(parser, "RETURN") is not None:
                            raise self.error(token.lexpos, "expected identifier or '('")    # (Clang's annot_non_type)
                        token.type = "NAME"
                        yield self.implicit_specifiers(token)
                        continue
                    if token.type in ("DECL_NAME", "NAME", "MEMBER_NAME") and not self.tolerant \
                            and self.stack_prefix(parser, "TYPEDEF_NAME") is not None \
                            and self.stack_prefix(parser, "NAME") is None:
                        if following is None:
                            following = next(tokens, None)
                        try:
                            self.unknown_type_name(token, following, parser)
                        except CParseError:
                            if parser.symstack[-1].type in (";", "}"):
                                # (the declaration that ended just before is acted on first: `extern; x y;`; Zg)
                                self.lookahead_offset, self.lookahead_type = token.lexpos, "TYPEDEF_NAME"
                                token.type = "TYPEDEF_NAME"
                                yield token
                            raise
                        if self.parameter_without_specifiers(token, following, parser):
                            token.type = "NAME"
                            yield self.implicit_specifiers(token)
                            continue
                    if token.type == "DECL_NAME":
                        self.declared_name_offset = token.lexpos
                    if token.type == "DECL_NAME" and not self.implicit_int_allowed(token.lexpos) \
                            and self.at_external_start(parser):
                        implicit = [token.lexpos, depth[0], depth[1], True, token.value]  # implicit int
                    elif token.type == "DECL_NAME" and self.implicit_parameter is not None \
                            and not self.implicit_parameter[3]:
                        self.implicit_parameter[0], self.implicit_parameter[3] = token.lexpos, True
                    elif token.type == "DECL_NAME" and implicit is not None and not implicit[3]:
                        implicit[0], implicit[3] = token.lexpos, True      # (Clang: at the declarator's name)
            elif token.type in {"(", "*", "[", ":"} and (
                    token.type != ":" and self.parameter_without_specifiers(token, None, parser)
                    or self.attributes_begin_declaration(token, parser, previous, previous_token)):
                yield self.implicit_specifiers(token)
                continue
            elif token.type in {"(", "*"} and not self.implicit_int_allowed(token.lexpos) \
                    and self.at_external_start(parser):
                implicit = [token.lexpos, depth[0], depth[1], False]     # `(*f)();` / `*p;` with implicit int
            elif token.type == "FUNCTION_SPEC" and token.value == "_Noreturn" and not self.tolerant \
                    and self.knr_function is None and self.stack_prefix(parser, "=") is not None \
                    and _symbols_before(parser, "=")[-1:] in (["first_head"], ["implicit_head"]) \
                    and self.reading_function_declarator(parser):
                # (a parser's error: before the function is acted on, its attributes too)
                raise self.before_declarator(self.attribute_error(parser, token, token.lexpos,
                                                                  "'_Noreturn' keyword must precede function declarator"))
            elif token.type == "TYPE" and token.value == "__auto_type":
                try:
                    self.require_gnu(token.lexpos, "__auto_type")
                except CParseError as error:
                    raise self.before_declarator(error)         # (`f(a) __auto_type a;`)
            elif token.type == "_ATOMIC":
                if following is None:
                    following = next(tokens, None)
                if following is None or following.type != "(":
                    token.type = "QUALIFIER"
            elif token.type == "(" and (prefix := self.stack_prefix(parser, "PARAM_OPEN")) is not None:
                if self.stack_prefix(parser, "(") is None:
                    token.type = "PARAM_OPEN"
                else:
                    # In a parameter declaration, (T) starts an abstract
                    # function declarator when T is a visible typedef name.
                    if following is None:
                        following = next(tokens, None)
                    if following is not None and (following.type in {"TYPE", "STORAGE", "STATIC", "FUNCTION_SPEC", "QUALIFIER", "_ALIGNAS", "_ATOMIC", "STRUCT", "UNION", "ENUM", ")"}
                            or (following.type == "NAME" and self.is_typedef(following.value, parser.symstack[:prefix]))
                            or (following.type == "NAME" and following.value in _FLOAT_KEYWORDS
                                and not self.is_typedef(following.value, parser.symstack[:prefix]))):
                        token.type = "PARAM_OPEN"
            elif token.type == "_ALIGNAS" and previous == "(" and parser.symstack[-2].type != "FOR" \
                    and (self.tolerant or token.lexpos not in self.attribute_starts) \
                    and stack_prefix(parser, "NUMBER") is not None:
                # (a `(` where an expression may start: Clang's isTypeIdInParens takes `_Alignas` for no type name —
                # it is no type specifier or qualifier — and parses an expression: `(_Alignas(8) int){1}`,
                # `sizeof(_Alignas(8) int)`, `__typeof__(_Alignas(8) int)`; audit9 Z.  Attributes before it do begin one)
                raise self.error(token.lexpos, "expected expression")
            elif token.type in ("STORAGE", "STATIC", "FUNCTION_SPEC") and previous == "(" and not self.tolerant \
                    and parser.symstack[-2].type != "FOR" and self.stack_prefix(parser, "NUMBER") is not None:
                # (`sizeof(static int)`: as `_Alignas`)
                error = self.error(token.lexpos, "expected expression")
                if token.lexpos in self.attribute_starts and not getattr(error, "pending_flush", False):
                    error.cut, error.completion = token.lexpos, completion(parser, parser.statestack)
                raise error
            elif token.type == "=" and braces and braces[-1] is None and self.member_parameter(parser):
                # (`struct { int (*f)(int x = 5); }`: Clang keeps the tokens of a default argument in a class for the end
                # of the class and, in C, never looks at them; spec 12.22.23 K7)
                nested, begins = 0, token.lexpos
                while True:
                    token, following = following if following is not None else next(tokens, None), None
                    if token is None or not nested and token.type in (",", ")", ";", "}"):
                        break
                    nested += 1 if token.value in ("(", "[", "{") else -1 if token.value in (")", "]", "}") else 0
                if token is None:
                    break
                token.default_argument = begins         # (where the declarator before it ended)
                continue
            elif token.type == ":" and previous == "?":
                # (`a ?: b`: Clang reports the extension at the `:` as it reads it, before an extension in `b`.
                # An undeclared identifier in `a` is a delayed typo that Sema::ActOnConditionalOp corrects once
                # the whole conditional is read: it comes after the extension — this `:` ends nothing; audit9 Y)
                self.expression_goes_on = True
                try:
                    self.require_gnu(token.lexpos, "conditional with omitted operand")
                finally:
                    self.expression_goes_on = False
            elif token.type == "," and not self.tolerant and self.comma_ends_expression(
                    parser, following := following if following is not None else next(tokens, None)):
                self.p_error(token)
            elif token.type == ":" and enum_head:
                if following is None:
                    following = next(tokens, None)
                if self.enum_base_colon(parser, following):
                    token.type = "ENUM_COLON"
            elif token.type == "{":
                for kind in ("FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN"):
                    if self.stack_prefix(parser, kind) is not None:
                        token.type = kind
                        if kind == "GNU_BLOCK_OPEN":       # `({`: Clang -pedantic-errors reports it at the `{`
                            self.require_gnu(token.lexpos, "statement expression")
                            if not any(sym.type == "FUNCTION_OPEN" for sym in parser.symstack):
                                # (Parser::ParseParenExpression: outside a function body, at the `(`; audit9)
                                raise self.attribute_error(parser, token, previous_offset,
                                                           "statement expression not allowed at file scope")
                        break
            if token.type in {"FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN", "PARAM_OPEN", "FOR", "IF", "WHILE", "DO", "SWITCH"}:
                token.scope = {}
            if hook is not None and len(parser.statestack) <= 3 and hasattr(token, "idx")                     and self.at_external_start(parser, token.type):
                hook(token)
            self.implicit_pending = implicit is not None
            self.implicit_start = implicit[0] if implicit is not None else None
            if self.knr_function is not None and not self.tolerant:
                self.knr_token(token, parser)
            if previous == "," and token.lexpos in self.attribute_starts and self.knr_function is not None \
                    and not self.tolerant and getattr(self, "collect_pedantic", None) is None \
                    and parser.symstack[-1].type == "," \
                    and parser.symstack[-2].type == "declared_list" \
                    and self.in_knr_declarations(parser.symstack[:-2]):
                # (`f(a, b) int a, __attribute__((x)) b;`: ParseKNRParamDeclarations reads no attributes after
                # the `,`, unlike ParseDeclGroup; audit9 Z)
                raise self.attribute_error(parser, token, self.attribute_starts[token.lexpos],
                                           "expected identifier or '('")
            for entry in (self.implicit_parameter, implicit) if self.tolerant else ():
                if entry is not None and len(entry) > 4 and previous_offset == entry[0] \
                        and token.lexpos != entry[0] and token.type in _DECLARATION_SPECIFIER_TOKENS:
                    # (`x int y;`: as unknown_type_name)
                    raise self.error(entry[0], f"unknown type name '{entry[4]}'")
            entry = self.implicit_parameter
            if entry is not None and not entry[3] and token.type != "DECL_NAME" and entry[0] == previous_offset \
                    and previous in ("*", "(", "QUALIFIER"):
                # (no name yet, `f(const *)`: it would stand here, unless a `*`, a `(` or a qualifier goes on)
                entry[0] = getattr(token, "default_argument", token.lexpos)
            elif entry is not None and not entry[3] and previous == "PARAM_OPEN" and entry[0] == previous_offset:
                entry[0], entry[3] = token.lexpos, True         # (`f(const (int))`: after the `(`)
            if entry is not None and token.type in ("=", ",", ";", ")", ":") and self.implicit_place != "member" \
                    and (depth[0], depth[1]) == tuple(entry[1:3]):
                self.implicit_parameter = None
                self.implicit_parameter_error(entry[0], token.lexpos)
            if implicit is not None and (self.tolerant or not self.defer_implicit_int()):
                self.implicit_int(implicit[0], token.lexpos)
            if token.type == "FUNCTION_OPEN" and not self.tolerant and any(
                    sym.type == "STORAGE" and sym.value == "typedef" or sym.type in ("specifiers", "modifiers")
                    and "typedef" in sym.value for sym in parser.symstack[:4]) and self.declarator_read(parser)[0]:
                # (Parser::ParseDeclGroup: before the parameter declarations and Sema; of a function's declarator only,
                # `typedef int x[-1] { }` lacks a `;`: spec 12.22.22)
                raise self.before_declarator(self.attribute_error(parser, token, token.lexpos,
                                                                  "function definition declared 'typedef'"))
            if implicit is not None and token.type in ("=", ",", ";", "FUNCTION_OPEN") \
                    and (depth[0], depth[1]) == tuple(implicit[1:3]) \
                    and (token.type == "FUNCTION_OPEN"
                         or not any(sym.type in ("old_head", "implicit_old_head") for sym in parser.symstack)) \
                    and self.stack_prefix(parser, token.type) is not None:
                # Clang reports the missing type specifier once the declarator is complete (it acts on the
                # declarator: `=` `,` `;`, or the body of a definition after its K&R declarations); a syntax error
                # inside the declarator comes first (`typeof(g) a;` without GNU keywords: at `a`)
                if token.type == "FUNCTION_OPEN" and self.knr_function is not None and not self.tolerant:
                    self.knr_undeclared(parser, token.lexpos)
                try:
                    self.implicit_int(implicit[0], token.lexpos)
                except CParseError as error:
                    # (the text up to here, completed: the parameters are acted on whatever the body holds)
                    error.cut, error.completion = token.lexpos, completion(parser, parser.statestack)
                    raise
            self.lookahead_offset, self.lookahead_type = getattr(token, "default_argument", token.lexpos), token.type
            kind = _OPENING.get(token.type)
            if kind is not None:
                # Clang 18 counts parentheses, brackets and braces apart (measured: 100 blocks holding 160
                # parentheses are accepted): "fatal error: bracket nesting level exceeded maximum of 256"
                depth[kind] += 1
                if depth[kind] > _BRACKET_DEPTH:
                    raise self.error(token.lexpos, f"bracket nesting level exceeded maximum of {_BRACKET_DEPTH}")
            elif token.type in _CLOSING:
                depth[_CLOSING[token.type]] -= 1
            if token.type in ("FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN"):
                braces.append(True)
                self.label_scopes.append({})
            elif token.type == "{":
                # (None: the body of a struct / union / enum definition)
                if previous in ("TAG_NAME", "STRUCT", "UNION", "ENUM"):
                    self.offsetof_definition(parser, previous_token)
                    braces.append(None)
                    tag_keywords.append(previous_keyword)
                else:
                    braces.append(False)
            elif token.type == "}":
                close_pending = True
                if braces and braces[-1] is None:
                    previous_tag = tag_keywords.pop()
            if not self.tolerant and token.lexpos in self.attribute_starts and token.type != ")" \
                    and previous in ("DECL_NAME", "]", ")") \
                    and [sym.type for sym in parser.symstack[-3:-1]] in (["specifiers", "("], [",", "("]) \
                    and parser.symstack[-1].type in ("DECL_NAME", "direct", "declarator"):
                # (`int (x __attribute__((unused)) = 1`: a parenthesized declarator wants its `)` there; audit9 Zg)
                raise self.before_declarator(self.attribute_error(parser, token, self.attribute_starts[token.lexpos],
                                                                  "expected ')'"))
            if token.type == ":" and token.lexpos in self.attribute_starts and not self.tolerant \
                    and previous in ("DECL_NAME", "]", ")") and braces and braces[-1] is None \
                    and not (previous == ")" and specifier_closed(parser)):
                # (`struct { int x __attribute__((aligned(4))) : 2; }`: the attributes of a bit-field follow its width)
                error = self.attribute_error(parser, token, token.lexpos, "expected ';' at end of declaration list")
                error.unacted = getattr(error, "unacted", frozenset()) | {-1}   # (no other analysis: it reads the width)
                raise error
            if (previous in ("DECL_NAME", "]") and token.type in ("[", "(", "PARAM_OPEN", ")")
                or previous == ")" and token.type in ("[", "(", "PARAM_OPEN") and not self.tolerant
                    and not specifier_closed(parser)
                    and self.stack_prefix(parser, "INC") is None and (
                        self.declarator_read(parser)[1] is not None or self.parameter_read(parser)[1] is not None)) \
                    and token.lexpos in (getattr(self, "attribute_starts", None) or {}):
                try:
                    self.attributes_end_declarator(token, parser)
                except CParseError as error:
                    if previous == ")" and not getattr(error, "pending_flush", False) \
                            and not getattr(error, "implicit_int", False) and self.open_bracket([sym.type for sym in parser.symstack]) == "PARAM_OPEN":
                        # (the parameter is acted on before its `)` is wanted)
                        self.lookahead_offset, self.lookahead_type = token.lexpos, ")"
                        token.type = ")"
                        yield token
                    raise
            yield token
            if self.modifier_implicit is not None:
                # `static f(a)`, `const *p`: the token opened the declarator (p_gnu_implicit_specifiers)
                opened = _OPENING.get(token.type)
                entry = [token.lexpos, depth[0] - (opened == 0), depth[1] - (opened == 1), token.type == "DECL_NAME"]
                if token.type == "DECL_NAME":
                    entry.append(token.value)
                if self.modifier_implicit == "inner":
                    self.implicit_parameter = entry
                else:
                    implicit = entry
                self.modifier_implicit = None
                self.implicit_start = implicit[0] if implicit is not None else None
            if token.type == "*" and previous == "GOTO":
                self.require_gnu(token.lexpos, "computed goto")     # (before its operand: `goto *u;`; audit9 Zc)
            if token.type == "ELLIPSIS":
                self.range_extension(token, parser)
            elif token.type == ":" and len(parser.symstack) > 3 and parser.symstack[-2].type == "conditional" \
                    and (parser.symstack[-3].type == "CASE" or (parser.symstack[-3].type == "ELLIPSIS"
                                                                and "CASE" in (s.type for s in parser.symstack[-5:]))):
                # (Sema::ActOnCaseExpr, before the statement: `case u: x = (v);` reports `u`; audit9 Z)
                self.typos_corrected(parser.symstack[-3].lexpos)
                case = next(sym for sym in reversed(parser.symstack) if sym.type == "CASE")
                if self.enclosing_control(parser.symstack, {"SWITCH"}) is None:
                    # (Sema::ActOnCaseStmt, before the statement too)
                    raise self.error(case.lexpos, "'case' statement not in switch statement")
            if token.type == "FUNCTION_OPEN":
                # The header has reduced before the first body token is read.
                head = next(sym for sym in reversed(parser.symstack)
                            if sym.type in {"first_head", "old_head", "implicit_head", "implicit_old_head"})
                constructor = self.definition_declarator(head.value, token.lexpos)
                if head.type in {"old_head", "implicit_old_head"}:
                    declarations = next(sym.value for sym in reversed(parser.symstack) if sym.type == "old_declarations")
                    self.check_identifier_declarations(constructor["parameters"], declarations, token.lexpos)
                    self.knr_function = None
                    self.act_on_deferred_head(token, parser)
                    del self.identifier_lists[id(constructor)]
                    # (only the parameters: the enumerators, tags of their declarations were the prototype scope's
                    # of ParseKNRParamDeclarations, closed before the body; audit9 Z)
                    listed = {p["name"] for p in constructor["parameters"]}
                    token.scope.update({k: (False if v is KR_PENDING else v) for k, v in head.scope.items()
                                        if self.tolerant or k in listed})
                    if not self.tolerant:
                        for name in [k for k in head.scope if k not in listed]:
                            del head.scope[name]
                else:
                    parameters = constructor["parameters"]
                    if parameters and parameters[0]["type"] == "Identifier":
                        # C89: `f(a, b) { … }` — undeclared parameters are int (the lenient tier only)
                        name = constructor
                        while name.get("type") != "Identifier":
                            name = name["declarator"]
                        self.knr_function, self.knr_names = self.name_offsets.get(id(name)), {}
                        self.check_identifier_declarations(parameters, [], token.lexpos)
                        self.knr_function = None
                        self.act_on_deferred_head(token, parser)
                        self.identifier_lists.pop(id(constructor), None)
                    if len(parameters) != 1 or id(parameters[0]) not in self.void_parameters:
                        for param in parameters:
                            if param["type"] == "Parameter" and self.declarator_name(param["declarator"]) is None:
                                # C23, which Clang 18 accepts in C17 as an extension (pedantic: at the parameter)
                                # — as the definition starts: what is wrong in its declarator comes first
                                try:
                                    self.require_gnu(self.parameter_offsets.get(id(param), token.lexpos),
                                                     "unnamed parameter in a function definition")
                                except CParseError as error:
                                    if not getattr(error, "pending_flush", False):
                                        error.process_at = token.lexpos
                                    raise
                    opening = self.prototype_openings[id(constructor)]
                    if hasattr(opening, "star_offset"):
                        # Clang (CheckParmsForFunctionDef): at the parameter whose type has the `[*]` (its name,
                        # or where the name would be)
                        raise self.error(self.star_parameter_offset(parameters, opening.star_offset),
                                         "variable length array must be bound in function definition")
                    token.scope.update({k: (False if v is KR_PENDING else v) for k, v in opening.scope.items()})
            if previous == ":":
                self.after_colon = token.lexpos
            enum_head = token.type == "ENUM" or (token.type == "TAG_NAME" and previous == "ENUM")
            enum_base = token.type == "ENUM_COLON" or (enum_base and "ENUM_COLON" in
                                                       [getattr(s, "type", None) for s in parser.symstack])
            previous = token.type
            previous_offset = token.lexpos
            previous_token = token
            if not getattr(token, "synthetic", False):
                self.previous_end = _token_end(self.source, token.lexpos)
            if token.type in ("STRUCT", "UNION", "ENUM"):
                previous_keyword = token.value
            token = following if following is not None else next(tokens, None)
            following = None

    _SPECIFIER_STARTS = frozenset({"TYPE", "QUALIFIER", "STORAGE", "STATIC", "FUNCTION_SPEC", "STRUCT", "UNION",
                                   "ENUM", "_ALIGNAS", "_ATOMIC", "GNU_TYPEOF", "TYPEDEF_NAME"})

    _ENUM_BASE_SYMBOLS = frozenset({"builtin_specs", "named_specs", "modifiers", "modifier", "type_specifier",
                                    "TYPE", "QUALIFIER", "STORAGE", "STATIC", "FUNCTION_SPEC", "TYPEDEF_NAME",
                                    "alignment", "atomic_type", "enumeration", "aggregate"})

    def end_of_enum_base(self, token, parser):
        """``token`` ends the fixed underlying type of `enum E : T` without a `{` (Clang's ParseEnumSpecifier, as
        it meets the token): an unnamed enumeration must be a definition (at the token); a named one not followed
        by `;` is a reference with a base, -Welaborated-enum-base (DefaultError, at the `:`)."""
        stack = parser.symstack
        kinds = [getattr(sym, "type", None) for sym in stack]
        if "ENUM_COLON" not in kinds:
            return
        at = len(kinds) - 1 - kinds[::-1].index("ENUM_COLON")
        symbols = _symbols_before(parser, "TYPEDEF_NAME")
        if not self.tolerant and symbols and symbols[at + 1:] in ([], ["modifiers"]):
            return                          # (no type specifier yet: "unknown type name", "expected a type")
        if at < 1 or any(k not in self._ENUM_BASE_SYMBOLS for k in kinds[at + 1:]) or at + 1 == len(kinds):
            return
        kind = self.classify_name(token, parser) if token.type == "NAME" else token.type
        retained = self.stack_prefix(parser, kind)
        if retained is not None and retained > at:
            return                          # (the token continues the type)
        # (the extension is reported as the base is read, before what follows it)
        self.require_gnu(stack[at].lexpos, "enumeration types with a fixed underlying type are a Clang extension")
        if kinds[at - 1] != "TAG_NAME":
            raise self.error(token.lexpos, "unnamed enumeration must be a definition")
        if token.type != ";":
            self.default_error(stack[at].lexpos, "non-defining declaration of enumeration with a fixed underlying "
                                                 "type is only permitted as a standalone declaration; missing list "
                                                 "of enumerators?")

    def enum_base_colon(self, parser, following):
        """The `:` after `enum` / `enum tag` starts a fixed underlying type (Clang's ParseEnumSpecifier; audit7
        R7): always, but in a `_Generic` association (its `:`), and in a member declaration only when a
        declaration specifier follows (Clang's isEnumBase; else it is a bit-field's width)."""
        if self.stack_prefix(parser, ":") is None:
            return True
        kinds = [getattr(sym, "type", None) for sym in parser.symstack]
        generic = max((i for i, k in enumerate(kinds) if k == "_GENERIC"), default=-1)
        body = max((i for i, k in enumerate(kinds) if k == "{"), default=-1)
        if generic > body or following is None:
            return False
        return following.type in self._SPECIFIER_STARTS or (
            following.type == "NAME" and self.is_typedef(following.value, parser.symstack))

    _AFTER_TAG = frozenset({";", "*", "(", ")", ",", "[", "ELLIPSIS", ":", "QUALIFIER", "STATIC", "_ATOMIC"})

    _TYPE_STARTS = frozenset({"TYPE", "STRUCT", "UNION", "ENUM", "GNU_TYPEOF"})

    def valid_after_tag_body(self, token, following):
        """What may follow `struct S { … }` / `enum E { … }` (Clang, C): Parser::isValidAfterTypeSpecifier and
        DiagnoseMissingSemiAfterTagDefinition.  An identifier is a declarator unless `*` or another identifier
        follows it; a qualifier, storage class or `inline` unless a type specifier keyword follows it (then
        it starts the next declaration); `}` (a member list ending without `;`: an extension)."""
        kind = token.type
        after = following.type if following is not None else None
        parser = getattr(self, "_parser", None)
        kinds = [getattr(s, "type", None) for s in parser.symstack] if parser is not None and kind == "{" else []
        if "ENUM_COLON" in kinds and "aggregate_keyword" in kinds[len(kinds) - kinds[::-1].index("ENUM_COLON"):]:
            return True         # (`enum E : struct S { … } { … }`: the type of an enum base, then the enumerators)
        if kind in ("QUALIFIER", "STATIC", "_ATOMIC") or (kind == "STORAGE" and token.value != "_Thread_local") \
                or (kind == "FUNCTION_SPEC" and token.value == "inline"):
            return after not in self._TYPE_STARTS
        if kind in self._AFTER_TAG or kind == "}":
            return True
        if kind == "NAME":
            return after not in ("*", "NAME")
        return False

    def declarations_end(self, limit):
        """The offset just after the last top-level `;` or `}` before ``limit``: the declarations that end there
        are complete (strings, character constants and line markers skipped)."""
        source, depth, at, end = self.source, 0, 0, 0
        while at < limit:
            c = source[at]
            if c == "#" and (at == 0 or source[at - 1] in "\r\n"):
                newline = source.find("\n", at)
                at = limit if newline < 0 else newline + 1
                continue
            if c in "\"'":
                close = at + 1
                while close < limit and source[close] != c and source[close] not in "\r\n":
                    close += 2 if source[close] == "\\" else 1
                at = close + 1
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(0, depth - 1)
                if c == "}" and depth == 0:
                    end = at + 1
            elif c == ";" and depth == 0:
                end = at + 1
            at += 1
        return end

    def typos_at_error(self, token):
        """The parser stops at ``token``: which delayed typos Clang corrects before it reports that.  The construct
        that misses a token corrects its own once it is read — parentheses, a subscript, a call's arguments
        (only those inside it), a condition, an initializer … — or reports the missing token first: the `;` of an
        expression statement, the `:` of `?:`, the `)` of `(T)(…)`, the `]` of a designator or of
        `__builtin_offsetof`'s member, the `,` of a builtin with a syntax of its own.  True for the latter."""
        parser = self._parser
        stack = parser.symstack
        kinds = [getattr(sym, "type", None) for sym in stack]
        depth, at = 0, None
        if kinds[-4:-1] == ["(", "type_name", ")"]:
            self.typos_corrected(stack[-2].lexpos)      # (`(int)u 1`: a cast's operand, as p_cast)
        elif kinds[-3:-1] == ["(", "expression"] and kinds[-1] == ")":
            self.typos_corrected(stack[-3].lexpos)      # (`(u) 1;`: parentheses read, not reduced yet)
        elif kinds[-1] == "]" and "[" in kinds[-5:-1]:
            # (`struct q x[u] 5;`: an array declarator read, not reduced yet, as p_array_suffix; audit9 Zg)
            i = len(kinds) - 1 - kinds[::-1].index("[")
            if kinds[i - 1] in ("direct", "DECL_NAME", "abstract_direct") or kinds[i - 1] in (
                    "specifiers", "PARAM_OPEN", "(", "qualifiers", "*", "qualifier_list"):
                self.typos_corrected_in(stack[i].lexpos, stack[i - 1].value, stack[i - 1])
        if kinds[-4:] == ["postfix", "[", "expression", "]"]:
            self.typos_corrected(getattr(stack[-4], "span", (stack[-3].lexpos,))[0])    # (`p[u] 1`: as p_postfix)
        for i in range(len(kinds) - 1, 0, -1):
            if kinds[i] in (")", "]", "}"):
                depth += 1
            elif kinds[i] in ("(", "[", "{", "PARAM_OPEN", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
                if not depth:
                    at = i
                    break
                depth -= 1
        question = _symbols_before(parser, ":")
        if question[-2:] == ["?", "expression"] and len(question) - 2 > (at or 0):
            return True
        if at is None:
            return False
        before = kinds[at - 1]
        if kinds[at] == "[":
            if before != "postfix" and before not in self._EXPRESSION_SYMBOLS:
                return before in ("offset_member", "MEMBER_NAME") \
                    or before in ("designators", "designator", "{", ",") and "{" in kinds
            if self.stack_prefix(parser, "]") is not None:
                self.typos_corrected(stack[at].lexpos)
        elif kinds[at] == "(":
            if before.startswith("BUILTIN_") or kinds[max(at - 3, 0):at] == ["(", "type_name", ")"]:
                return True
            callee = getattr(stack[at - 1], "value", None)
            callee = callee.get("name") if isinstance(callee, dict) else callee
            if callee == "__builtin_choose_expr":
                return True
            if before not in ("IF", "WHILE", "SWITCH", "FOR") and self.stack_prefix(parser, ")") is not None:
                self.typos_corrected(stack[at].lexpos)
        elif kinds[at] in ("BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
            symbols = _symbols_before(parser, ";")
            return symbols[-1:] == ["optional_expression"] and symbols[-2] != "RETURN"
        return False

    _NO_EXPRESSION = frozenset({"{", "}", "BLOCK_OPEN", "FOR", "WHILE", "IF", "ELSE", "GOTO"})

    def comma_ends_expression(self, parser, following):
        """The comma operator is not taken before a token that cannot start an expression (Clang's
        ParseRHSOfBinaryExpression, isNotExpressionStart): the expression ends before the `,` (audit9 Zc)."""
        if following is None or not (following.type in self._NO_EXPRESSION
                                     or following.type in _DECLARATION_SPECIFIER_TOKENS
                                     or (following.type == "NAME"
                                         and self.is_typedef(following.value, parser.symstack))):
            return False
        symbols = _symbols_before(parser, ",")
        # (the operand of a cast in parentheses is read as a list of expressions, ParseSimpleExpressionList)
        return symbols[-1:] == ["expression"] and symbols[-5:-1] != ["(", "type_name", ")", "("]

    def name_shifted(self):
        """An undeclared identifier the parser has shifted but not reduced: looked up now."""
        top = self._parser.symstack[-1] if getattr(self, "_parser", None) is not None else None
        # (not a name of a local label list, an asm operand or an asm goto label: `asm_name`)
        if top is not None and top.type == "NAME" and not self.tolerant and self.stack_prefix(self._parser, "+") \
                is not None and not self.is_declared(top.value, self._parser.symstack) \
                and not _implicitly_declared(top.value):
            # an undeclared identifier the parser has shifted but not reduced (`u8'a'`): Clang reports it first
            self.undeclared(top)

    def member_parameter(self, parser):
        """The parser has read a parameter of the member declarator being read, in no bracket of another kind."""
        kinds = [sym.type for sym in parser.symstack]
        body = max((i for i, kind in enumerate(kinds) if kind == "{"), default=0)
        kinds, opened, at = kinds[body + 1:], [], 0
        if "specifiers" not in kinds or kinds[-1] in ("PARAM_OPEN", ","):
            return False
        for at, kind in enumerate(kinds):
            if kind in ("(", "[", "PARAM_OPEN"):
                opened.append((kind, at))
            elif kind in (")", "]") and opened:
                opened.pop()
        # (in a parenthesis of the parameter: no default argument — `int (*f)(__typeof__(y = 1) x)`; spec 12.22.25 M7)
        return [kind for kind, _ in opened if kind != "("] == ["PARAM_OPEN"] and opened[-1][0] == "PARAM_OPEN" \
            and opened[0][1] > kinds.index("specifiers")

    def act_on_open_parameter(self, token):
        """``token`` cannot follow the declarator of a parameter that is complete (`int f(int x(int, void) = 1);`): Clang
        acts on the parameter (ActOnParamDeclarator) before it wants the `,` or `)`; spec 12.22.23 K6."""
        parser = getattr(self, "_parser", None)
        if self.tolerant or parser is None or self.stack_prefix(parser, ")") is None:
            return
        kinds = [sym.type for sym in parser.symstack]
        if self.open_bracket(kinds) != "PARAM_OPEN":
            return
        if token is not None:
            self.lookahead_offset, self.lookahead_type = token.lexpos, token.type
        begin = self.parameter_read(parser)[1]
        entry, opened = self.implicit_parameter, token is not None and _OPENING.get(token.type)
        if entry is not None and entry[3] and token is not None \
                and [self.depths[i] - (opened == i and opened is not False) for i in (0, 1)] == list(entry[1:3]):
            self.implicit_parameter = None      # (its type specifier is missed first)
            self.implicit_parameter_error(entry[0], token.lexpos)
        if begin is not None:
            begin = max((sym.lexpos for sym, kind in zip(parser.symstack, kinds) if kind == "PARAM_OPEN"
                         and sym.lexpos < begin), default=begin)
            self.typos_corrected(begin)         # (those of its specifiers)
            self.pending_unacted |= {self.parameter_read(parser)[1]}
        # (as the parser would at the `)` or the `,`: its parameter list, storage class, `restrict` …)
        saved = parser.symstack[:], parser.statestack[:]
        try:
            self.reduce_for(")")
        finally:
            parser.symstack[:], parser.statestack[:] = saved

    def parameter_read(self, parser):
        """(the name, or None, of the parameter being read; its place for the graph builder: that name's, or where the
        parameter begins), or (None, None) outside a parameter list."""
        kinds = [sym.type for sym in parser.symstack]
        depth, opened = 0, None
        for i in range(len(kinds) - 1, 0, -1):
            if kinds[i] in (")", "]", "}"):
                depth += 1
            elif kinds[i] in ("(", "[", "{", "PARAM_OPEN", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
                if depth:
                    depth -= 1
                elif kinds[i] != "(":
                    opened = i if kinds[i] == "PARAM_OPEN" else None
                    break
        at = None if opened is None else max((i for i in range(opened + 1, len(kinds)) if kinds[i] in (
            "specifiers", "builtin_specs", "named_specs", "modifiers") and not _open_brackets(kinds[opened + 1:i])),
            default=None)
        if at is None:
            return None, None
        start = getattr(parser.symstack[at], "lexpos", None)
        for symbol in parser.symstack[at + 1:]:
            if symbol.type == "DECL_NAME":
                return symbol.value, symbol.lexpos
            node = symbol.value if symbol.type in ("direct", "declarator") else None
            while isinstance(node, dict) and node.get("type") != "Identifier":
                node = node.get("declarator")
            if isinstance(node, dict):
                return node.get("name"), self.name_offsets.get(id(node), start)
        return None, start

    def open_parameters(self):
        """The places for the graph builder (parameter_read) of the parameters with an open bracket (`void [y ?: 1]`)
        or in the body of a tag of theirs (`struct { u a; } *`)."""
        parser, found, opened = getattr(self, "_parser", None), set(), []
        stack = parser.symstack if parser is not None else []
        for at, symbol in enumerate(stack):
            if symbol.type in ("[", "PARAM_OPEN", "(", "{"):
                opened.append(at)
            elif symbol.type in ("]", ")", "}") and opened:
                opened.pop()
        for at in opened:
            found.add(self.parameter_begun(SimpleNamespace(symstack=stack[:at])))
        return frozenset(place for place in found if place is not None)

    def parameter_begun(self, parser, first=None):
        """The place for the graph builder of the parameter being read, its specifiers not reduced yet too, or None.
        ``first``: where the specifier that is reduced now begins (it is off the parser's stack)."""
        place, stack = self.parameter_read(parser)[1], parser.symstack
        if place is not None:
            return place
        depth = 0
        for at in range(len(stack) - 1, 0, -1):
            kind = stack[at].type
            if kind in (")", "]", "}"):
                depth += 1
            elif kind == "PARAM_OPEN" and not depth or kind == "," and not depth and stack[at - 1].type == "parameters":
                return getattr(stack[at + 1], "lexpos", None) if at + 1 < len(stack) else first
            elif kind in ("(", "[", "{", "PARAM_OPEN", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
                if not depth:
                    return None
                depth -= 1
        return None

    def reduce_for(self, kind):
        """Make the reductions the parser makes when a ``kind`` token comes next, their checks with them (an error is
        about to be raised at a token the grammar has no place for)."""
        parser = self._parser
        while True:
            action = parser.action[parser.statestack[-1]].get(kind)
            if action is None or action >= 0:
                return
            rule = parser.productions[-action]
            made = yacc.YaccSymbol()
            made.type, made.value = rule.name, None
            taken = parser.symstack[len(parser.symstack) - rule.len:]
            production = yacc.YaccProduction([made, *taken], parser.symstack)
            production.lexer, production.parser = getattr(self, "lexer", None), parser
            if rule.len:
                del parser.symstack[-rule.len:]
            rule.callable(production)
            if rule.len:
                del parser.statestack[-rule.len:]
            parser.symstack.append(made)
            parser.statestack.append(parser.goto[parser.statestack[-1]][rule.name])

    def member_width_read(self):
        """A bit-field's width is read, not reduced yet (`struct { float m : u __asm__; }`): its typos, as p_field."""
        stack = self._parser.symstack if getattr(self, "_parser", None) is not None else []
        if self.tolerant or len(stack) < 4 or stack[-2].type != ":" or stack[-3].type not in (
                "declarator", "direct", "DECL_NAME") or self.open_bracket([sym.type for sym in stack]) != "tag":
            return
        self.name_shifted()
        self.typos_corrected_in(stack[-2].lexpos, stack[-3].value, stack[-3])
        pending, node = getattr(self, "pending_undeclared", None), stack[-3].value
        while isinstance(node, dict) and node.get("type") != "Identifier":
            node = node.get("declarator")
        if pending is not None and pending[0] > stack[-2].lexpos:       # (the member is not acted on)
            self.pending_unacted |= {self.name_offsets.get(id(node)) if isinstance(node, dict) else stack[-3].lexpos}

    def member_in_width(self):
        """The place of the name of the bit-field whose width is being read (`struct { float m : 1 + ; }`), or None: it is
        not acted on before the width is read."""
        stack = self._parser.symstack if getattr(self, "_parser", None) is not None else []
        kinds, depth, opened = [symbol.type for symbol in stack], 0, None
        for at in range(len(kinds) - 1, 0, -1):
            if kinds[at] in (")", "]", "}"):
                depth += 1
            elif kinds[at] in ("(", "[", "{", "PARAM_OPEN", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
                if depth:
                    depth -= 1
                elif self.open_bracket(kinds[:at + 1]) == "tag":
                    opened = at
                    break
                elif kinds[at] not in ("(", "["):
                    return None
        colon = next((at for at in range(opened + 1, len(kinds)) if kinds[at] == ":"), None) if opened is not None else None
        if colon is None or kinds[colon - 1] not in ("declarator", "direct", "DECL_NAME", "specifiers", ","):
            return None
        if kinds[colon - 1] in ("specifiers", ","):
            return stack[colon].lexpos
        node = stack[colon - 1].value
        while isinstance(node, dict) and node.get("type") != "Identifier":
            node = node.get("declarator")
        return self.name_offsets.get(id(node)) if isinstance(node, dict) else stack[colon - 1].lexpos

    def parameter_place(self):
        """parameter_read(), or the place of the only specifier read so far (`int f(static while (void))`)."""
        named, place = self.parameter_read(self._parser)
        stack = self._parser.symstack
        if place is None and len(stack) > 2 and stack[-2].type in ("PARAM_OPEN", ",") \
                and self.open_bracket([symbol.type for symbol in stack]) == "PARAM_OPEN" \
                and stack[-1].type in ("STORAGE", "STATIC", "FUNCTION_SPEC", "QUALIFIER", "modifier"):
            place = getattr(stack[-1], "lexpos", None)
        return named, place

    def keyword_for_a_name(self, token):
        """``token`` is a keyword after the declarator of a parameter without a name (`int f(int (void) __attribute__((x))
        int)`): "invalid parameter name", before the parameter is acted on."""
        if self.tolerant or token is None or getattr(self, "_parser", None) is None or not (
                token.value in self.keywords or token.type == "GNU_ASM" and getattr(self, "gnu_extensions", False)):
            return False
        named, place = self.parameter_place()
        return named is None and place is not None

    def p_error(self, token):
        if not self.keyword_for_a_name(token):
            self.act_on_open_parameter(token)
        self.member_width_read()
        if getattr(self, "_parser", None) is not None and self._parser.symstack[-1].type in (")", "]"):
            self.act_on_type_name(self._parser)
        self.acts_first = False
        try:
            if not self.tolerant and self.knr_function is None \
                    and not (token is not None and token.value == "{"
                             and self.nested_function_definition(self._parser.symstack)) \
                    and self.expected_after_previous(token, after_declarator=True) == "expected ';'":
                self.acts_first = True      # (what is before the token is complete: Sema acts on it first)
            self._p_error(token)
        except CParseError as error:
            self.expression_goes_on = False
            error.acts_first = self.acts_first and not getattr(error, "implicit_int", False) \
                and not getattr(error, "pending_flush", False)
            if self.keyword_for_a_name(token) or not self.tolerant and self._parser.symstack[-1].type in (
                    "QUALIFIER", "modifier") and (token is None or token.type not in (")", ",")) and self.parameter_place()[1] is not None:
                error.unacted = getattr(error, "unacted", frozenset()) | {self.parameter_place()[1]}
            member = self.member_in_width() if not self.tolerant and (
                not self.acts_first or getattr(error, "pending_flush", False)) else None
            if member is not None:
                error.unacted = getattr(error, "unacted", frozenset()) | {member}
            if not self.tolerant and not self.acts_first:
                function, name = self.declarator_read(self._parser)
                function = function and self.knr_function is None
                if self.inside_declarator(self._parser):
                    error.unacted = getattr(error, "unacted", frozenset()) | self.open_declarators()
                if name is not None and (self.inside_declarator(self._parser) or token is not None and token.value == "{"
                                         and self.nested_function_definition(self._parser.symstack)):
                    error.unacted = getattr(error, "unacted", frozenset()) | {name}
                if function and self.stack_prefix(self._parser, "FUNCTION_OPEN") is not None:
                    # (a definition without its body: its declarator is not acted on)
                    error.unacted = getattr(error, "unacted", frozenset()) | {name}
            parser = getattr(self, "_parser", None)
            if parser is not None and not getattr(error, "completed", False):
                # (where the parse stopped and how it could have gone on: see completion())
                error.cut = token.lexpos if token is not None else len(self.source)
                error.completion = completion(parser, parser.statestack)
                if not self.tolerant and self.type_name_chunk_read(parser):
                    self.type_name_not_made(parser, error)
            raise

    def after_label_error(self, token, parser):
        """``token`` cannot follow a declarator with an asm label: Clang acts on the declarator (implicit int
        first), then wants the `;` (Parser::ParseDeclGroup; audit9 Zc)."""
        if self.tolerant:
            self.unexpected(token.lexpos)
        try:
            if self.implicit_parameter is not None:
                self.implicit_parameter_error(self.implicit_parameter[0], token.lexpos)
            if self.implicit_start is not None:
                self.implicit_int(self.implicit_start, token.lexpos)
            block = any(sym.type in ("FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN") for sym in parser.symstack)
            message = "expected ';' at end of declaration" if block else "expected ';' after top level declarator"
            kinds = [sym.type for sym in parser.symstack]
            last_for = max((i for i, k in enumerate(kinds) if k == "FOR"), default=len(kinds))
            in_for = self.for_header(kinds, last_for)
            if in_for:
                message = "expected ';' in 'for' statement specifier"
            if token.type == ":" or in_for:
                raise self.error(token.lexpos, message)
            raise self.after_previous_error(token.lexpos, message)
        except CParseError as error:
            # (not an undeclared identifier of before, `while (u) int x(a) __asm__("l") y;`: it was reported there)
            error.acts_first = not getattr(error, "implicit_int", False) and not getattr(error, "pending_flush", False)
            error.cut, error.completion = token.lexpos, completion(parser, parser.statestack)
            raise

    def implicit_parameter_error(self, offset, at):
        """implicit_int for a declaration that is not at file scope — in a block, a `for`, a parameter, a member, a type
        name, a K&R parameter's `f(a) const a; {` — at the declarator's name, or where it would stand (``offset``),
        as ``at``, the token after the declarator, is read.  (ActOnParamDeclarator checks the storage class and
        `inline` before it converts the specifiers.)"""
        if self.implicit_specifier_error is not None:
            error = self.error(*self.implicit_specifier_error)
            if not getattr(error, "pending_flush", False):
                error.pedantic, error.process_at = True, at
                error.cut, error.completion = at, self.completion_here()
                error.unacted = getattr(error, "unacted", frozenset()) | {offset, self.implicit_begin}
            raise error
        error = self.error(offset, "type specifier missing, defaults to 'int'; ISO C99 and later do not support "
                                   "implicit int")
        if not getattr(error, "pending_flush", False):
            error.pedantic = error.implicit_int = True
            error.process_at = at
            error.cut, error.completion = at, self.completion_here()
            # (the builder's name for the declarator: its name's offset, or where the declaration starts)
            error.unacted = getattr(error, "unacted", frozenset()) | {offset, self.implicit_begin}
        raise error

    @staticmethod
    def knr_between_declarations(parser):
        """A parameter declaration of the K&R definition being read is complete, the next one not begun."""
        kinds = [sym.type for sym in parser.symstack]
        at = max((i for i, k in enumerate(kinds) if k in ("old_head", "implicit_old_head")), default=None)
        if at is None:
            return False
        rest = kinds[at + 1:]
        if rest[:1] == ["old_declarations"]:
            rest = rest[1:]
            if not rest:
                return True
        return rest in (["declaration"], ["declared_list", ";"], ["specifiers", ";"], ["first_head", ";"],
                        ["next_head", ";"])

    def knr_token(self, token, parser):
        """``token`` comes while the parameter declarations of a K&R definition are read: what ParseKNRParamDeclarations
        reports as it meets it at the start of a declaration, or at the `;` that ends one (audit9 Z)."""
        kinds = [sym.type for sym in parser.symstack]
        at = max((i for i, k in enumerate(kinds) if k in ("old_head", "implicit_old_head")), default=None)
        if at is None:
            return
        if kinds[at + 1:at + 2] == ["old_declarations"]:
            at += 1
        if token.type == ";" and _symbols_before(parser, ";")[at + 1:] == ["specifiers"]:
            start = parser.symstack[at + 1].lexpos
            if kinds[at] == "old_declarations" or start != self.knr_first_declaration:
                start = self.attribute_starts.get(start, start)
            self.lookahead_offset = token.lexpos
            self.knr_error(start, "declaration does not declare a parameter")
            return
        if not self.knr_between_declarations(parser):
            return                      # (inside a declaration)
        # a declaration starts here, or the body
        if token.type == "_STATIC_ASSERT":
            # (a declaration specifier for ParseKNRParamDeclarations, which then wants a declarator)
            raise self.attribute_error(parser, token, token.lexpos, "expected identifier or '('")
        start = self.attribute_starts.get(token.lexpos)
        if start is None or token.type in _DECLARATION_SPECIFIER_TOKENS or start < self.knr_first_declaration \
                or getattr(self, "collect_pedantic", None) is not None:
            return
        # (attributes are declaration specifiers there: `int a; __attribute__((unused)) {`)
        if token.type == ";":
            raise self.attribute_error(parser, token, start, "declaration does not declare a parameter")
        name = re.compile(r"[\s*(]*([A-Za-z_$][\w$]*)").match(self.source, token.lexpos)
        if token.type in ("NAME", "*", "(", "DECL_NAME") and name is not None:
            raise self.attribute_error(parser, token, name.start(1), "type specifier missing, defaults to 'int'; "
                                                                     "ISO C99 and later do not support implicit int")
        raise self.attribute_error(parser, token, token.lexpos, "expected identifier or '('")

    def knr_undeclared(self, parser, at):
        """The parameter declarations of the K&R definition being read are finished (``at``: the token after them):
        a parameter not declared is reported (ActOnFinishKNRParamDeclarations)."""
        head = next(sym for sym in reversed(parser.symstack) if sym.type in ("old_head", "implicit_old_head"))
        declarations = next((sym.value for sym in reversed(parser.symstack) if sym.type == "old_declarations"), ())
        self.check_identifier_declarations(self.definition_declarator(head.value, at)["parameters"], declarations, at)

    def knr_missing_semicolon(self, at, parser):
        """The error at ``at``, the token after a complete declarator of a K&R parameter declaration that is no
        `,` or `;` (the declarator is acted on first)."""
        value = parser.symstack[-1].value
        if parser.symstack[-1].type not in ("declared_list", "first_head", "next_head"):
            name, offset = None, None
            if parser.symstack[-1].type == "DECL_NAME":
                name, offset = value, parser.symstack[-1].lexpos
            elif isinstance(value, dict):
                node = value
                self.allow_parameter_array(node)
                while node is not None and node.get("type") != "Identifier":
                    node = node.get("declarator")
                if node is not None:
                    name, offset = node["name"], self.name_offsets.get(id(node))
            if offset is None and parser.symstack[-1].type in (")", "]"):
                # (`f(a) long x(int a) {`: a declarator read, not reduced yet)
                offset = self.declarator_read(parser)[1]
                found = re.compile(r"[A-Za-z_$][\w$]*").match(self.source, offset) if offset is not None else None
                name = found.group() if found is not None else None
            if offset is not None:
                if self.implicit_parameter is not None:
                    self.implicit_parameter_error(self.implicit_parameter[0], at)
                self.lookahead_offset = at
                self.knr_declarator(name, offset)
        if self.source.startswith(":", at):         # (a common typo for `;`: at the token)
            return self.error(at, "expected ';' at end of declaration")
        return self.after_previous_error(at, "expected ';' at end of declaration")

    def knr_syntax_error(self, token):
        """A syntax error between the parameter declarations of a K&R definition, as ParseKNRParamDeclarations and
        ParseFunctionDefinition report it; returns when it is inside a declaration's parts (audit9 Z)."""
        parser = self._parser
        kinds = [sym.type for sym in parser.symstack]
        at = max(i for i, k in enumerate(kinds) if k in ("old_head", "implicit_old_head"))
        rest = kinds[at + 1:]
        if rest[:1] == ["old_declarations"]:
            rest = rest[1:]
        if rest[-1:] == [";"] or rest == ["declaration"]:
            rest = []                   # (a complete declaration, not reduced: the token cannot follow it)
        if rest[-1:] == ["TAG_NAME"] and rest[-2:-1] in (["aggregate_keyword"], ["STRUCT"], ["UNION"], ["ENUM"]):
            rest[-2:] = ["aggregate"]   # (`struct q -> z;`: a type specifier, not reduced; audit9 Zg)
        elif self.closes_tag_body(rest):
            opening = len(rest) - 1 - rest[::-1].index("{")
            opening -= 1 if rest[opening - 1] == "TAG_NAME" else 0
            rest[opening - 1:] = ["aggregate"]
        place = token.lexpos if token is not None else len(self.source)
        if not rest:
            self.knr_undeclared(parser, place)
            raise self.error(place, "expected function body after function declarator")
        if all(k in ("specifiers", "builtin_specs", "named_specs", "modifiers", "modifier", "type_specifier", "TYPE",
                     "TYPEDEF_NAME", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC", "aggregate",
                     "enumeration", "atomic_type") for k in rest):
            self.lookahead_offset = place
            mods = []
            for symbol in parser.symstack[-len(rest):]:
                mods += (getattr(symbol, "spec_state", None) or {}).get("mods", ())
                if symbol.type in ("modifier", "STORAGE", "STATIC") and isinstance(symbol.value, str):
                    mods.append((symbol.value, symbol.lexpos))
            self.knr_storage({"mods": mods})
            raise self.error(place, "expected identifier or '('")
        if "(" in rest or "PARAM_OPEN" in rest and ")" not in rest or "[" in rest and "]" not in rest \
                or rest.count("{") > rest.count("}"):
            return
        if self.stack_prefix(parser, ";") is not None:
            raise self.knr_missing_semicolon(place, parser)

    def _p_error(self, token):
        if self.knr_function is not None and not self.tolerant and any(
                sym.type in ("old_head", "implicit_old_head") for sym in self._parser.symstack):
            top = self._parser.symstack[-1]
            if not self.tolerant or not (top.type in ("DECL_NAME",) and token is not None
                    and token.type in ("NAME", "DECL_NAME", "TYPEDEF_NAME")
                    and self._parser.symstack[-2].type in ("modifiers", "specifiers")):
                self.knr_syntax_error(token)
        if not self.tolerant and (self.identifier_lists or self.parameter_arrays):
            # (an identifier list or an inner array's `static` / qualifiers in a declaration that ended before the
            # syntax error: Clang acted on that declaration first — audit8 R20)
            done = self.declarations_end(token.lexpos if token is not None else len(self.source))
            # (not the list of the K&R definition whose parameter declarations are being read: audit9 Z)
            own = range(self.knr_function, self.knr_first_declaration) if self.knr_function is not None else ()
            pending = [(offset, IDENTIFIER_LIST_ERROR) for offset in self.identifier_lists.values()
                       if offset < done and offset not in own] + \
                [(offset, "array qualifiers and static require an outermost parameter array")
                 for offset in self.parameter_arrays.values() if offset < done]
            if pending:
                offset, message = min(pending)
                raise self.error(offset, message)
        self.name_shifted()
        if token is not None and token.type == "[" and not self.tolerant and getattr(self, "_parser", None) is not None \
                and self._parser.symstack[-1].type == ";":
            self.reduce_for("TYPE")     # (what the `;` ends is acted on: `[[deprecated]] int; [[deprecated int y;`)
        top = self._parser.symstack[-1] if getattr(self, "_parser", None) is not None else None
        if token is not None and token.type == "[" and not self.tolerant and top is not None and top.type == "[" \
                and self._parser.symstack[-2].type == "postfix":
            raise self.error(top.lexpos, "C++11 only allows consecutive left square brackets when introducing an "
                                         "attribute")        # (`a[[0];`: K8)
        if token is not None and token.type == "[" and not self.tolerant:
            # (an attribute list that is not closed: the extension is reported as the `[[` is read)
            first = top.lexpos if top is not None and top.type == "[" and self._parser.symstack[-2].type not in (
                "postfix", "{", ",", "designator", "designators") \
                else token.lexpos if self.source.startswith("[", _skip_layout(self.source, token.lexpos + 1)) \
                and self.stack_prefix(self._parser, "INC") is None else None
            if first is not None and not self.pedantic_silenced(first) and not getattr(self, "gnu_extensions", False):
                raise self.error(first, "[[]] attributes are a C23 extension")
            if first is not None:
                at = -2 if top is not None and top.type == "[" else -1
                before = self._parser.symstack[at]
                if before.type == "," and self._parser.symstack[at - 1].type in (
                        "declared_list", "implicit_declared") or before.type == "(":
                    # (Parser::CheckProhibitedCXX11Attribute: no list may stand there, and it is none; spec 12.22.23 K8)
                    raise self.error(first, "C++11 only allows consecutive left square brackets when introducing an "
                                            "attribute")
                raise self.error(*self.unclosed_attributes(first))
        if top is not None and top.type in ("aggregate_keyword", "STRUCT", "UNION") and not self.tolerant:
            # (Parser::ParseClassSpecifier: no name and no body; audit9 Zg)
            raise self.error(top.lexpos, f"declaration of anonymous {top.value} must be a definition")
        if top is not None and top.type in ("named_specs", "TYPEDEF_NAME") and token is not None \
                and token.type == "TYPE" and token.value not in _WIDTH_SIGN and not self.tolerant:
            # (each specifier is taken as it is read: `(T typedef int)`, before the storage class; audit9 Zg)
            from .declarations import _spec_state
            raise self.specifier_error(token.lexpos, "cannot combine with previous 'type-name' declaration specifier",
                                       {**_spec_state(getattr(top, "spec_state", None)), "type": ("type-name", top.lexpos)})
        named = re.compile(r"[A-Za-z_$][\w$]*").match(self.source, self.implicit_parameter[0]) \
            if self.implicit_parameter is not None and self.implicit_parameter[3] else None
        if named is not None and named.group() not in self.keywords \
                and self.implicit_place == "parameter" and not self.tolerant \
                and self.knr_function is None and tuple(self.depths[:2]) == tuple(self.implicit_parameter[1:3]) \
                and self.stack_prefix(self._parser, ")") is not None \
                and _symbols_before(self._parser, ")")[-1:] == ["parameters_opt"]:
            # (`f(*a *b)`: the parameter is read, and acted on before the `)` is wanted; audit9 Zg)
            self.implicit_parameter_error(self.implicit_parameter[0], token.lexpos if token is not None else
                                          len(self.source))
        if top is not None and top.type in ("specifiers", "builtin_specs", "named_specs"):
            self.check_member_specifiers(top, self.specifiers_place(self._parser.symstack[:-1]))
        if not self.tolerant and getattr(self, "_parser", None) is not None and self.typos_at_error(token):
            self.expression_goes_on = True
        stack = self._parser.symstack if getattr(self, "_parser", None) is not None else []
        top = stack[-1] if stack else None
        name = top.value if top is not None and top.type == "DECL_NAME" else (
            top.value.get("name") if top is not None and top.type in ("direct", "declarator")
            and isinstance(top.value, dict) and top.value.get("type") == "Identifier" else None)
        if self.tolerant and token is not None and (token.type in ("NAME", "DECL_NAME", "TYPEDEF_NAME", "*")
                                  or token.type in _DECLARATION_SPECIFIER_TOKENS) and name is not None \
                and not self.is_typedef(name, stack) \
                and (len(stack) < 2 or stack[-2].type in _BEFORE_UNKNOWN_TYPE or (
                    stack[-2].type == "specifiers" and all(
                        isinstance(spec, str) and self.keywords.get(spec) in ("STORAGE", "STATIC", "QUALIFIER",
                                                                              "FUNCTION_SPEC")
                        for spec in getattr(stack[-2], "value", None) or ["int"]))):
            # `typedef Byte Bytef;` / `_Float32 x;` with no type specifier before `Byte`: Clang takes the first
            # identifier for a type name it does not know ("unknown type name", there)
            at = top.lexpos if top.type == "DECL_NAME" else self.name_offsets.get(id(top.value), top.lexpos)
            raise self.error(at, f"unknown type name '{name}'")
        if not self.tolerant and self.knr_function is None and (
                self.implicit_start is not None or self.implicit_parameter is not None or self.identifier_lists) \
                and not (token is not None and token.value == "{" and self.nested_function_definition(stack)) \
                and self.expected_after_previous(token, after_declarator=True) == "expected ';'":
            # (`static *x 5;`, `static x : 3;`: the declarator is acted on before the `;` is wanted; audit9 Z, Zc)
            at = token.lexpos if token is not None else len(self.source)
            if self.implicit_parameter is not None:
                self.implicit_parameter_error(self.implicit_parameter[0], at)
            if self.implicit_start is not None:
                self.implicit_int(self.implicit_start, at)
            self.identifier_list_error()
        if token is None:
            if self.expected_after_previous(None, after_declarator=True) == "expected ';'" and not self.tolerant:
                raise self.after_previous_error(len(self.source), "expected ';'")
            raise self.error(len(self.source), "unexpected end of file")
        # (a type name in parentheses, `sizeof(int();`, wants its `)` first: Parser::ParseParenExpression)
        type_name = _symbols_before(self._parser, ")")[-3:]
        parenthesized = type_name[1:] == ["(", "type_name"] and type_name[0] not in self._TYPE_NAME_KEYWORDS
        if top is not None and top.type == ")" and not self.tolerant and not parenthesized:
            opening = stack[-2] if stack[-2].type == "PARAM_OPEN" else stack[-3] if len(stack) > 2 and \
                stack[-3].type == "PARAM_OPEN" and stack[-2].type == "parameters_opt" and not stack[-2].value else None
            if opening is not None:
                self.require_prototype(opening.lexpos)      # (its declarator is not reduced yet)
        if self.pending_prototypes and not parenthesized and _symbols_before(self._parser, ")")[-1:] in (
                ["parameters_opt"], ["type_name"], ["abstract_declarator"]):
            self.report_prototypes(None)        # (`h(int();`: the parameter is acted on before the `)` is wanted)
        kinds = [getattr(sym, "type", None) for sym in stack]
        if "FUNCTION_OPEN" in kinds and not (token.value == "{" and self.nested_function_definition(stack)):
            # a block-scope declarator with an identifier list, before the token: Clang acted on it (Sema's
            # err_ident_list_in_fn_declaration) before it met the token (audit7 R9)
            pending = [offset for offset in self.identifier_lists.values() if offset < token.lexpos]
            if pending:
                raise self.error(min(pending), IDENTIFIER_LIST_ERROR)
        if top is not None and top.type in ("BREAK", "CONTINUE"):
            # (Clang acts on `break` / `continue` before it looks for the `;`)
            enclosing = {"WHILE", "FOR", "DO"} if top.type == "CONTINUE" else {"WHILE", "FOR", "DO", "SWITCH"}
            if self.enclosing_control(stack, enclosing) is None:
                raise self.error(top.lexpos, _OUTSIDE[top.value])
        if token.value == "{" and self.nested_function_definition(stack):
            # (Clang's ParseDeclGroup: the first declarator of a declaration in a function declares a function and
            # a `{` follows: err_function_definition_not_allowed, at the `{`; audit7 R9)
            raise self.error(token.lexpos, "function definition is not allowed here")
        expected = self.expected_after_previous(token)
        if expected is not None:
            raise self.after_previous_error(token.lexpos, expected)
        raise self.error(token.lexpos, f"unexpected {token.value!r}")

    def declarator_without_type(self, at):
        """The declarator just read has no type specifier (implicit int, pending): Clang reports it as it acts on the
        declarator, before what follows it that Sema checks — an asm label's register."""
        if self.tolerant or self.knr_function is not None:
            return
        if self.implicit_parameter is not None:
            self.implicit_parameter_error(self.implicit_parameter[0], at)
        if self.implicit_start is not None:
            self.implicit_int(self.implicit_start, at)

    def parameter_without_specifiers(self, token, following, parser):
        """``token`` begins a parameter declaration with its declarator: `f(*p)`, `f((x))`, `f([3])`, `f(x[3])`,
        `f(int a, x)`, `f(__attribute__((unused)) x)`; not the identifiers of a K&R list, `f(x, y)` (Clang's
        isFunctionDeclaratorIdentifierList: an identifier before a `,` or `)` right after the `(`).  Clang's
        ParseDeclarationSpecifiers finds nothing there: the type is int (audit9 T, Zc)."""
        if self.tolerant:
            return False
        kinds = [getattr(sym, "type", None) for sym in parser.symstack[-3:]]
        if kinds[-1] == "PARAM_OPEN":
            if token.type not in ("NAME", "DECL_NAME") or token.lexpos in self.attribute_starts \
                    or following is None or following.type not in (",", ")"):
                return True
            if token.type == "NAME":            # (`int (*)(x)`: the list of an abstract declarator)
                raise self.error(token.lexpos, IDENTIFIER_LIST_ERROR if getattr(self, "gnu_extensions", False) else
                                 "type-less parameter names in function declaration")
            return False
        return kinds[-1] == "," and kinds[-2:-1] == ["parameters"]

    def attributes_begin_declaration(self, token, parser, previous, previous_token):
        """GNU attributes right before ``token`` where a block item, the body of `if` …, the first clause of `for`, a
        member or a type name may start are declaration specifiers: a declaration follows, without a type specifier (Clang's
        ParseStatementOrDeclarationAfterAttributes, isDeclarationSpecifier; audit9 Zc).  Not after a label: its own."""
        if self.tolerant or token.lexpos not in self.attribute_starts \
                or self.stack_prefix(parser, "TYPEDEF_NAME") is None:
            return False
        symbols = _symbols_before(parser, "TYPEDEF_NAME")
        if symbols[-1:] == ["modifiers"] or symbols[-2:] == ["LABEL_NAME", ":"]:
            return False
        if self.stack_prefix(parser, "RETURN") is not None:
            return True                         # (a block item, a body: spec 12.22.17 D2)
        place = self.specifiers_place([_Kind(kind) for kind in symbols])
        return place == "member" or (place in ("block", "type") and symbols[-1:] == ["("])

    _EXPRESSION_STARTS = frozenset({"NUMBER", "CHARACTER", "STRING", "&", "!", "~", "+", "-", "INC", "DEC", "SIZEOF",
                                    "_ALIGNOF", "_GENERIC", "GNU_EXTENSION", "AND", "GNU_REAL"})
    _STATEMENT_STARTS = frozenset({"{", ";", "IF", "WHILE", "DO", "FOR", "SWITCH", "RETURN", "BREAK", "CONTINUE",
                                   "GOTO", "CASE", "DEFAULT"})

    def type_name_unclosed(self, parser, at):
        """`expected ')'` at ``at``, where a type name ends: Sema has not made its type (source_map)."""
        self.typos_at_error(None)
        self.lookahead_offset = at
        self.act_on_type_name(parser)
        closing = next((kind for kind in (")", ",", ":") if _symbols_before(parser, kind)[-1:] == ["type_name"]), ")")
        if closing == "," and "BUILTIN_TYPES_COMPATIBLE" in [sym.type for sym in parser.symstack[-8:]]:
            closing = ")"                   # (ParseTypeTrait)
        end = at
        while closing != ")" and self.source[end - 1].isspace():
            end -= 1                        # (ExpectAndConsume: at the end of the token before)
        error = self.error(end, f"expected '{closing}'")
        if end != at and not getattr(error, "pending_flush", False):
            error.after_previous = at
        error.cut, error.completion = at, completion(parser, parser.statestack)
        self.type_name_not_made(parser, error)
        error.unacted = getattr(error, "unacted", frozenset()) | self.open_declarators()    # (`int k[_Alignof(int[] …`)
        return error

    def type_name_not_made(self, parser, error, at_once=None):
        """Note in ``error`` the type name that ends without its `)` whose type waits for it (source_map)."""
        found = next((i for i in range(len(parser.symstack) - 1, 1, -1) if parser.symstack[i].type in (
            "specifiers", "builtin_specs", "named_specs", "TYPE", "TYPEDEF_NAME")), None)
        first = parser.symstack[found] if found is not None else None
        if at_once is None:
            at_once = found is not None and self.type_name_made_at_once(parser, found)
        elif found is None or parser.symstack[found - 1].type != "(":
            return
        if first is not None and not at_once and isinstance(getattr(first, "lexpos", None), int):
            error.type_name = self.attribute_starts.get(first.lexpos, first.lexpos), first.lexpos

    @staticmethod
    def type_name_made_at_once(parser, found):
        """Parser::ParseTypeName makes the type of the type name whose specifiers are at ``found`` on the stack at once:
        `_Atomic( )`, `_Alignas( )`, an association, the builtins; the operand of `sizeof`, `_Alignof`, `__typeof__` and a
        cast wait for the `)`."""
        return parser.symstack[found - 1].type != "(" \
            or parser.symstack[found - 2].type in CGrammar._TYPE_NAME_KEYWORDS

    def act_on_type_name(self, parser):
        """The errors of the parameter lists of a type name that ends here without its `)`, where its type is made at once
        (`_Alignas(int (int, void) __attribute__((x))) int k;`)."""
        if self.tolerant or not self.type_name_chunk_read(parser):
            return
        kinds = [sym.type for sym in parser.symstack]
        opened = max((i for i, kind in enumerate(kinds) if kind == "["), default=0) if kinds[-1] == "]" else 0
        if opened and any(sym.type == "STATIC" or sym.type in ("qualifiers", "qualifier_list") and sym.value
                          for sym in parser.symstack[opened:]):             # (an array that is not reduced yet)
            self.parameter_arrays[("unreduced", opened)] = parser.symstack[opened].lexpos
        if opened and kinds[opened + 1:] == ["qualifiers", "*", "]"]:        # (`[*]`: as p_array_suffix has it)
            begin = parser.symstack[opened].lexpos
            self.chunk_error(begin, "star modifier used outside of function prototype", begin + 1)
        if kinds[-3:] != ["PARAM_OPEN", "parameters_opt", ")"] and not self.pending_chunks and not self.parameter_arrays:
            return
        found = next((i for i in range(len(kinds) - 1, 1, -1) if kinds[i] in (
            "specifiers", "builtin_specs", "named_specs", "TYPE", "TYPEDEF_NAME")
            and "PARAM_OPEN" not in _open_brackets(kinds[i:])), None)
        if found is None or not self.type_name_made_at_once(parser, found):
            return
        if kinds[found] == "specifiers":        # (p_type_name: before the chunks)
            self.check_restrict(parser.symstack[found], parser.symstack[found].value, parser.symstack[:found])
        if kinds[-3:] == ["PARAM_OPEN", "parameters_opt", ")"]:
            self.check_function_parameters(parser.symstack[-2].value, parser.symstack[-3].lexpos, parser.symstack)
        start = parser.symstack[found].lexpos
        if (self.pending_chunks or self.parameter_arrays) and isinstance(start, int):
            self.act_on_declarator(lambda: self.report_prototypes(start), None)

    @staticmethod
    def type_name_chunk_read(parser):
        """The parser has read a type name that ends with an array or a parameter list: no attributes go after it (they
        go after a specifier that ends with a `)`: `sizeof(__typeof__(int) __attribute__((unused)))`)."""
        return parser.symstack[-1].type in ("]", ")") and not specifier_closed(parser) \
            and any(_symbols_before(parser, kind)[-1:] == ["type_name"] for kind in (")", ",", ":"))

    def initializer_list_read(self, parser):
        """The `}` of an initializer list was read (`int a = { 1 } __attribute__((x));`: nothing of the kind may follow)."""
        kinds = [getattr(sym, "type", None) for sym in parser.symstack[-4:]]
        return not self.tolerant and kinds[-1:] == ["}"] and ("initializers" in kinds[-3:-1] or kinds[-3:] == ["=", "{", "}"])

    def after_attributes(self, token, parser, previous, previous_token):
        """``token`` stands right after GNU attributes: an expression cannot follow those that begin a declaration, a
        parameter needs more than attributes, and an attribute of declarations does not appertain to a statement
        (reported once the statement is read: statement_attributes); audit9 Zc."""
        start = self.attribute_starts[token.lexpos]
        if self.type_name_chunk_read(parser):
            # (`sizeof(int(void)(void) __attribute__((unused)))`: no attributes after an array or a parameter list)
            raise self.type_name_unclosed(parser, start)
        if self.initializer_list_read(parser) or self.stack_prefix(parser, "INC") is not None and self.stack_prefix(parser, "NUMBER") is None \
                and self.open_bracket([getattr(sym, "type", None) for sym in parser.symstack]) != "tag":
            # (attributes after an expression, which the lexer dropped: a syntax error at the first — only a bit-field's
            # width may have them)
            attribute = LexToken()
            attribute.type = attribute.value = "__attribute__"
            attribute.lineno, attribute.lexpos = token.lineno, start
            if parser.symstack[-1].type == "}" and parser.symstack[-2].type == "{":
                self.reduce_for(";")            # (`= { }`: an extension)
            self.p_error(attribute)
        if not self.tolerant and [sym.type for sym in parser.symstack[-2:]] == ["_ALIGNAS", "("] and (
                token.type in ("NUMBER", "(", "CHARACTER", "STRING", "SIZEOF", "+", "-", "~", "!", "*", "&", ")")
                or token.type == "NAME" and not self.is_typedef(token.value, parser.symstack)
                and token.value not in _FLOAT_KEYWORDS):
            # (`_Alignas(__attribute__((aligned(v))) 8) int k;`: attributes begin a type name)
            error = self.error(token.lexpos, "expected a type")
            error.cut, error.completion = token.lexpos, completion(parser, parser.statestack)
            raise error
        if token.type in (")", ",") and parser.symstack[-1].type in ("PARAM_OPEN", ",") \
                and _symbols_before(parser, "TYPE")[-1:] in (["PARAM_OPEN"], [","]):
            raise self.error(start, "expected parameter declarator")
        if token.type == ";" and _member_list_open(_symbols_before(parser, "TYPE")):
            self.require_gnu(start, "declaration does not declare anything")
        if not self.attributes_begin_declaration(token, parser, previous, previous_token):
            return
        block = self.stack_prefix(parser, "RETURN") is not None
        if token.type in self._EXPRESSION_STARTS or (
                block and token.type == "NAME" and self.source.startswith("(", _skip_layout(
                    self.source, token.lexpos + len(token.value)))
                and (self.is_declared(token.value, parser.symstack) or _implicitly_declared(token.value))):
            error = self.error(token.lexpos, "expected identifier or '('" if block else "expected ')'")
            if not getattr(error, "pending_flush", False):
                error.cut, error.completion = token.lexpos, completion(parser, parser.statestack)
            raise error
        if block and token.type == "_STATIC_ASSERT":
            raise self.error(start, "an attribute list cannot appear here")
        if block and token.type in self._STATEMENT_STARTS:
            from .cpp.clang_predefined import TABLES
            known = TABLES["x86_64-linux-gnu"]["has"]["attribute"]
            depth = 0
            for word in re.finditer(r'"(?:\\.|[^"\\])*"|[()]|[A-Za-z_]\w*', self.source[start:token.lexpos]):
                text = word.group()
                depth += {"(": 1, ")": -1}.get(text, 0)
                if depth == 2 and (text[0].isalpha() or text[0] == "_") and known.get(text) \
                        and text.strip("_") not in self._STATEMENT_ATTRIBUTES:
                    self.statement_attributes[token.lexpos] = (
                        start + word.start(), f"'{text}' attribute cannot be applied to a statement")
                    break

    def statement_read(self, start):
        """The statement that starts at ``start`` is read: its attributes' error (after_attributes)."""
        found = self.statement_attributes.pop(start, None)
        if found is not None:
            error = self.error(*found)
            if not getattr(error, "pending_flush", False):
                error.pedantic, error.process_at = True, self.lookahead_offset
            if getattr(self, "collect_pedantic", None) is None:
                raise error

    @staticmethod
    def implicit_specifiers(token):
        """The declaration specifiers missing before ``token`` (parameter_without_specifiers), as a token of the
        grammar's ``modifiers`` that stands for nothing (dropped in p_gnu_implicit_specifiers)."""
        made = LexToken()
        made.type, made.value, made.spelling = "QUALIFIER", NO_SPECIFIERS, ""
        made.lineno, made.lexpos = token.lineno, token.lexpos
        made.synthetic = True
        return made

    def act_on_deferred_head(self, token, parser):
        """Sema::ActOnStartOfFunctionDef of a K&R definition, at its `{` (``token``): the errors of its declarator
        that the parser finds (declarations.p_declaration_head), after the parameter declarations'; audit9 Zc."""
        checks, self.deferred_head = self.deferred_head, []
        for check in checks:
            try:
                check()
            except CParseError as error:
                if not getattr(error, "pending_flush", False):
                    error.pedantic, error.process_at = True, token.lexpos
                raise

    @staticmethod
    def nested_function_definition(stack):
        """The parser stopped right after the first declarator of a block-scope declaration (or of the
        declaration of a `for`), and the derivation nearest its name is a parameter list (`g(void)`, `(g)(void)`,
        `*g(void)`, `(*g(void))`; not `(*g)(void)`)."""
        kinds = [getattr(sym, "type", None) for sym in stack]

        def nearest(node):
            kind = None
            while isinstance(node, dict) and node.get("type") != "Identifier":
                kind, node = node.get("type"), node.get("declarator")
            return kind
        if len(kinds) >= 4 and kinds[-4:-2] == ["direct", "PARAM_OPEN"] and kinds[-1] == ")" and \
                kinds[-2] in ("parameters_opt", "identifiers"):
            inner = getattr(stack[-4], "value", None)
            if not isinstance(inner, dict):
                return False
            if inner.get("type") != "Identifier" and nearest(inner) != "FunctionDeclarator":
                return False
            start = len(kinds) - 4
        elif len(kinds) >= 3 and kinds[-3:] == ["(", "declarator", ")"]:
            if nearest(getattr(stack[-2], "value", None)) != "FunctionDeclarator":
                return False
            start = len(kinds) - 3
        else:
            return False
        while start > 0 and kinds[start - 1] in ("*", "qualifiers", "("):
            start -= 1
        if start < 2 or kinds[start - 1] != "specifiers" or "FUNCTION_OPEN" not in kinds[:start - 1]:
            return False
        before = kinds[start - 2]
        return before in ("items", "FUNCTION_OPEN", "BLOCK_OPEN", ":", "control_scope") or (
            before == "(" and start >= 3 and kinds[start - 3] == "FOR")


_WIDTH_SIGN = frozenset({"long", "short", "signed", "unsigned", "_Complex", "_Imaginary"})
IDENTIFIER_LIST_ERROR = "a parameter list without types is only allowed in a function definition"
_COMPLETING = (("$end", None), (")", ")"), ("]", "]"), ("}", "}"), ("NUMBER", "0"), (";", ";"), (":", ":"),
               ("NAME", "__orion_completion"), ("DECL_NAME", "__orion_completion"), ("FUNCTION_OPEN", "{"),
               ("TYPE", "int"), ("WHILE", "while"), (",", ","), ("(", "("),       # (the rest of a `do`)
               ("MEMBER_NAME", "__orion_completion"))       # (the type name of `__builtin_offsetof`)


_DECLARATION_SPECIFIER_TOKENS = frozenset({"TYPE", "TYPEDEF_NAME", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC",
                                           "STRUCT", "UNION", "ENUM", "_ALIGNAS", "_ATOMIC", "GNU_TYPEOF"})
_SPECIFIERS_ONLY = frozenset({"specifiers", "named_specs", "TYPEDEF_NAME", "TYPE", "TAG_NAME", "STORAGE", "QUALIFIER", "STATIC",
                              "FUNCTION_SPEC", "specifier", "modifiers", "modifier", "ENUM", "STRUCT", "UNION",
                              "aggregate_keyword", "_ATOMIC", "_ALIGNAS"})
_PUNCTUATORS = ("...", "<<=", ">>=", "->", "++", "--", "<<", ">>", "<=", ">=", "==", "!=", "&&", "||", "*=", "/=",
                "%=", "+=", "-=", "&=", "^=", "|=", "##", "<:", ":>", "<%", "%>")


_OUTSIDE = {"break": "'break' statement not in loop or switch statement",
            "continue": "'continue' statement not in loop statement"}


def _token_end(source, at):
    """The end of the token that starts at ``at`` in preprocessed text."""
    m = re.compile(r"(?:u8|[uUL])?(['\"])").match(source, at)
    if m:
        quote, i = m[1], m.end()
        while i < len(source) and source[i] != quote and source[i] != "\n":
            i += 2 if source[i] == "\\" else 1
        return min(i + 1, len(source))
    m = re.compile(r"\.?[0-9](?:[eEpP][+-]|[A-Za-z0-9_.$])*|[A-Za-z_$\\][A-Za-z0-9_$\\]*").match(source, at)
    if m:
        return m.end()
    for p in _PUNCTUATORS:
        if source.startswith(p, at):
            return at + len(p)
    return at + 1


def completion(parser, states, limit=400):
    """A text that ends the translation unit from the parser state ``states`` (a syntax error's): the first
    of `)`, `]`, `}`, `0`, `;`, `:`, a name the LR tables take, again and again, until the end is accepted; None if it
    does not end.  The part of the file before the syntax error, completed so, is built to find the constraint
    errors Clang reports before that syntax error (source_map._semantic_error_before)."""
    states = list(states)
    out = []

    def takes(kind):
        stack = states.copy()
        while True:
            action = parser.action[stack[-1]].get(kind)
            if action is None:
                return None
            if action > 0:
                return stack + [action]
            if action == 0:
                return stack
            rule = parser.productions[-action]
            if rule.len:
                del stack[-rule.len:]
            stack.append(parser.goto[stack[-1]][rule.name])

    for _ in range(limit):
        for kind, text in _COMPLETING:
            stack = takes(kind)
            if stack is not None:
                break
        else:
            return None
        if text is None:
            return " ".join(out)
        out.append(text)
        states = stack
    return None


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b",
            "\\": "\\", "'": "'", '"': '"', "?": "?"}


# Names Clang knows without a declaration (C17, x86_64): the predefined identifiers, and the builtins it declares
# implicitly when they are called (Builtins.def families; library builtins such as `printf` or `abs` need their
# declaration: "call to undeclared library function").  Since 2026-12-11 the names are Clang 18's own list
# (clang_builtins.py, spec §12.17.1): a call of an unknown `__builtin_x` is Clang's "use of unknown builtin"
# (DefaultError: the lenient tier accepts it), another unknown `__sync_x` … an implicit function declaration.
_IMPLICIT_NAMES = frozenset({"__func__", "__FUNCTION__", "__PRETTY_FUNCTION__"})
_IMPLICIT_PREFIXES = ("__builtin_", "__sync_", "__atomic_", "__c11_atomic_", "__scoped_atomic_", "__hip_atomic_",
                      "__opencl_atomic_")


# what may stand right before a declaration's first identifier when no type specifier precedes it
_BEFORE_UNKNOWN_TYPE = frozenset({"$end", "STORAGE", "QUALIFIER", "STATIC", "FUNCTION_SPEC", "modifier", "modifiers",
                                  ";", "{", "}", "BLOCK_OPEN", "FUNCTION_OPEN", "external", "translation_unit",
                                  "items", "PARAM_OPEN", ","})
_LAYOUT = re.compile(r"(?:[ \t\r\n\v\f]|^#[^\n]*(?:\n|$))*", re.M)


def _skip_layout(source, at):
    """The offset of the next token at or after ``at`` in preprocessed text (white space and line markers skipped)."""
    return _LAYOUT.match(source, at).end()


# keywords of Clang's parser (not in Builtins.def) and builtin types — of C: `__builtin_astype` (OpenCL),
# `__builtin_FUNCSIG` (MS) and `__builtin_source_location` (C++) are unknown builtins there (audit9 U)
_BUILTIN_KEYWORDS = frozenset({"__builtin_va_list", "__builtin_ms_va_list", "__builtin_va_arg", "__builtin_offsetof",
                               "__builtin_types_compatible_p", "__builtin_choose_expr", "__builtin_convertvector",
                               "__builtin_bit_cast", "__builtin_LINE", "__builtin_FILE",
                               "__builtin_FUNCTION", "__builtin_COLUMN", "__builtin_FILE_NAME"})


# the builtins that are keywords of Clang's lexer in C (TokenKinds.def, KEYALL): never a declared name
_KEYWORD_BUILTINS = frozenset(_BUILTINS) | {"__builtin_choose_expr", "__builtin_LINE", "__builtin_FILE",
                                            "__builtin_FUNCTION", "__builtin_COLUMN", "__builtin_FILE_NAME",
                                            "__builtin_available", "__builtin_omp_required_simd_align"}


def _known_builtins():
    from . import clang_builtins as known
    from orionparser.languages.c.targets import target_arch
    extra = {"aarch64": known.AARCH64, "arm": known.ARM, "x86_64": known.X86}[target_arch()]
    return known.GENERIC | extra | _BUILTIN_KEYWORDS


_KNOWN_BUILTINS = _known_builtins()


def _extra_builtins():
    """The builtins of the target that carry no `__builtin_` / `__sync_` ... prefix (`__rdtsc`, `__clear_cache` ...,
    clang_builtin_decls.py): implicitly declared like the others (audit9 D6)."""
    from . import clang_builtin_decls as decls
    from orionparser.languages.c.targets import target_arch
    family = {"aarch64": "AARCH64", "arm": "ARM", "x86_64": "X86"}[target_arch()]
    return decls.EXTRA_COMMON | getattr(decls, "EXTRA_" + family)


_EXTRA_BUILTINS = _extra_builtins()


def _implicitly_declared(name):
    return name in _IMPLICIT_NAMES or name in _EXTRA_BUILTINS or (name.startswith(_IMPLICIT_PREFIXES)
                                                                  and name in _KNOWN_BUILTINS)


def _literal_text(literal):
    """The characters of one ordinary string literal token (escapes decoded; good enough for asm templates)."""
    body = literal[literal.index('"') + 1:-1]
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c != "\\" or i + 1 >= len(body):
            out.append(c)
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in "01234567":
            m = re.match(r"[0-7]{1,3}", body[i + 1:])
            out.append(chr(int(m[0], 8)))
            i += 1 + len(m[0])
        elif nxt == "x":
            m = re.match(r"[0-9a-fA-F]+", body[i + 2:])
            out.append(chr(int(m[0], 16) & 0xFF) if m else "x")
            i += 2 + (len(m[0]) if m else 0)
        else:
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
    return "".join(out)


def _constraint_text(literal):
    """The value of an asm string literal (escapes decoded: `"\\x2br"` is `+r`, as Clang reads it)."""
    return "".join(_literal_text(part) for part in literal["parts"])


def _literal_chars(literal, offsets):
    """(value, source offset of each character of the value) of a string literal whose parts start at ``offsets``."""
    chars, places = [], []
    for part, start in zip(literal["parts"], offsets):
        body_start = part.index('"') + 1
        i, body = body_start, part[:-1]
        while i < len(body):
            if body[i] == "\\" and i + 1 < len(body):
                m = re.match(r"\\(?:[0-7]{1,3}|x[0-9a-fA-F]+|.)", body[i:])
                chars.append(_literal_text('"' + m[0] + '"'))
                places.append(start + i)
                i += len(m[0])
            else:
                chars.append(body[i])
                places.append(start + i)
                i += 1
    return "".join(chars), places


def _target_constraint(text, i):
    """(length, (an input?, an output?, kind, immediates)) of the target's constraint at ``text[i]``
    (graph/c_asm_constraints.py, measured with clang for x86-64, ARM and AArch64), or None: the target has none.
    On an ARM with floating-point registers `t` `w` `x` are register classes too, other profiles have a few more."""
    from orionparser.graph.c_asm_constraints import CONSTRAINTS
    from orionparser.graph.c_types import _asm_register_target
    target = _asm_register_target()
    table = CONSTRAINTS[target]
    if text[i] == "@":                          # (`@cc<condition>`: the rest of the constraint, matchAsmCCConstraint)
        found = table.get(text[i:])
        return (len(text) - i, found) if found is not None else None
    for length in range(min(6, len(text) - i), 0, -1):
        found = table.get(text[i:i + length])
        if found is not None:
            return length, found
    if target == "arm" and text[i] in "twx":
        from .targets import arm_fp_registers
        if arm_fp_registers():
            return 1, (True, True, "register", None)
    if target == "arm" and text[i] in "hNOj":
        # (Thumb's `h`, Thumb-1's `N` and `O`, `j` from ARMv7 on: the table is ARMv4's; another profile may have
        # them, and is not known well enough here to say that it has not)
        from .targets import arm_without_version
        if not arm_without_version():
            return (2 if text[i:i + 2] == "jw" else 1), (True, True, "register", None)
    return None


def _constraint_kinds(text):
    """The kinds ("register", "memory", "other") a constraint allows (Clang's ConstraintInfo), and the immediates of
    its last constraint that wants one."""
    kinds, immediates, i = set(), None, 0
    while i < len(text):
        c = text[i]
        if c in "moV<>":
            kinds.add("memory")
        elif c in "gX":
            kinds |= {"memory", "register"}
        elif c == "r" or c.isdigit() or c == "[":
            kinds.add("register")
        elif c == "#":
            while i + 1 < len(text) and text[i + 1] != ",":
                i += 1
        elif c in "?!*%inEFp,=+&]":
            kinds |= {"other"} if c in "inEFp" else set()
        else:
            found = _target_constraint(text, i)
            if found is not None:
                kinds.add(found[1][2])
                immediates = found[1][3] or immediates
                i += found[0] - 1
        i += 1
    return kinds, immediates


def _output_constraint(text):
    """{"readwrite", "early", "register", "memory"} of an output constraint, or None if Clang rejects it
    (TargetInfo::validateOutputConstraint; a letter the generic code does not know is the target's:
    _target_constraint)."""
    if not text or text[0] not in "=+":
        return None
    info = {"readwrite": text[0] == "+", "early": False, "register": False, "memory": False}
    i = 1
    while i < len(text):
        c = text[i]
        if c == "&":
            info["early"] = True
        elif c == "r":
            info["register"] = True
        elif c in "moV<>":
            info["memory"] = True
        elif c in "gX":
            info["register"] = info["memory"] = True
        elif c == ",":
            if i + 1 < len(text) and text[i + 1] in "=+":
                i += 1
        elif c == "#":
            while i + 1 < len(text) and text[i + 1] != ",":
                i += 1
        elif c in "?!*%inEF":
            pass
        elif c in "=+[" or c.isdigit():
            return None                         # no target takes these (checked: x86_64, aarch64, riscv64, arm)
        else:
            found = _target_constraint(text, i)
            if found is None or not found[1][1] or (found[1][1] == "+" and not info["readwrite"]):
                return None
            if found[1][2] != "other":          # (an immediate: allowed beside a register, `=Ir`)
                info[found[1][2]] = True
            i += found[0] - 1
        i += 1
    if info["early"] and info["readwrite"] and not info["register"]:
        return None
    return info if info["register"] or info["memory"] else None


def _input_constraint(text, outputs, names):
    """The output an input constraint is tied to (by number or ``[name]``), None if it is not tied, False if Clang
    rejects it (TargetInfo::validateInputConstraint)."""
    if not text:
        return False
    tied = None
    i = 0
    while i < len(text):
        c = text[i]
        if c.isdigit():
            j = i
            while j + 1 < len(text) and text[j + 1].isdigit():
                j += 1
            number = int(text[i:j + 1])
            if number >= len(outputs) or number >= 2 ** 32 or outputs[number]["readwrite"]:
                return False
            if tied is not None and tied != number:
                return False
            tied, i = number, j
        elif c == "[":
            end = text.find("]", i)
            if end < 0 or text[i + 1:end] not in names:
                return False
            number = names.index(text[i + 1:end])
            if (tied is not None and tied != number) or outputs[number]["readwrite"]:
                return False
            tied, i = number, end
        elif c == "#":
            while i + 1 < len(text) and text[i + 1] != ",":
                i += 1
        elif c not in "%mo<>rVgXinEFp,?!*":
            found = _target_constraint(text, i)
            if found is None or not found[1][0]:
                return False
            i += found[0] - 1
        i += 1
    return tied


_LVALUE_TYPES = frozenset({"Identifier", "SubscriptExpression", "CompoundLiteral", "StringLiteral"})


def _lvalue_shape(e):
    """Is the expression an lvalue, as far as its form tells (types aside: spec §12.8.1)?"""
    kind = e["type"]
    if kind in _LVALUE_TYPES:
        return True
    if kind == "MemberExpression":
        return e["operator"] == "->" or _lvalue_shape(e["base"])
    if kind == "UnaryExpression":
        if e["operator"] == "*":
            return True
        if e["operator"] in ("__extension__", "__real__", "__imag__"):
            return _lvalue_shape(e["operand"])
        return False
    if kind == "GenericSelection":       # the selected association decides (types): any lvalue one is taken
        return any(_lvalue_shape(a["expression"]) for a in e["associations"])
    if kind == "CallExpression" and e["callee"].get("type") == "Identifier" \
            and e["callee"].get("name") == "__builtin_choose_expr" and len(e["arguments"]) == 3:
        return _lvalue_shape(e["arguments"][1]) or _lvalue_shape(e["arguments"][2])
    return False


def _asm_template_problem(template, count, names):
    """Clang's GCCAsmStmt::AnalyzeAsmString on an extended asm template: ``%%`` and ``%=`` are escapes, otherwise
    ``%`` takes an optional letter (modifier) and then an operand number below ``count`` (outputs, `+` outputs
    once more, inputs, labels) or ``[name]`` of an operand or label.  None if the template is right, else
    (message, index of the character Clang points at)."""
    escape = "invalid % escape in inline assembly string"
    i, n = 0, len(template)
    while i < n:
        if template[i] != "%":
            i += 1
            continue
        i += 1
        if i >= n:
            return escape, i - 1
        c = template[i]
        i += 1
        if c in "%={}":
            continue
        if c.isalpha() and c.isascii():
            if i >= n:
                return escape, i - 1
            c = template[i]
            i += 1
        if c.isdigit():
            j = i - 1
            while i < n and template[i].isdigit():
                i += 1
            if int(template[j:i]) & 0xFFFFFFFF >= count:
                return "invalid operand number in inline asm string", i - 1
            continue
        if c == "[":
            end = template.find("]", i)
            if end < 0:
                return "unterminated symbolic operand name in inline assembly string", i - 1
            if end == i:
                return "empty symbolic operand name in inline assembly string", i - 1
            if template[i:end] not in names:
                return "unknown symbolic operand name in inline assembly string", i
            i = end + 1
            continue
        return escape, i - 1
    return None


_OPENING = {"(": 0, "PARAM_OPEN": 0, "[": 1, "{": 2, "BLOCK_OPEN": 2, "FUNCTION_OPEN": 2, "GNU_BLOCK_OPEN": 2}
_CLOSING = {")": 0, "]": 1, "}": 2}
_BRACKET_DEPTH = 256         # Clang's default -fbracket-depth


def _symbols_before(parser, kind):
    """The symbols of the parser stack once the reductions for a ``kind`` token are made ([] if it cannot come)."""
    states = parser.statestack.copy()
    symbols = [symbol.type for symbol in parser.symstack]
    while True:
        action = parser.action[states[-1]].get(kind)
        if action is None:
            return []
        if action >= 0:
            return symbols
        rule = parser.productions[-action]
        if rule.len:
            del states[-rule.len:]
            del symbols[-rule.len:]
        states.append(parser.goto[states[-1]][rule.name])
        symbols.append(rule.name)


def _open_brackets(kinds):
    """The brackets open at the end of the symbol types ``kinds``."""
    opened = []
    for kind in kinds:
        if kind in ("(", "[", "{", "PARAM_OPEN"):
            opened.append(kind)
        elif kind in (")", "]", "}") and opened:
            opened.pop()
    return opened


def specifier_closed(parser):
    """The `)` read last is that of a declaration specifier (`__typeof__( )`, `_Atomic( )`, `_Alignas( )`), not of a
    declarator; spec 12.22.24 L1."""
    depth = 0
    for at in range(len(parser.symstack) - 1, 0, -1):
        kind = parser.symstack[at].type
        if kind in (")", "]", "}"):
            depth += 1
        elif kind in ("(", "[", "{", "PARAM_OPEN", "BLOCK_OPEN", "FUNCTION_OPEN", "GNU_BLOCK_OPEN"):
            depth -= 1
        if depth == 0:
            return kind == "(" and parser.symstack[at - 1].type in ("GNU_TYPEOF", "_ATOMIC", "_ALIGNAS")
    return False


def _member_list_open(symbols):
    """Do the stack symbols end in an open member list (`struct S {`, `struct S { int a;`)?"""
    if symbols[-1:] == ["members"]:
        symbols = symbols[:-1]
    return symbols[-1:] == ["{"] and symbols[-2:-1] in (["aggregate_keyword"], ["TAG_NAME"]) \
        and (symbols[-2] == "aggregate_keyword" or symbols[-3:-2] == ["aggregate_keyword"])


def _stack_height(parser, kind):
    """Height of the parser stack once the reductions for a ``kind`` token are made (where it would be shifted),
    or None if the token cannot come here."""
    states = parser.statestack.copy()
    while True:
        action = parser.action[states[-1]].get(kind)
        if action is None:
            return None
        if action >= 0:
            return len(states)
        rule = parser.productions[-action]
        if rule.len:
            del states[-rule.len:]
        states.append(parser.goto[states[-1]][rule.name])


# the extensions of ``require_gnu`` that are Clang's ExtWarn: `__extension__` does not silence them
_EXTENSION_WARNINGS = frozenset({
    "'_Alignof' applied to an expression", "label at end of compound statement", "'_Static_assert' with no message",
    "declaration does not declare anything", "old-style field designator", "missing '=' in designator", "plain '_Complex' requires a type specifier"})

_state = local()
_build_lock = Lock()


def _record(grammar, value, start, end):
    key = id(value)
    known = grammar.positions.get(key)
    if known is None:
        grammar.positions[key] = (start, end)
        grammar.alive.append(value)
    elif known[0] == start and end > known[1]:
        grammar.positions[key] = (start, end)


def _positioned(action, grammar, length):
    """Wrap a production action: record the source span of a reduced "type" dict.

    Every grammar symbol carries ``span = (start, end)`` (offsets into the
    preprocessed text, end exclusive). A node that is passed upward unchanged
    keeps its first span, except that a node extended in place from the same
    start (``a b c`` lists such as string concatenation) widens its end.
    The table lives in ``grammar.positions``; the parse tree is not touched.
    """
    if length == 1:
        # Unit productions dominate (the expression precedence chain): keep them cheap.
        def reduce_one(p):
            action(p)
            symbols = p.slice
            child = symbols[1]
            result = symbols[0]
            value = result.value
            if child.__class__ is LexToken:
                start = child.lexpos
                end = start + len(getattr(child, "spelling", None) or child.value)
                result.span = (start, end)
            else:
                span = getattr(child, "span", None)
                if span is None:
                    return
                result.span = span
                if value is child.value:
                    return
                start, end = span
            if value.__class__ is dict and "type" in value:
                _record(grammar, value, start, end)
        return reduce_one

    def reduce(p):
        action(p)
        symbols = p.slice
        count = len(symbols)
        start = None
        first = 1
        while first < count:
            symbol = symbols[first]
            if symbol.__class__ is LexToken:
                start = symbol.lexpos
                break
            span = getattr(symbol, "span", None)
            if span is not None:
                start = span[0]
                break
            first += 1
        if start is None:
            return
        last = count - 1
        while True:
            symbol = symbols[last]
            if symbol.__class__ is LexToken:
                end = symbol.lexpos + len(getattr(symbol, "spelling", None) or symbol.value)
                break
            span = getattr(symbol, "span", None)
            if span is not None:
                end = span[1]
                break
            last -= 1
        result = symbols[0]
        result.span = (start, end)
        value = result.value
        if value.__class__ is list:
            # `parameters ',' ELLIPSIS`, `identifiers ',' DECL_NAME`, `modifiers TYPEDEF_NAME`:
            # the action appends a node made from the final token to a list.
            if value and symbol.__class__ is LexToken and last == count - 1:
                tail = value[-1]
                if (tail.__class__ is dict and "type" in tail and id(tail) not in grammar.positions
                        and tail.get("name", symbol.value) == symbol.value):
                    _record(grammar, tail, symbol.lexpos, end)
            return
        if value.__class__ is dict and "type" in value:
            _record(grammar, value, start, end)
    return reduce


def _attributes_begin_declarations(grammar):
    """A declaration or function definition that starts with GNU attributes (`__attribute__((format(...)))` on
    the line before `int say(...)`) begins at the first of them, as Clang's Decl::getBeginLoc (spec §12.3)."""
    starts = getattr(grammar, "attribute_starts", None)
    if not starts:
        return
    positions = grammar.positions
    # (the attributes before the first parameter declaration of a K&R definition are the function's: Clang reads
    # them after its declarator; audit9 Z)
    first = {id(value["parameterDeclarations"][0]) for value in grammar.alive
             if value.__class__ is dict and value.get("type") == "FunctionDefinition"
             and value.get("parameterDeclarations")}
    for value in grammar.alive:
        if value.__class__ is dict and value.get("type") in ("Declaration", "FunctionDefinition"):
            span = positions.get(id(value))
            if span is not None and span[0] in starts and id(value) not in first:
                positions[id(value)] = (starts[span[0]], span[1])


def parser_state(source, positioned=False, gnu_extensions=False):
    """Per-thread lexer/parser, reset for ``source``.

    With ``positioned`` the production actions are swapped for wrappers that fill
    ``grammar.positions``; the plain parse keeps the bare actions (and their speed).
    The LALR tables are the same either way.
    """
    if not hasattr(_state, "grammar"):
        grammar = CGrammar()
        with _build_lock:
            _state.lexer = lex.lex(module=grammar)
            _state.parser = yacc.yacc(module=grammar, start="translation_unit", write_tables=False, debug=False)
        _state.actions = [
            (production.callable,
             _positioned(production.callable, grammar, production.len)
             if production.callable is not None and production.len else production.callable)
            for production in _state.parser.productions]
        _state.positioned = False
        _state.grammar = grammar
    if _state.positioned != positioned:
        for production, actions in zip(_state.parser.productions, _state.actions):
            production.callable = actions[positioned]
        _state.positioned = positioned
    _state.grammar.source = source
    _state.grammar.attribute_starts = {}
    _state.grammar.positions = {}
    _state.grammar.alive = []
    _state.grammar.in_system_header = False
    _state.grammar.marker_flags = []
    _state.grammar.gnu_extensions = gnu_extensions
    _state.grammar.tolerant = False
    _state.grammar.checkpoint_hook = None
    _state.grammar.assumed_types = frozenset()
    _state.grammar.keep_undeclared = False
    _state.grammar.lenient = False
    _state.grammar.strict_prototypes = False
    _state.grammar.empty_declaration_seen = False
    _state.lexer.lineno = 1
    _state.lexer.input(source)
    return _state


def strict_file_problem(path, tree):
    """(line, column, message) of what Clang -std=c17 -pedantic-errors reports about a whole file that parsed —
    the strict analysis stands for that setting (spec §12.1) — or None, for a source file that Orion
    preprocesses (a `.i` is the output of a preprocessor and is not checked): no newline at the end of the file
    (-Wnewline-eof, at the end of the last line), no declaration at all (-Wempty-translation-unit, at the end of
    the file: the last newline).  Columns in characters."""
    try:
        text = open(path, "rb").read().decode("utf-8", "replace")
    except OSError:
        return None
    lines = text.split("\n")
    if text and not text.endswith(("\n", "\r")):
        return len(lines), len(lines[-1]) + 1, "no newline at end of file"
    if not tree.get("declarations") and not getattr(_state.grammar, "empty_declaration_seen", False):
        if not text:
            return 1, 1, "ISO C requires a translation unit to contain at least one declaration"
        last = lines[-2].rstrip("\r")
        return len(lines) - 1, len(last) + 1, "ISO C requires a translation unit to contain at least one declaration"
    return None


class CPipeline(CFamilyPipeline):
    source_suffixes = frozenset({".c"})
    preprocessor = "cpp"
    standard = "c17"
    dialect = "c"

    def analyze_file(self, path):
        result = super().analyze_file(path)
        if result.success and self.preprocesses_path(path):    # (a .i is preprocessor output: not checked)
            problem = strict_file_problem(path, result.ast)
            if problem is not None:
                result.success = False
                result.errors = [f"{path}:{problem[0]}:{problem[1]}: {problem[2]}"]
        return result

    def select_preprocessor(self):
        from .preprocess import select_preprocessor
        return select_preprocessor()

    def tokenize(self, source):
        return [self.token_record(token) for token in parser_state(source).lexer]

    def _parse(self, source, collected):
        return self._parse_tree(parser_state(source), source, collected)

    def parse_with_positions(self, source, collected=None, gnu_extensions=False, keep_undeclared=False,
                             lenient=False, strict_prototypes=False, collect_pedantic=None,
                             raw_ucn=frozenset(), defer_asm=False, override=None):
        """Parse and return (tree, positions, alive).

        ``positions[id(node)] = (start, end)`` are offsets into ``source`` for every
        reduced node dict; ``alive`` holds those dicts so that the ids stay unique
        for as long as the caller keeps it. The tree itself is not modified.
        ``gnu_extensions`` accepts GNU spellings (``__attribute__``, statement
        expressions, a stray file-scope ``;``) outside system headers too.  ``raw_ucn``: offsets of identifiers
        whose UCNs stay unexpanded (the preprocessor's RAW_UCN tokens, audit7 R10).  ``defer_asm``: the operands of
        asm statements are left to the graph builder's checks (``positions[("asm", id)]``).  ``override``: what
        `#pragma GCC|clang diagnostic` makes of a diagnostic (pragma_override), for a text that is a part of a unit.
        """
        state = parser_state(source, positioned=True, gnu_extensions=gnu_extensions)
        state.grammar.outer_override = override
        state.grammar.keep_undeclared = keep_undeclared
        state.grammar.lenient = lenient
        state.grammar.strict_prototypes = strict_prototypes and not gnu_extensions
        state.grammar.collect_pedantic = collect_pedantic
        state.grammar.collected_checks = self.collected_checks = [] if collect_pedantic is not None else None
        state.grammar.raw_ucn_offsets = raw_ucn
        state.grammar.defer_asm = defer_asm
        try:
            return self._parse_tree(state, source, collected), state.grammar.positions, state.grammar.alive
        finally:
            state.grammar.positions = {}
            state.grammar.alive = []
            state.grammar.collect_pedantic = state.grammar.collected_checks = None
            state.grammar.defer_asm = False
            state.grammar.outer_override = None
            state.grammar.raw_ucn_offsets = frozenset()

    def parse_tolerant(self, source, collected=None, gnu_extensions=True, lenient=False, strict_prototypes=False,
                       raw_ucn=frozenset(), defer_asm=False):
        """Like :meth:`parse_with_positions`, but errors are cut out instead of raised.

        Returns (tree, positions, alive, errors, assumed_types): ``errors`` is a list of
        :class:`orionparser.languages.c.recovery.RangeError`; a unit without errors is the strict parse."""
        from .recovery import TolerantParse
        state = parser_state(source, positioned=True, gnu_extensions=gnu_extensions)
        state.grammar.lenient = lenient
        state.grammar.strict_prototypes = strict_prototypes and not gnu_extensions
        state.grammar.raw_ucn_offsets = raw_ucn
        state.grammar.defer_asm = defer_asm
        try:
            run = TolerantParse(state, source, collected, self.token_record)
            tree = run.run()
            return tree, state.grammar.positions, state.grammar.alive, run.errors, run.assumed_types
        finally:
            state.grammar.positions = {}
            state.grammar.alive = []
            state.grammar.tolerant = state.grammar.defer_asm = False
            state.grammar.raw_ucn_offsets = frozenset()
            state.grammar.checkpoint_hook = None
            state.grammar.assumed_types = frozenset()

    def _parse_tree(self, state, source, collected):

        def raw_tokens():
            for token in state.lexer:
                if collected is not None:
                    collected.append(self.token_record(token))
                yield token

        extensions = []
        normalized = header_tokens(raw_tokens(), state.grammar, extensions)
        tokens = state.grammar.tokens_for_parse(normalized, state.parser)
        state.grammar.pending_undeclared = None
        unit = state.parser.parse(lexer=state.lexer, tokenfunc=lambda: next(tokens, None))
        state.grammar.flush_undeclared()
        collect = getattr(state.grammar, "collect_pedantic", None)
        if state.grammar.parameter_arrays:
            offset = min(state.grammar.parameter_arrays.values())
            raise state.grammar.error(offset, "array qualifiers and static require an outermost parameter array")
        if state.grammar.identifier_lists and collect is None:
            offset = min(state.grammar.identifier_lists.values())
            raise state.grammar.error(offset, IDENTIFIER_LIST_ERROR)
        if extensions:
            unit["systemHeaderExtensions"] = extensions
        _attributes_begin_declarations(state.grammar)
        return unit
