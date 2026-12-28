"""Warnings Clang gives only where they are asked for, raised to errors by `#pragma GCC|clang diagnostic error "-W…"`
(docs/specs/c-property-graph-spec.md §12.22.5).

They are all default-on warnings that Orion otherwise never reports, so each is detected only when a diagnostic
pragma before it makes it an error (``SemanticChecks.diag_override``): no change for any other source.

* `-Wdivision-by-zero`, `-Wshift-count-overflow`, `-Wshift-count-negative`: Sema's DiagRuntimeBehavior.  In a function
  they are kept until the function's analysis (AnalysisBasedWarnings flushes PossiblyUnreachableDiags: dropped when
  the statement is not reachable in the CFG) and reported after every error of the body, before `-Wreturn-type`.
* `-Wreturn-type`, control reaches the end of a non-void function (CheckFallThroughForBody).
"""
from __future__ import annotations

import re

from . import model as _model

M_FUNC = _model.FUNC
M_VAR = _model.VAR


def quals_of_text(text):
    return (text or "").split()

_COMPOUND = {"/=": "/", "%=": "%", "<<=": "<<", ">>=": ">>"}


class AnalysisWarnings:
    """Mixin of SemanticChecks."""

    def promoted_bits(self, expression):
        """The width in bits of the integer-promoted type of ``expression``, or None."""
        try:
            typed = self.evaluator.type_of(expression)
            promoted = self.evaluator.promoted(typed) if typed is not None else None
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return None
        if promoted is None:
            return None
        ct = promoted[0]
        if ct is None or ct[1] or not isinstance(ct[0], str):
            return None
        found = self.evaluator.int_type(ct[0])
        return found[0] if found else None

    def check_operand_values(self, e, op, compound=False):
        """`x / 0`, `x % 0`, `x << 40`, `x >> -1`: the warnings a diagnostic pragma may have made errors."""
        if not self.check_on or not self.diag_pragmas or self.unevaluated:
            return
        base = _COMPOUND.get(op) if compound else op
        if base not in ("/", "%", "<<", ">>"):
            return
        right = e.get("right")
        if right is None:
            return
        at = self.operator_after(e["left"], op)
        if at is None:
            return
        try:
            value = self.evaluator.fold_int(right)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return
        if value is None:
            return
        message = None
        if base in ("/", "%"):
            if value == 0:
                message = "division by zero is undefined" if base == "/" else "remainder by zero is undefined"
        elif value < 0:
            message = "shift count is negative"
        else:
            bits = self.promoted_bits(e["left"])
            if bits is not None and value >= bits:
                message = "shift count >= width of type"
        if message is None or self.diag_override(at, message) != "error":
            return
        if self.fn is None:
            self.reject(at, message, forced=True)
            return
        late = getattr(self.fn, "late_diags", None)
        if late is None:
            late = self.fn.late_diags = []
        late.append((at, message))

    def unused_attribute(self, item):
        """The declaration of ``item`` (an init-declarator) carries `__attribute__((unused))` (its own or its
        specifiers')."""
        try:
            attributes = self.attributes_of(self.item_attribute_groups(item))
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return False
        return any(str(a.get("name", "")).strip("_") in ("unused", "maybe_unused") for a in attributes
                   if isinstance(a, dict))

    def scope_exit_warnings(self, scope, owner, labels=None):
        """-Wunused-variable (and, for a function's outermost block, -Wunused-label) at the end of a scope
        (ActOnPopScope: DiagnoseUnusedDecl, in declaration order): a local variable no expression names, without
        `__attribute__((unused))`; a label no goto names (an error only under a diagnostic pragma; audit9 W 7)."""
        found = []
        for name, node in scope.items():
            entry = self.local_decls.get(node)
            if entry is None or node in self.referenced:
                continue
            offset, exempt = entry
            if exempt or self.nodes[node].get("role") != "local" or self.nodes[node].get("implicit"):
                continue
            found.append((offset, f"unused variable '{name}'"))
        if labels is not None:
            used = {key for _, key in labels.label_refs} | labels.label_uses | {j[1] for j in labels.jumps}
            for key, statement in labels.label_stmts.items():
                if key in used:
                    continue
                at = self.start_of(statement)
                body = self.start_of(statement["body"])
                try:
                    around = self.attributes_of(self.group_offsets(self.leading_attributes(at), body))
                except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                    around = []
                if any(isinstance(a, dict) and str(a.get("name", "")).strip("_") in ("unused", "maybe_unused")
                       for a in around):
                    continue
                if "@" in key and isinstance(key, str):       # (a local label: reported at its `__label__`)
                    at = int(key.rsplit("@", 1)[1])
                found.append((at, f"unused label '{statement['label']}'"))
        for offset, message in sorted(found):
            self.about(owner)
            self.type_reject(offset, message, "warning")

    def note_unused_attribute(self, groups, name):
        """A file-scope declaration with `__attribute__((unused))` / `((used))`: the name is exempt from
        -Wunused-function / -Wunused-variable at the end of the unit."""
        if not self.diag_pragmas or self.fn is not None:
            return
        try:
            attributes = self.attributes_of(groups)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return
        if any(isinstance(a, dict) and str(a.get("name", "")).strip("_") in ("unused", "used", "maybe_unused")
               for a in attributes):
            self.unused_attr_decls.add(name)

    # -- -Wformat-pedantic (spec 12.22.17, 12.22.21): the one format diagnostic that is an Extension (a member of
    # -Wpedantic), so an error under -pedantic-errors: `%p` with a pointer to something else than void, scanf's `%p`
    # with a pointer to a pointer to something else than void ---------------------------------------------------
    _FORMATS = {"printf": ("printf", 0, 1), "fprintf": ("printf", 1, 2), "sprintf": ("printf", 1, 2),
                "snprintf": ("printf", 2, 3), "scanf": ("scanf", 0, 1), "fscanf": ("scanf", 1, 2),
                "sscanf": ("scanf", 1, 2)}
    _CHECKED_FORMATS = {"__builtin___printf_chk": ("printf", 1, 2), "__builtin___fprintf_chk": ("printf", 2, 3),
                        "__builtin___sprintf_chk": ("printf", 3, 4), "__builtin___snprintf_chk": ("printf", 4, 5)}
    _FORMAT_FAMILY = {"printf": "printf", "printf0": "printf", "freebsd_kprintf": "printf", "os_log": "printf",
                      "os_trace": "printf", "scanf": "scanf"}

    def format_attributes(self, groups):
        """[(family, format argument, first formatted argument)] (from 0) of the ``format`` attributes in
        ``groups`` that Clang checks (one with 0 for the first argument, a va_list function's, is not)."""
        if not self.strict and not self.diag_pragmas:
            return []
        out = []
        try:
            for item in self.attributes_of(groups):
                if item.get("name") != "format" or len(item.get("args") or ()) != 3:
                    continue
                start, end = item["args"][0]
                family = self._FORMAT_FAMILY.get(re.sub(r"^__(.*)__$", r"\1", self.source[start:end].strip()))
                form, first = self.attribute_ice(item, 1), self.attribute_ice(item, 2)
                if family and isinstance(form, int) and isinstance(first, int) and form > 0 and first > 0:
                    out.append((family, form - 1, first - 1))
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            pass
        return out

    def note_format(self, groups, name):
        """The ``format`` / ``format_arg`` attributes of a function (they add up over its declarations), by name."""
        for place in self.format_attributes(groups):
            known = self.formats.setdefault(name, [])
            if place not in known:
                known.append(place)
        if self.strict or self.diag_pragmas:
            try:
                for item in self.attributes_of(groups):
                    if item.get("name") == "format_arg" and len(item.get("args") or ()) == 1:
                        index = self.attribute_ice(item, 0)
                        if isinstance(index, int) and index > 0:
                            self.format_args.setdefault(name, []).append(index - 1)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                pass

    def note_object_format(self, node, groups, init=None):
        """The same of a variable, a parameter or a member that is a pointer to a function (CheckPointerCall); the
        initializer of a variable, for a format that names it."""
        if init is not None and (self.strict or self.diag_pragmas):
            self.format_inits[node] = init
        places = self.format_attributes(groups)
        if places:
            self.object_formats[node] = places

    def note_library_format(self, name, new, previous, static):
        """At the first declaration of a function: is it the library function Clang knows by that name — of the
        type of its builtin, and not `static` (Sema::AddKnownFunctionAttributes: the builtin's ``format``)?  With
        another type (`void printf(const char *, ...);`, a `FILE` that is not declared) it is a function like any
        other."""
        if name not in self._FORMATS or not (self.strict or self.diag_pragmas) or (
                previous is not None and not self.nodes[previous].get("implicit")):
            return
        from .c_types import quals_of   # (c_types imports the mixins)
        expected = None if static or name in ("fprintf", "fscanf") and self.file_type() is None else self.library_declared_type(name)
        if expected is not None and new is not None and expected[1] is not None and new[0] == "f" \
                and quals_of(new[1]):
            expected = None             # (`int const printf(…)`: another function type)
        self.library_formats[name] = expected is not None and not (
            new is not None and (new[0] != "f" or self.redeclared_function_compatible(expected, new) is False))

    def called_formats(self, callee):
        """The formats of the function a call names (`f`, `(&f)`, an object or a member with the attribute)."""
        if callee.get("type") == "UnaryExpression" and callee.get("operator") == "&":
            callee = callee["operand"]
        if callee.get("type") == "MemberExpression":
            try:
                if callee["operator"] == "->":
                    base = self.value_ft(callee["base"])
                    record = base[1] if self.is_pointer(base) else None
                else:
                    record = self.expr_ft(callee["base"])
                field = self.find_field(record[1], callee["member"]) if self.is_record(record) else None
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                return ()
            return self.object_formats.get(field, ())
        if callee.get("type") != "Identifier":
            return ()
        name = callee["name"]
        node = self.lookup(name)
        if node is None:
            if name in self._CHECKED_FORMATS:
                return (self._CHECKED_FORMATS[name],)
            known = self._FORMATS.get(name[10:]) if name.startswith("__builtin_") else None
            return (known,) if known else ()
        if self.nodes[node]["kind"] != M_FUNC:
            return self.object_formats.get(node, ())
        written = self.formats.get(name, [])
        if self.library_formats.get(name):
            known = self._FORMATS[name]
            return [known] + [place for place in written if place != known]
        if name == "asprintf" and not written:          # (known by its name alone)
            return (("printf", 1, 2),)
        return written

    constant_evaluated = False      # (in an array bound: Sema's ExpressionEvaluationContext::ConstantEvaluated)

    def check_format_pointers(self, e):
        """Sema::CheckFormatArguments, NoMatchPedantic of ArgType::CPointerTy: the argument of a `%p` is a pointer,
        but no `void *` (scanf: a pointer to a pointer, but no `void **`) — at the argument."""
        if not self.check_on or not (self.strict or self.diag_pragmas) or self.names_unresolved(e) \
                or self.constant_evaluated:
            return                      # (a typo in it: a dependent call, not checked; an array bound: isConstantEvaluated)
        arguments = e.get("arguments") or []
        for family, form, first in self.called_formats(e["callee"]):
            if form < len(arguments):
                self.format_literals(arguments[form], 0, lambda parts, offset, size: self.check_format_pointer(
                    e, family, parts, offset, size, arguments, first))

    def stripped_format(self, e, casts=True):
        """Expr::IgnoreParenCasts, `__extension__`, a `_Generic` and a `__builtin_choose_expr` included."""
        for _ in range(100):
            kind = e.get("type")
            if kind == "CastExpression" and casts or kind == "UnaryExpression" and e.get("operator") == "__extension__":
                e = e["operand"]
            elif kind == "GenericSelection":
                selected = self.generic_selected(e)
                if selected is None:
                    return e
                e = e["associations"][selected]["expression"]
            elif kind == "CallExpression" and isinstance(e.get("callee"), dict) and \
                    e["callee"].get("name") == "__builtin_choose_expr" and len(e.get("arguments") or ()) == 3:
                chosen = self.constant(e["arguments"][0])
                if not isinstance(chosen, int):
                    return e
                e = e["arguments"][1 if chosen else 2]
            else:
                return e
        return e

    def format_literals(self, e, offset, check, depth=0):
        """checkFormatStringExpr: ``check(parts, offset, size)`` for each string literal the format ``e`` may be —
        through casts, a conditional (the arm its constant condition takes, else both), an integer constant added
        or subtracted, `&"…"[n]`, a constant array or `const char *const` with an initializer, a ``format_arg``
        function's argument.  False: not a literal (then the other arm of a conditional is not looked at)."""
        if depth > 50:
            return False
        e = self.stripped_format(e)
        kind = e.get("type")
        from .c_types import quals_of   # (c_types imports the mixins)
        if kind == "StringLiteral":
            check(e["parts"], offset, None)
            return True
        if self.null_constant(e) is True:
            return True
        if kind == "ConditionalExpression":
            found, effects = self.evaluator.fold(e["test"])
            truth = None if effects or found is None else bool(
                found.truth() if hasattr(found, "truth") else getattr(found, "value", found))
            first = e["consequent"] if e.get("consequent") is not None else e["test"]
            left = True
            if truth is not False:
                left = self.format_literals(first, offset, check, depth + 1)
                if not left or truth is True:
                    return left
            return self.format_literals(e["alternate"], offset, check, depth + 1) and left
        if kind == "BinaryExpression" and e["operator"] in ("+", "-"):
            left, right = self.evaluator.fold_int(e["left"]), self.evaluator.fold_int(e["right"])
            if (left is None) == (right is None) or (right is None and e["operator"] == "-"):
                return False
            if right is None:
                return self.format_literals(e["right"], offset + left, check, depth + 1)
            return self.format_literals(e["left"], offset + (right if e["operator"] == "+" else -right), check,
                                        depth + 1)
        if kind == "UnaryExpression" and e.get("operator") == "&" \
                and e["operand"].get("type") == "SubscriptExpression" and not self.wrapped(e["operand"]):
            index = self.evaluator.fold_int(e["operand"]["index"])
            return index is not None and self.format_literals(e["operand"]["base"], offset + index, check, depth + 1)
        if kind == "CallExpression" and e["callee"].get("type") == "Identifier":
            results = [self.format_literals(e["arguments"][index], offset, check, depth + 1)
                       for index in self.format_args.get(e["callee"]["name"], ())
                       if index < len(e.get("arguments") or ())]
            return bool(results) and results[0]
        if kind == "Identifier":
            node = self.lookup(e["name"])
            init = self.format_inits.get(node) if node is not None else None
            t = self.expr_ft(e) if init is not None else None
            if t is None or not (t[0] == "a" or t[0] == "p" and "const" in quals_of(t)) or t[1] is None \
                    or "const" not in quals_of(t[1]):
                return False
            if init.get("type") == "InitializerList" and len(init.get("elements") or ()) == 1 \
                    and init["elements"][0].get("type") == "StringLiteral":
                init = init["elements"][0]
            if t[0] == "a" and init.get("type") == "StringLiteral":
                size = t[2] if len(t) > 2 and isinstance(t[2], int) else None
                check(init["parts"], offset, size)
                return True
            return self.format_literals(init, offset, check, depth + 1)
        return False

    _INTEGERS = {**dict.fromkeys("di", "int"), **dict.fromkeys("uoxX", "unsigned int")}
    _MODIFIER = r"(?P<length>hh|h|ll|l|j|z|t|L|q|w|I64|I32|I)?"
    _PRINTF = re.compile(r"%(?:(?P<position>\d+)\$)?(?P<note>\{(?:[^}]*\})?)?[-+ #0']*"
                         r"(?P<width>\*(?P<width_at>\d+\$)?|\d+)?(?:\.(?P<precision>\*(?P<precision_at>\d+\$)?|\d+)?)?"
                         + _MODIFIER + r"(?P<conversion>.)", re.S)
    _SCANF = re.compile(r"%(?:(?P<position>\d+)\$)?(?P<skip>\*)?\d*" + _MODIFIER.replace("(?P<length>", r"(?P<length>m|a(?=[sS\[])|")
                        + r"(?P<conversion>\[\^?\]?[^\]]*\]|.)", re.S)
    _CONSUMING = {"printf": frozenset("abcdefginopsuxABCEFGPSX@"), "scanf": frozenset("abcdefginopsuxACEFGSX[")}

    def check_format_pointer(self, e, family, parts, offset, size, arguments, first):
        """Clang's format parser (OSLogFormatString / PrintfFormatString / ScanfFormatString) on one literal: it
        stops at a specifier that is not complete, whose argument is missing, that mixes `%1$` with plain ones, or
        whose `*` is no int; a conversion it does not know takes no argument."""
        if any(part[:part.index('"')] not in ("", "u8") for part in parts):
            return
        try:
            units = self.evaluator.string_units(parts)
        except (KeyError, ValueError, IndexError):
            return
        text = "".join(chr(unit.value & 0xFF) for unit in units)[:-1]
        if not 0 <= offset <= len(text) or (size is not None and size <= len(text) and "\0" not in text[:size]):
            return
        text = text[offset:].split("\0")[0]
        at, following, positional = 0, 0, None
        count = len(arguments) - first
        while True:
            at = text.find("%", at)
            if at < 0:
                return
            m = (self._PRINTF if family == "printf" else self._SCANF).match(text, at)
            if m is None:
                return                  # (an incomplete specifier)
            groups = m.groupdict()
            position = int(groups["position"]) & 0xFFFFFFFF if groups["position"] else None
            conversion, end = m["conversion"][:1], m.end()
            if family == "printf" and conversion == "[":
                # (ParseObjCFlags: `[tt]` before an `@`; at anything else the format is not read on)
                if not text.startswith("tt]@", end):
                    return
                conversion, end = "@", end + 4
            if position == 0 or groups.get("note") and not groups["note"].endswith("}") \
                    or family == "scanf" and conversion == "[" and len(m["conversion"]) == 1:
                return
            stars = []
            if family == "printf":
                for star in ("width", "precision"):
                    if not (groups[star] or "").startswith("*"):
                        continue
                    if position is not None:
                        if not groups[star + "_at"]:
                            return      # (`%1$*d`: the place of the width is missing)
                        stars.append((int(groups[star + "_at"][:-1]) & 0xFFFFFFFF) - 1)
                        continue
                    stars.append(following)
                    following += 1
                    if groups[star + "_at"]:
                        # (`%*2$d`: only a specifier with a place has one for its `*` — the `2` is the conversion)
                        conversion, end = groups[star + "_at"][:1], m.start(star + "_at") + 1
                        break
            at = end
            consumes = conversion in self._CONSUMING[family] and not groups.get("skip")
            if not consumes and conversion not in "%m":
                continue                # (not a conversion: no argument)
            if consumes:
                if positional is not None and positional != (position is not None):
                    return
                positional = position is not None
            index = position - 1 if position is not None else following
            for star in stars:
                if not 0 <= star < count or not self.format_int(arguments[first + star]):
                    return
            if not consumes:
                continue
            if position is None:
                following += 1
            if not 0 <= index < count:
                return
            argument = arguments[first + index]
            t = self.value_ft(argument)
            if t is None or t[0] != "p" or t[1] is None:
                continue
            if family == "printf" and conversion in self._INTEGERS and not m["length"]:
                # (-Wformat, a warning: only a diagnostic pragma makes it an error)
                self.about(e)           # (once the call is read)
                self.type_reject(self.argument_start(argument, self.op_after(e["callee"], "(")),
                                 f"format specifies type '{self._INTEGERS[conversion]}' but the argument has type "
                                 f"{self.show(t)}", "warning", flag="format")
            if conversion != "p":
                continue
            wanted = "void *"
            if family == "scanf":
                if t[1][0] != "p" or t[1][1] is None:
                    continue
                wanted, pointee = "void **", t[1][1]
            else:
                pointee = t[1]
            if not self.void_t(pointee):
                self.about(e)           # (once the call is read)
                self.type_reject(self.argument_start(argument, self.op_after(e["callee"], "(")),
                                 f"format specifies type '{wanted}' but the argument has type {self.show(t)}",
                                 "pedantic")

    def format_int(self, argument):
        """The argument of a `*`: an `int` or `unsigned int` once promoted (an unknown type counts as one)."""
        t = self.arith_ft(argument)
        if t is None:
            return True
        if not self.is_integer(t):
            return False
        name = self.integer_name((*t[:-1], frozenset()))
        return name is None or name in ("int", "unsigned int", "unsigned") or (self.int_bits(name) or 0) < 32

    def unused_file_scope(self):
        """-Wunused-function / -Wunused-variable / -Wunneeded-internal-declaration at the end of the unit
        (ActOnEndOfTranslationUnit: UnusedFileScopedDecls, in the order of the declarations, only if no error
        occurred before): a `static` function or variable no expression names (audit9 W 7)."""
        if not self.diag_pragmas or not self.check_on:
            return
        found = []
        for node, data in enumerate(self.nodes):
            if not isinstance(data, dict) or data.get("kind") not in (M_FUNC, M_VAR) or not self.linkage_static.get(node):
                continue
            records = data.get("decls") or []
            if not records or data.get("role") not in (None, "global"):
                continue
            if data.get("name") in self.unused_attr_decls:
                continue
            if data["kind"] == M_FUNC:
                offsets = self.record_offsets.get(node) or []
                index = next((i for i, r in enumerate(records) if r.get("is_definition")), len(records) - 1)
                offset = offsets[index] if index < len(offsets) else None
                if offset is None:
                    continue
                if node not in self.referenced:
                    found.append((offset, f"unused function '{data['name']}'", "unused-function"))
                elif node not in self.used:
                    found.append((offset, f"function '{data['name']}' is not needed and will not be emitted",
                                  "unneeded-internal-declaration"))
            else:
                offsets = self.record_offsets.get(node) or []
                offset = offsets[0] if offsets else None
                if offset is None or node in self.referenced:
                    continue
                const = "const" in (data.get("qualifiers") or ()) or "const" in quals_of_text(data.get("type"))
                found.append((offset, f"unused variable '{data['name']}'",
                              "unused-const-variable" if const else "unused-variable"))
        for offset, message, flag in sorted(found):
            self.about(None)
            self.type_reject(offset, message, "warning", flag=flag)

    def unused_parameters(self, fn):
        """-Wunused-parameter (ActOnFinishFunctionBody, after the scope's variables): a named parameter no
        expression names, without `__attribute__((unused))`."""
        for var in fn.params:
            data = self.nodes[var]
            name = data.get("name")
            if not name or var in self.referenced or self.param_unused.get(var):
                continue
            offset = self.param_offsets.get(var)
            if offset is not None:
                self.type_reject(offset, f"unused parameter '{name}'", "warning")

    def missing_prototype_message(self, node, name, definition):
        """-Wmissing-prototypes (Sema::ShouldWarnIfMissingPrototype at the start of a definition): a function with
        external linkage, not inline, not `main`, none of whose earlier declarations has a prototype and that is
        not a library function Clang declares itself (an error only under a diagnostic pragma; audit9 W 7)."""
        if not self.check_on or not self.diag_pragmas or name is None:
            return None
        data = self.nodes[node]
        if data.get("storage") == "static" or data.get("inline") or name == "main":
            return None
        if any(not d["type"].endswith("()") for d in data["decls"][:-1]):
            return None
        if self.builtin_name_class(name) == "library":
            return None
        return self.name_offset(definition["declarator"]), f"no previous prototype for function '{name}'"

    def analysis_warnings(self, flow, body, falls_off):
        """After the body of a function: the deferred warnings of its reachable statements, then the end of a
        non-void function.  ``falls_off``: the cfg preds that flow out of the body into Exit."""
        fn = flow.fn
        late = getattr(fn, "late_diags", None)
        if not self.check_on or not self.diag_pragmas:
            return
        self.unused_parameters(fn)
        missing = getattr(fn, "missing_prototype", None)
        if missing is not None:
            self.type_reject(missing[0], missing[1], "warning")
        reachable = None
        if late:
            reachable = flow.reachable(skips=True)
            for offset, message in late:
                if self.statement_reachable(fn, offset, reachable):
                    self.reject(offset, message, forced=True)
        self.check_falloff(flow, body, falls_off, reachable)

    def statement_reachable(self, fn, offset, reachable):
        """Is the innermost statement around ``offset`` reached from Entry?  (Unknown: yes.)"""
        best = None
        for key, node in fn.stmt_map.items():
            span = self.positions.get(key)
            if span is None or not (span[0] <= offset < span[1]):
                continue
            if best is None or span[1] - span[0] < best[0]:
                best = (span[1] - span[0], node)
        if best is None:
            return True
        nodes = best[1] if isinstance(best[1], list) else [best[1]]
        nodes = [n for n in nodes if n is not None]
        return not nodes or any(n in reachable for n in nodes)

    def check_falloff(self, flow, body, falls_off, reachable):
        """Clang's CheckFallThroughForBody: "non-void function does not return a value [in all control paths]"
        at the closing brace of a non-void function whose end is reachable.  `main` is exempt (C99 5.1.2.2.3)."""
        fn = flow.fn
        if fn.name == "main":
            return
        fct = self.resolve(self.ctype.get(fn.node))
        if fct is None or fct[1][:1] != ("func",):
            return
        returned = self.resolve((fct[0], fct[1][1:]))
        if returned is None or (returned[0] == "void" and not returned[1]):
            return
        if self.nodes[fn.node].get("noreturn"):
            return
        if reachable is None:
            reachable = flow.reachable(skips=True)
        if not any(source in reachable for source, _ in falls_off if source >= 0):
            return
        from . import model as M
        live_return = any(branch == M.RETURN and source in reachable for source, _node, branch in flow.branches)
        span = self.positions.get(id(body))
        if span is None:
            return
        message = "non-void function does not return a value" + (" in all control paths" if live_return else "")
        if self.diag_override(span[1] - 1, message) == "error":
            self.reject(span[1] - 1, message, forced=True)
