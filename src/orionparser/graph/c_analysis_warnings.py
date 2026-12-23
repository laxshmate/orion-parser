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

    # -- -Wformat-pedantic (spec 12.22.17): the one format diagnostic that is an Extension, so an error under
    # -pedantic-errors: `%p` with a pointer to something else than void -------------------------------------------
    _FORMATS = {"printf": (0, 1), "fprintf": (1, 2), "sprintf": (1, 2), "snprintf": (2, 3),
                "__builtin_printf": (0, 1), "__builtin_fprintf": (1, 2), "__builtin_sprintf": (1, 2),
                "__builtin_snprintf": (2, 3), "__builtin___printf_chk": (1, 2), "__builtin___fprintf_chk": (2, 3),
                "__builtin___sprintf_chk": (3, 4), "__builtin___snprintf_chk": (4, 5)}
    _CONVERSION = re.compile(r"%(?:%|(?:(\d+)\$)?[-+ #0']*(\*(?:\d+\$)?|\d+)?(?:\.(\*(?:\d+\$)?|-?\d*))?"
                             r"(?:hh|h|ll|l|q|j|z|t|L)?([A-Za-z]))")

    def note_format(self, groups, name):
        """`__attribute__((format(printf, m, n)))` on a function: (format, first argument) from 0, by name."""
        if not self.strict and not self.diag_pragmas:
            return
        try:
            attributes = self.attributes_of(groups)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return
        for a in attributes:
            if isinstance(a, dict) and a.get("name") == "format" and len(a.get("args") or ()) == 3:
                kind, form, first = (self.source[x:y].strip().strip("_") for x, y in a["args"])
                if kind in ("printf", "gnu_printf") and form.isdigit() and first.isdigit() and int(first):
                    self.formats[name] = (int(form) - 1, int(first) - 1)

    def check_format_pointers(self, e):
        """Sema::CheckFormatArguments, NoMatchPedantic of ArgType::CPointerTy: the argument of a `%p` is a pointer,
        but no `void *` — at the argument.  (The format is a string literal of the call.)"""
        if not self.check_on or not (self.strict or self.diag_pragmas):
            return
        callee = e["callee"]
        node = self.called_function(callee)
        if node is not None:
            name = self.nodes[node].get("name")
            place = self.formats.get(name) or (
                self._FORMATS.get(name) if self.nodes[node].get("storage") != "static" else None)
        else:
            place = self._FORMATS.get(callee.get("name")) if str(callee.get("name")).startswith("__builtin_") else None
        arguments = e.get("arguments") or []
        if place is None or len(arguments) <= place[0]:
            return
        formats = [arguments[place[0]]]
        while formats:
            form = formats.pop(0)
            if form.get("type") == "ConditionalExpression" and form.get("consequent") is not None:
                formats[:0] = [form["consequent"], form["alternate"]]
            elif form.get("type") == "StringLiteral" and self.check_format_pointer(e, form, place, arguments):
                return

    def check_format_pointer(self, e, form, place, arguments):
        try:
            units = self.evaluator.string_units(form["parts"])
        except (KeyError, ValueError, IndexError):
            return False
        text = "".join(chr(unit.value & 0xFF) for unit in units).split("\0")[0]
        following = place[1]
        for m in self._CONVERSION.finditer(text):
            if m[4] is None:
                continue
            following += sum(1 for star in (m[2], m[3]) if star == "*")
            at = place[1] + int(m[1]) - 1 if m[1] else following
            if not m[1]:
                following += 1
            if m[4] != "p" or not 0 <= at < len(arguments):
                continue
            t = self.value_ft(arguments[at])
            if t is not None and t[0] == "p" and t[1] is not None and not self.void_t(t[1]):
                self.about(arguments[at])
                self.type_reject(self.argument_start(arguments[at], self.op_after(e["callee"], "(")),
                                 f"format specifies type 'void *' but the argument has type {self.show(t)}",
                                 "pedantic")
                return True
        return False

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
