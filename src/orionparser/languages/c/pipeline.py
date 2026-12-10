"""PLY grammar for preprocessed C translation units."""
import itertools
import re
from threading import Lock, local

from ply import lex, yacc
from ply.lex import LexToken

from orionparser.languages.c_family import CFamilyPipeline, stack_prefix
from .declarations import DeclarationRules
from .lexer import LexicalRules
from .system_headers import header_tokens


_BUILTINS = {"__builtin_va_arg": "BUILTIN_VA_ARG", "__builtin_offsetof": "BUILTIN_OFFSETOF"}
# Built-ins that take type names; recognized in GNU mode only (strict C17 keeps them ordinary names).
_GNU_BUILTINS = {"__builtin_types_compatible_p": "BUILTIN_TYPES_COMPATIBLE"}
# GCC >= 7 knows these types; glibc then uses them, and otherwise typedefs them (`typedef float _Float32;`).
_FLOAT_N = frozenset({"_Float16", "_Float32", "_Float64", "_Float32x", "_Float64x", "_Float128x", "__float128"})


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
            p[1].append(p[2])
            p[0] = p[1]

    def p_statement(self, p):
        """statement : block
                     | optional_expression ';'
                     | RETURN optional_expression ';'
                     | BREAK ';'
                     | CONTINUE ';'"""
        kind = p.slice[1].type
        if kind == "block":
            p[0] = p[1]
        elif kind == "optional_expression":
            p[0] = {"type": "ExpressionStatement", "expression": p[1]}
        elif kind == "RETURN":
            p[0] = {"type": "ReturnStatement", "expression": p[2]}
        else:
            enclosing = {"WHILE", "FOR", "DO"} if kind == "CONTINUE" else {"WHILE", "FOR", "DO", "SWITCH"}
            if self.enclosing_control(p.stack, enclosing) is None:
                raise self.error(p.lexpos(1), f"{p[1]} outside its enclosing control statement")
            p[0] = {"type": p[1].capitalize() + "Statement"}

    def p_controlled(self, p):
        "controlled : control_scope statement"
        p[0] = p[2]

    def p_control_scope(self, p):
        "control_scope :"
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
        if p.slice[1].type == "LABEL_NAME":
            if p[1] in self.labels:
                raise self.error(max(self.labels[p[1]], p.lexpos(1)), f"duplicate label {p[1]!r}")
            self.labels[p[1]] = p.lexpos(1)
            p[0] = {"type": "LabeledStatement", "label": p[1], "body": p[3]}
        else:
            switch = self.enclosing_control(p.stack, {"SWITCH"})
            if switch is None:
                raise self.error(p.lexpos(1), f"{p[1]} outside switch")
            if p.slice[1].type == "DEFAULT":
                if hasattr(switch, "default_offset"):
                    raise self.error(max(switch.default_offset, p.lexpos(1)), "duplicate default label")
                switch.default_offset = p.lexpos(1)
            p[0] = {"type": "CaseStatement", "test": p[2] if len(p) == 5 else None, "body": p[len(p)-1]}

    def p_gnu_labeled_declaration(self, p):
        """statement : LABEL_NAME ':' declaration
                     | CASE conditional ':' declaration
                     | DEFAULT ':' declaration"""
        # C2x (Clang 18 accepts it in C17 mode as an extension): a label right before a declaration.
        if not getattr(self, "gnu_extensions", False):
            self.unexpected(self.after_colon)    # where the strict parse always stopped
        self.p_label(p)

    def p_goto(self, p):
        "statement : GOTO LABEL_NAME ';'"
        self.goto_targets.setdefault(p[2], p.lexpos(2))
        p[0] = {"type": "GotoStatement", "label": p[2]}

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

    def unexpected(self, offset):
        match = re.match(r"[A-Za-z_$][\w$]*|\S", self.source[offset:offset + 200])
        raise self.error(offset, f"unexpected {match[0] if match else 'end of file'!r}")

    def require_gnu(self, offset, what):
        if not getattr(self, "gnu_extensions", False):
            raise self.error(offset, f"GNU extension ({what}) outside GNU mode")

    def p_gnu_case_range(self, p):
        "statement : CASE conditional ELLIPSIS conditional ':' statement"
        self.require_gnu(p.lexpos(3), "case range")
        if self.enclosing_control(p.stack, {"SWITCH"}) is None:
            raise self.error(p.lexpos(1), "case outside switch")
        p[0] = {"type": "CaseStatement", "test": p[2], "last": p[4], "body": p[6]}

    def p_gnu_conditional(self, p):
        "conditional : logical_or '?' ':' conditional"
        self.require_gnu(p.lexpos(2), "conditional with omitted operand")
        p[0] = {"type": "ConditionalExpression", "test": p[1], "consequent": None, "alternate": p[4]}

    def p_gnu_types_compatible(self, p):
        "primary : BUILTIN_TYPES_COMPATIBLE '(' type_name ',' type_name ')'"
        self.require_gnu(p.lexpos(1), "__builtin_types_compatible_p")
        p[0] = {"type": "BuiltinExpression", "name": p[1], "arguments": [p[3], p[5]]}

    def p_gnu_computed_goto(self, p):
        "statement : GOTO '*' expression ';'"
        self.require_gnu(p.lexpos(2), "computed goto")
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
        if body["labels"] is not None and "goto" not in qualifiers:
            raise self.error(p.lexpos(5), "asm goto labels without the goto qualifier")
        # (`asm goto("…")` without a label list: Clang 18 accepts it, so it is accepted here too)
        self.check_asm(body)
        p[0] = {"type": "GNUAsmStatement", "keyword": p[1], "qualifiers": qualifiers, **body}

    def p_gnu_asm_external(self, p):
        "external : GNU_ASM '(' string_literal ')' ';'"
        self.check_plain_literal(p[3], p.lexpos(3))
        p[0] = {"type": "GNUFileScopeAsm", "keyword": p[1], "template": p[3]}

    # What Clang's Sema checks without knowing the target (the constraint letters and register names are the
    # target's: not checked, spec §12.8.1): ordinary string literals, output constraints that start with `=` or
    # `+` and name an lvalue, inputs without them, unique operand / label names, the operand references of the
    # template (GCCAsmStmt::AnalyzeAsmString).
    _LVALUES = frozenset({"Identifier", "SubscriptExpression", "MemberExpression", "CompoundLiteral", "StringLiteral"})

    def check_plain_literal(self, literal, offset):
        for part in literal["parts"]:
            self.plain_string(part, offset)

    def check_asm(self, body):
        spots = self.asm_spots
        self.check_plain_literal(body["template"], spots.get(id(body["template"]), 0))
        names = {}
        for role, operands in (("output", body["outputs"]), ("input", body["inputs"])):
            for operand in operands:
                at, expression_at = spots.get(id(operand), (0, 0))
                self.check_plain_literal(operand["constraint"], at)
                constraint = "".join(_literal_text(part) for part in operand["constraint"]["parts"])
                if role == "output":
                    if not constraint.startswith(("=", "+")):
                        raise self.error(at, f"invalid output constraint {constraint!r} in asm")
                    expression = operand["expression"]
                    if expression["type"] == "CastExpression":
                        raise self.error(expression_at, "invalid use of a cast in an inline asm context requiring "
                                                        "an lvalue")
                    if expression["type"] not in self._LVALUES and not (
                            expression["type"] == "UnaryExpression" and expression["operator"] == "*"):
                        raise self.error(expression_at, "invalid lvalue in asm output")
                elif constraint.startswith(("=", "+")):
                    raise self.error(at, f"invalid input constraint {constraint!r} in asm")
                if operand["name"] is not None:
                    if operand["name"] in names:
                        raise self.error(at, f"duplicate use of asm operand name {operand['name']!r}")
                    names[operand["name"]] = role
        alternatives = {"".join(_literal_text(part) for part in o["constraint"]["parts"]).count(",") + 1
                        for o in body["outputs"] + body["inputs"]}
        if len(alternatives) > 1:
            operand = (body["outputs"] + body["inputs"])[0]
            raise self.error(spots.get(id(operand), (0, 0))[0], "asm constraint has an unexpected number of alternatives")
        for clobber in body["clobbers"]:
            self.check_plain_literal(clobber, spots.get(id(clobber), 0))
        labels = body["labels"] or []
        for label in labels:
            if label in names:
                raise self.error(self.goto_targets.get(label, 0), f"duplicate use of asm operand name {label!r}")
            names[label] = "label"
        if not body["basic"]:
            count = len(body["outputs"]) + len(body["inputs"]) + len(labels) + sum(
                1 for o in body["outputs"] if _literal_text(o["constraint"]["parts"][0]).startswith("+"))
            problem = _asm_template_problem("".join(_literal_text(part) for part in body["template"]["parts"]),
                                            count, names)
            if problem:
                raise self.error(spots.get(id(body["template"]), 0), problem)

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
        self.asm_spots[id(p[1])] = p.lexpos(1)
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
        match = re.compile(r"\s*").match(self.source, opening + 1)
        self.asm_spots[id(p[0])] = (p.lexpos(len(p) - 4), match.end())

    def p_asm_clobbers(self, p):
        """asm_clobbers : empty
                        | asm_clobber_list
           asm_clobber_list : string_literal
                            | asm_clobber_list ',' string_literal"""
        if len(p) == 2:
            if p[1] is None:
                p[0] = []
            elif p.slice[1].type == "string_literal":
                self.asm_spots[id(p[1])] = p.lexpos(1)
                p[0] = [p[1]]
            else:
                p[0] = p[1]
        else:
            self.asm_spots[id(p[3])] = p.lexpos(3)
            p[1].append(p[3])
            p[0] = p[1]

    def p_asm_labels(self, p):
        """asm_labels : asm_label_list
           asm_label_list : asm_name
                          | asm_label_list ',' asm_name"""
        if p.slice[0].type == "asm_labels":
            p[0] = p[1]
            return
        offset = p.lexpos(len(p) - 1)
        name = p[len(p) - 1]
        self.goto_targets.setdefault(name, offset)
        if len(p) == 2:
            p[0] = [name]
        else:
            p[1].append(name)
            p[0] = p[1]

    def p_asm_name(self, p):
        """asm_name : NAME
                    | TYPEDEF_NAME"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = p[1]

    def p_gnu_label_address(self, p):
        "primary : AND LABEL_NAME"
        self.require_gnu(p.lexpos(1), "label address")
        self.goto_targets.setdefault(p[2], p.lexpos(2))
        p[0] = {"type": "GNULabelAddress", "label": p[2]}

    def p_gnu_empty_compound_literal(self, p):
        "postfix : '(' type_name ')' '{' '}'"
        self.require_gnu(p.lexpos(4), "empty initializer")
        p[0] = {"type": "CompoundLiteral", "target": p[2], "elements": []}

    def p_switch(self, p):
        "statement : SWITCH '(' expression ')' controlled"
        p[0] = {"type": "SwitchStatement", "test": p[3], "body": p[5]}

    def p_if(self, p):
        """statement : IF '(' expression ')' controlled %prec IF
                     | IF '(' expression ')' controlled ELSE controlled"""
        p[0] = {"type": "IfStatement", "test": p[3], "consequent": p[5], "alternate": p[7] if len(p) == 8 else None}

    def p_loop(self, p):
        """statement : WHILE '(' expression ')' controlled
                     | DO controlled WHILE '(' expression ')' ';'"""
        if p.slice[1].type == "WHILE":
            p[0] = {"type": "WhileStatement", "test": p[3], "body": p[5]}
        else:
            p[0] = {"type": "DoWhileStatement", "test": p[5], "body": p[2]}

    def p_for(self, p):
        """statement : FOR '(' for_init optional_expression ';' optional_expression ')' controlled
           for_init : declaration
                    | optional_expression ';'"""
        if p.slice[0].type == "for_init":
            p[0] = p[1]
        else:
            p[0] = {"type": "ForStatement", "init": p[3], "test": p[4], "update": p[6], "body": p[8]}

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
                      | unary '=' assignment
                      | unary ASSIGN_OP assignment"""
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
        p[0] = p[1] if len(p) == 2 else {"type": "CastExpression", "target": p[2], "operand": p[4]}

    def p_unary(self, p):
        """unary : postfix
                 | INC unary
                 | DEC unary
                 | '+' cast
                 | '-' cast
                 | '*' cast
                 | '&' cast
                 | '!' cast
                 | '~' cast
                 | SIZEOF unary
                 | SIZEOF '(' type_name ')'
                 | _ALIGNOF '(' type_name ')'"""
        if len(p) == 2:
            p[0] = p[1]
        else:
            p[0] = {"type": "UnaryExpression", "operator": p[1], "operand": p[len(p)-2] if len(p) == 5 else p[2],
                    "prefix": True}

    def p_gnu_extension(self, p):
        "unary : GNU_EXTENSION cast"
        self.require_gnu(p.lexpos(1), "__extension__")
        p[0] = {"type": "UnaryExpression", "operator": "__extension__", "operand": p[2], "prefix": True}

    _DECLARATION_START = frozenset({"TYPE", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC", "STRUCT", "UNION",
                                    "ENUM", "_ALIGNAS", "_ATOMIC", "_STATIC_ASSERT", "GNU_TYPEOF"})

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
        keep = []
        if self.stack_prefix(parser, "GNU_EXTENSION") is not None:
            if self.stack_prefix(parser, "STORAGE") is not None:      # the start of a block item
                declaration = following is not None and (
                    following.type in self._DECLARATION_START
                    or (following.type == "NAME" and self.is_typedef(following.value, parser.symstack)))
                keep = [] if declaration else run[:1]
            else:
                keep = run
        for item in keep:
            item.decided = True
        rest = keep + ([following] if following is not None else [])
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
        p[0] = {"type": "GNUTypeof", "operand": p[3]}

    def p_builtin(self, p):
        """primary : BUILTIN_VA_ARG '(' assignment ',' type_name ')'
                   | BUILTIN_OFFSETOF '(' type_name ',' offset_member ')'"""
        p[0] = {"type": "BuiltinExpression", "name": p[1], "arguments": [p[3], p[5]]}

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
        "primary : _GENERIC '(' assignment ',' associations ')'"
        p[0] = {"type": "GenericSelection", "expression": p[3], "associations": p[5]}

    def p_association(self, p):
        """association : type_name ':' assignment
                       | DEFAULT ':' assignment"""
        p.set_lexpos(0, p.lexpos(1))
        p[0] = {"type": "GenericAssociation", "target": None if p.slice[1].type == "DEFAULT" else p[1],
                "expression": p[3]}

    def p_primary(self, p):
        """primary : NAME
                   | NUMBER
                   | CHARACTER
                   | string_literal
                   | '(' expression ')'"""
        if len(p) == 4:
            p[0] = p[2]
        elif p.slice[1].type == "NAME":
            p[0] = {"type": "Identifier", "name": p[1]}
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
        else:
            p[1]["parts"].append(p[2])
            p[0] = p[1]

    stack_prefix = staticmethod(stack_prefix)

    def name_binding(self, name, stack):
        for symbol in reversed(stack):
            if hasattr(symbol, "scope") and name in symbol.scope:
                return symbol.scope[name]
        return self.file_scope.get(name, name in self.assumed_types)

    @staticmethod
    def at_declarator_end(parser):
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
                return symbols[-1] in ("first_head", "next_head")
            rule = parser.productions[-action]
            if rule.len:
                del states[-rule.len:]
                del symbols[-rule.len:]
            states.append(parser.goto[states[-1]][rule.name])
            symbols.append(rule.name)

    def asm_label(self, token):
        """An asm label ``__asm__("name")`` (dropped; noted among the extensions as before): no qualifier, one
        ordinary string literal (adjacent ones concatenated)."""
        if token.asm_qualifiers:
            first = token.asm_qualifiers[0]
            raise self.error(first.lexpos, f"meaningless '{first.value}' on asm outside function")
        group = token.asm_group
        if len(group) < 3 or group[-1].type != ")" or any(item.type != "STRING" for item in group[1:-1]):
            self.unexpected(group[1].lexpos if len(group) > 1 else token.lexpos)
        for item in group[1:-1]:
            self.plain_string(item.value, item.lexpos)
        sink, record = token.asm_record
        if not getattr(token, "asm_noted", False):
            token.asm_noted = True
            sink.append(record)

    def plain_string(self, literal, offset):
        prefix = literal[:literal.index('"')]
        if prefix:
            kind = "wide" if prefix == "L" else "unicode"
            raise self.error(offset, f"cannot use {kind} string literal in 'asm'")

    def is_typedef(self, name, stack):
        return bool(self.name_binding(name, stack))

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
        if self.storage_classes(head["specifiers"]) not in ([], ["static"], ["extern"]):
            raise self.error(offset, "invalid function definition storage class")
        node = head["declarators"][0]["declarator"]
        constructor = None
        while node["type"] != "Identifier":
            constructor, node = node, node["declarator"]
        if not constructor or constructor["type"] != "FunctionDeclarator":
            raise self.error(offset, "function definition requires a function declarator")
        return constructor

    def reset_scopes(self):
        make_dict, make_set = (JournaledDict, JournaledSet) if self.tolerant else (dict, set)
        self.file_scope = make_dict()
        self.prototype_openings = make_dict()
        self.parameter_arrays = make_dict()
        self.identifier_lists = make_dict()
        self.void_parameters = make_set()
        self.void_declarations = make_set()

    def journals(self):
        return (self.file_scope, self.prototype_openings, self.parameter_arrays, self.identifier_lists,
                self.void_parameters, self.void_declarations)

    def tokens_for_parse(self, tokens, parser, resume=False):
        self.labels = {}
        self.goto_targets = {}
        self.after_colon = 0
        self.after_asm_label = False
        self.asm_spots = {}
        if not resume:
            self.reset_scopes()
        hook = self.checkpoint_hook
        following = None
        previous = None
        token = next(tokens, None)
        while token is not None:
            if token.type == "GNU_EXTENSION" and not getattr(token, "decided", False):
                token, tokens = self.gnu_extension_run(token, tokens, parser)
                if token is None:
                    break
                continue
            if (token.type == ";" and getattr(self, "gnu_extensions", False)
                    and self.stack_prefix(parser, ";") is None
                    and (self.stack_prefix(parser, "TYPE") or 99) <= 2):
                # GNU: an empty declaration (stray `;`) at file scope is accepted.
                token = following if following is not None else next(tokens, None)
                following = None
                continue
            if self.after_asm_label and token.type not in ("=", ",", ";"):
                # after an asm label: an initializer, the next declarator or the end of the declaration
                # (`int f(void) __asm__("g") { … }` is no function definition: Clang rejects it too)
                self.unexpected(token.lexpos)
            self.after_asm_label = False
            if token.type == "GNU_ASM":
                if self.stack_prefix(parser, "GNU_ASM") is not None:
                    # a GNU asm statement / file-scope asm: the qualifiers and the parenthesized group are parsed
                    if token.after_attribute is not None:
                        raise self.error(token.after_attribute, "an attribute list cannot appear here")
                    tokens = itertools.chain(token.asm_group, [following] if following is not None else [], tokens)
                    following = None
                elif self.at_declarator_end(parser):
                    self.asm_label(token)
                    self.after_asm_label = True
                    token = following if following is not None else next(tokens, None)
                    following = None
                    continue
                else:
                    self.unexpected(token.lexpos)       # `return __asm__("x") 1;`, a parameter, a member …
            if token.type == "NAME":
                builtin = _BUILTINS.get(token.value) or (
                    _GNU_BUILTINS.get(token.value) if getattr(self, "gnu_extensions", False) else None)
                if builtin and self.stack_prefix(parser, builtin) is not None:
                    following = next(tokens, None)
                    if following is not None and following.type == "(":
                        token.type = builtin
                if token.type == "NAME" and self.stack_prefix(parser, "LABEL_NAME") is not None:
                    if following is None:
                        following = next(tokens, None)
                    if previous == "GOTO" or (following and following.type == ":") or (
                            previous == "AND" and getattr(self, "gnu_extensions", False)):
                        token.type = "LABEL_NAME"
                if token.type == "NAME" and token.value in _FLOAT_N and getattr(token, "system_header", False) \
                        and not self.is_typedef(token.value, parser.symstack):
                    if following is None:
                        following = next(tokens, None)
                    # `typedef float _Float32;` declares it (right after specifiers); `f(_Float32, int)` uses it
                    declared = (following is not None and following.type in {";", ","}
                                and previous in {"TYPE", "TYPEDEF_NAME", "QUALIFIER", "STORAGE"}
                                and self.stack_prefix(parser, "DECL_NAME") is not None)
                    token.type = "DECL_NAME" if declared else "TYPE"
                if token.type == "NAME":
                    token.type = self.classify_name(token, parser)
                    if token.type == "DECL_NAME" and not getattr(self, "gnu_extensions", False) \
                            and self.at_external_start(parser):
                        self.unexpected(token.lexpos)   # implicit int at file scope: strict C17 stops here
            elif token.type in {"(", "*"} and not getattr(self, "gnu_extensions", False) \
                    and self.at_external_start(parser):
                self.unexpected(token.lexpos)           # `(*f)();` / `*p;` with implicit int
            elif token.type == "_ATOMIC":
                following = next(tokens, None)
                if following is None or following.type != "(":
                    token.type = "QUALIFIER"
            elif token.type == "(" and (prefix := self.stack_prefix(parser, "PARAM_OPEN")) is not None:
                if self.stack_prefix(parser, "(") is None:
                    token.type = "PARAM_OPEN"
                else:
                    # In a parameter declaration, (T) starts an abstract
                    # function declarator when T is a visible typedef name.
                    following = next(tokens, None)
                    if following is not None and (following.type in {"TYPE", "STORAGE", "STATIC", "FUNCTION_SPEC", "QUALIFIER", "_ALIGNAS", "_ATOMIC", "STRUCT", "UNION", "ENUM", ")"}
                            or (following.type == "NAME" and self.is_typedef(following.value, parser.symstack[:prefix]))):
                        token.type = "PARAM_OPEN"
            elif token.type == "{":
                kinds = ("FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN") if token.system_header else ("FUNCTION_OPEN", "BLOCK_OPEN")
                for kind in kinds:
                    if self.stack_prefix(parser, kind) is not None:
                        token.type = kind
                        break
            if token.type in {"FUNCTION_OPEN", "BLOCK_OPEN", "GNU_BLOCK_OPEN", "PARAM_OPEN", "FOR", "IF", "WHILE", "DO", "SWITCH"}:
                token.scope = {}
            if hook is not None and len(parser.statestack) <= 3 and hasattr(token, "idx")                     and self.at_external_start(parser, token.type):
                hook(token)
            self.lookahead_offset = token.lexpos
            yield token
            if token.type == "FUNCTION_OPEN":
                # The header has reduced before the first body token is read.
                head = next(sym for sym in reversed(parser.symstack)
                            if sym.type in {"first_head", "old_head", "implicit_head", "implicit_old_head"})
                constructor = self.definition_declarator(head.value, token.lexpos)
                if head.type in {"old_head", "implicit_old_head"}:
                    declarations = next(sym.value for sym in reversed(parser.symstack) if sym.type == "old_declarations")
                    self.check_identifier_declarations(constructor["parameters"], declarations, token.lexpos)
                    del self.identifier_lists[id(constructor)]
                    token.scope.update(head.scope)
                else:
                    parameters = constructor["parameters"]
                    if parameters and parameters[0]["type"] == "Identifier":
                        if not getattr(self, "gnu_extensions", False):
                            raise self.error(token.lexpos, "missing declarations for identifier-list parameters")
                        # GNU / C89: `f(a, b) { … }` — undeclared parameters are int.
                        self.identifier_lists.pop(id(constructor), None)
                    if len(parameters) != 1 or id(parameters[0]) not in self.void_parameters:
                        for param in parameters:
                            if param["type"] == "Parameter" and self.declarator_name(param["declarator"]) is None:
                                raise self.error(token.lexpos, "unnamed parameter in C17 function definition")
                    opening = self.prototype_openings[id(constructor)]
                    if hasattr(opening, "star_offset"):
                        raise self.error(opening.star_offset, "[*] requires function prototype scope")
                    token.scope.update(opening.scope)
            if previous == ":":
                self.after_colon = token.lexpos
            previous = token.type
            token = following if following is not None else next(tokens, None)
            following = None

    def p_error(self, token):
        if token is None:
            raise self.error(len(self.source), "unexpected end of file")
        raise self.error(token.lexpos, f"unexpected {token.value!r}")


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b",
            "\\": "\\", "'": "'", '"': '"', "?": "?"}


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


def _asm_template_problem(template, count, names):
    """Clang's GCCAsmStmt::AnalyzeAsmString on an extended asm template: ``%%`` and ``%=`` are escapes, otherwise
    ``%`` takes an optional letter (modifier) and then an operand number below ``count`` (outputs, `+` outputs
    once more, inputs, labels) or ``[name]`` of an operand or label.  None if the template is right."""
    i, n = 0, len(template)
    while i < n:
        if template[i] != "%":
            i += 1
            continue
        i += 1
        if i >= n:
            return "invalid % escape in inline assembly string"
        c = template[i]
        i += 1
        if c in "%=":
            continue
        if c.isalpha() and c.isascii():
            if i >= n:
                return "invalid % escape in inline assembly string"
            c = template[i]
            i += 1
        if c.isdigit():
            j = i - 1
            while i < n and template[i].isdigit():
                i += 1
            if int(template[j:i]) >= count:
                return "invalid operand number in inline asm string"
            continue
        if c == "[":
            end = template.find("]", i)
            if end < 0:
                return "unterminated symbolic operand name in inline assembly string"
            if end == i:
                return "empty symbolic operand name in inline assembly string"
            if template[i:end] not in names:
                return "unknown symbolic operand name in inline assembly string"
            i = end + 1
            continue
        return "invalid % escape in inline assembly string"
    return None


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
    _state.grammar.positions = {}
    _state.grammar.alive = []
    _state.grammar.in_system_header = False
    _state.grammar.gnu_extensions = gnu_extensions
    _state.grammar.tolerant = False
    _state.grammar.checkpoint_hook = None
    _state.grammar.assumed_types = frozenset()
    _state.lexer.lineno = 1
    _state.lexer.input(source)
    return _state


class CPipeline(CFamilyPipeline):
    source_suffixes = frozenset({".c"})
    preprocessor = "cpp"
    standard = "c17"
    dialect = "c"

    def select_preprocessor(self):
        from .preprocess import select_preprocessor
        return select_preprocessor()

    def tokenize(self, source):
        return [self.token_record(token) for token in parser_state(source).lexer]

    def _parse(self, source, collected):
        return self._parse_tree(parser_state(source), source, collected)

    def parse_with_positions(self, source, collected=None, gnu_extensions=False):
        """Parse and return (tree, positions, alive).

        ``positions[id(node)] = (start, end)`` are offsets into ``source`` for every
        reduced node dict; ``alive`` holds those dicts so that the ids stay unique
        for as long as the caller keeps it. The tree itself is not modified.
        ``gnu_extensions`` accepts GNU spellings (``__attribute__``, statement
        expressions, a stray file-scope ``;``) outside system headers too.
        """
        state = parser_state(source, positioned=True, gnu_extensions=gnu_extensions)
        try:
            return self._parse_tree(state, source, collected), state.grammar.positions, state.grammar.alive
        finally:
            state.grammar.positions = {}
            state.grammar.alive = []

    def parse_tolerant(self, source, collected=None, gnu_extensions=True):
        """Like :meth:`parse_with_positions`, but errors are cut out instead of raised.

        Returns (tree, positions, alive, errors, assumed_types): ``errors`` is a list of
        :class:`orionparser.languages.c.recovery.RangeError`; a unit without errors is the strict parse."""
        from .recovery import TolerantParse
        state = parser_state(source, positioned=True, gnu_extensions=gnu_extensions)
        try:
            run = TolerantParse(state, source, collected, self.token_record)
            tree = run.run()
            return tree, state.grammar.positions, state.grammar.alive, run.errors, run.assumed_types
        finally:
            state.grammar.positions = {}
            state.grammar.alive = []
            state.grammar.tolerant = False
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
        unit = state.parser.parse(lexer=state.lexer, tokenfunc=lambda: next(tokens, None))
        if state.grammar.parameter_arrays:
            offset = min(state.grammar.parameter_arrays.values())
            raise state.grammar.error(offset, "array qualifiers and static require an outermost parameter array")
        if state.grammar.identifier_lists:
            offset = min(state.grammar.identifier_lists.values())
            raise state.grammar.error(offset, "identifier list outside its function definition")
        if extensions:
            unit["systemHeaderExtensions"] = extensions
        return unit
