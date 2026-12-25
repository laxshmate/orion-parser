"""Break the JavaScript graph builder on purpose and check that a check notices (spec §15.1).

    python tools/conformance/check_js_mutations.py [--mutation NAME …] [--stage j2|j3] [--all] [--list] [--jobs N]
                                                   [--state OUT.jsonl]

The mechanism of check_py_mutations.py: a mutation is an in-memory patch (``apply``) that js_mutation_hook/
sitecustomize.py puts in at interpreter start (ORION_JS_MUTATION); no source file is touched.  A check detects a
mutation when it ends with a failure AND the patched code ran in it.  The mutations of names (stage J2) are looked for
by the checks on the cases of tests/conformance/js_scope_cases: ``names`` (check_js_names.py: V8's bytecode and
eslint-scope) and ``scopes`` (check_js_scopes.py: V8 running the case); those of the other nodes, the lists and
``analyze`` (stage J3) by the checks on tests/conformance/js_graph_cases: ``graph`` (check_js_graph.py: acorn's tree)
and ``lists`` (check_js_lists.py: the command line against acorn's tree).  Without a mutation all must pass.  Exit
code 1 when a mutation is not detected (or could not be applied).  --state: the answers are kept and not asked again.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PY = sys.executable
CHECKS = {"j2": ("names", "scopes"), "j3": ("graph", "lists")}

MUTATIONS = {
    "next_binding": "a use is bound to the next binding of its name further out",
    "last_binding": "a use is bound to the outermost binding of its name",
    "body_never_separate": "the body of a function with defaults has no scope of its own",
    "body_always_separate": "every function body has a scope of its own",
    "var_in_block": "var is not hoisted: it stays in its block",
    "block_function_hoisted": "a function in a block is declared in the function",
    "no_annexb": "no var for a function in a block",
    "annexb_no_conflicts": "a let around it does not prevent the var",
    "annexb_parameters": "a parameter of the name does not prevent the var",
    "annexb_all_kinds": "async functions and generators in blocks get a var too",
    "annexb_strict": "functions in blocks of strict code get a var too",
    "annexb_catch": "a plain catch parameter prevents the var",
    "if_function_in_scope": "the function of an if without a block is declared outside it",
    "catch_in_function": "the catch parameter belongs to the function",
    "catch_var_to_var": "catch (e) { var e = 1 } writes to the var",
    "for_let_outside": "the let of a for head belongs to the scope around",
    "switch_case_scopes": "every case has a scope of its own",
    "switch_discriminant": "the discriminant is inside the switch's scope",
    "class_name_outer_only": "the class body does not have the class's name of its own",
    "heritage_outside": "extends is resolved outside the class's scope",
    "fn_name_outside": "the name of a function expression is declared around it",
    "fn_name_missing": "the name of a function expression is not declared",
    "arrow_arguments": "an arrow has arguments of its own",
    "no_arguments": "no function has arguments",
    "params_reversed": "parameters are initialized right to left",
    "private_outermost": "a private name is bound to the outermost class that has it",
    "private_heritage": "extends sees the class's own private names",
    "eval_ignored": "a direct eval changes nothing",
    "eval_strict_counts": "a strict eval adds bindings like a sloppy one",
    "eval_optional_direct": "eval?.() is a direct eval",
    "eval_block": "eval adds bindings to the block it is in",
    "with_ignored": "with hides nothing",
    "with_object_inside": "the object of a with is inside its scope",
    "tdz_never": "no maybe_tdz",
    "tdz_always": "maybe_tdz at every use of a let / const / class",
    "tdz_straight_only": "a use in another function is never maybe_tdz",
    "tdz_switch": "a switch is straight-line code",
    "tdz_declarator_start": "a let is initialized before its initializer",
    "tdz_import": "an import is always initialized",
    "implicit_everywhere": "an undeclared name that is written is a var of the function",
    "implicit_compound": "q += 1 makes a global too",
    "implicit_never": "q = 1 makes no global",
    "strict_missed": "'use strict' is not seen",
    "this_of_arrow": "an arrow has a this of its own",
    "this_computed_key": "a computed key's this is the class's",
    "this_field_outside": "a field's initializer has the this around the class",
    "static_block_outside": "the var of a static block belongs to the function around",
    "drop_shorthand": "the use in { a } is dropped",
    "drop_default": "default values in patterns are not walked",
    "drop_export": "the names of an export list are dropped",
    "label_is_name": "a label is a use",
    "delete_is_read": "delete x is a read",
    "utf16_columns": "columns in UTF-16 units",
    "line_separators": "U+2028 / U+2029 do not end a line",
    "paren_target_named": "(f) = function () {} names the function",
    "proto_named": "{ __proto__: function () {} } names the function",
    "script_let_global": "a script's let is a property of the global object",
    "const_mutable": "every binding is mutable",
    "never_captured": "captured is never set",
    "captured_always": "every binding is captured",
    "per_iteration_never": "no loop variable is per iteration",
    "per_iteration_const": "for (const …;;) is per iteration too",
    "aliased_never": "arguments is never linked to the parameters",
    "written_by_eval_never": "what an eval can write to is not marked",
    "default_export_lost": "export default makes no binding",
    "indirect_calls_only": "(0, eval)(…) and const e = eval leave no mark",
    "indirect_member": "globalThis.eval(…) leaves no mark",
    "eval_spares_arguments": "a direct eval cannot write to arguments",
    "eval_marks_hidden": "a direct eval marks the bindings that inner ones hide",
    "alias_not_var": "var arguments is not linked to the parameters",
    "alias_not_wrapper": "arguments of a CommonJS file is not linked to its parameters",
    "inherited_unknown": "hasOwnProperty is an undeclared name",
    "first_of_two_parameters": "function (a, a) {}: a is the first one",
    "wrapper_annexb": "{ function require() {} } is a var of a CommonJS file too",
    "compound_is_write": "a += 1 only writes",
    "for_of_target_read": "for (a of b) reads a",
}


# the nodes of stage J3, the lists and ``analyze``
MUTATIONS_J3 = {
    "new_dropped": "new C() makes no Call",
    "new_is_call": "call_kind of new C() is call",
    "super_is_call": "call_kind of super() is call",
    "tagged_is_call": "call_kind of a tagged template is call",
    "import_is_call": "call_kind of import() is call",
    "optional_lost": "f?.() is not optional",
    "conditional_never": "no Call is conditional",
    "conditional_logical": "the right side of && is not conditional",
    "conditional_ternary": "the branches of ?: are not conditional",
    "conditional_chain_rest": "only the element with ?. can be skipped, not the ones behind it",
    "conditional_chain_all": "what stands before the ?. can be skipped too",
    "conditional_default": "a default value is always evaluated",
    "conditional_in_function": "what a function does is conditional when making it is",
    "conditional_use_lost": "a Use does not say that it is conditional",
    "callee_optional": "the callee of a?.b() is spelled a.b",
    "callee_computed": "the callee of a[b]() is spelled like a name",
    "callee_kept_apart": "the callee of (a?.b)() is not spelled",
    "import_name_dropped": "the last name of an import is dropped",
    "import_swapped": "the names of an import are the other way round",
    "import_default_star": "import d is a namespace",
    "require_shadowed": "a parameter named require is Node's",
    "require_replaced": "a require the file replaced is Node's",
    "require_everywhere": "scripts and modules have a require too",
    "require_not_string": "require(k) imports the module k",
    "require_names": "what a declaration takes from require() is lost",
    "dynamic_import_lost": "import() makes no Import",
    "export_swapped": "the names of an export are the other way round",
    "export_declarators": "only the first variable of a declaration is exported",
    "export_default_name": "export default function f is *default*",
    "cjs_alias_ignored": "exports = module.exports = … replaces exports",
    "cjs_replaced_ignored": "exports = {} replaces nothing",
    "cjs_object_whole": "module.exports = { a } exports no a",
    "cjs_define_ignored": "Object.defineProperty(exports, …) exports nothing",
    "position_shifted": "a Jump starts one character late",
    "end_shifted": "a Num ends one character late",
    "statement_range_lost": "a declaration does not know its statement",
    "elif_lost": "else if is not marked",
    "case_outside_block": "the cases of a switch hang on the switch",
    "finally_dropped": "a finally makes no Sel",
    "catch_without_parameter": "catch without a parameter makes no Sel",
    "template_text_dropped": "the texts of a template make no Str",
    "template_empty_text": "the empty texts of a template make a Str",
    "tag_has_template": "a tag gets one Ope(Template) instead of its parts",
    "holes_lost": "[, a] does not say where it has holes",
    "bigint_is_number": "10n is a number",
    "null_dropped": "null makes no Num",
    "regex_flags": "the flags of a regular expression are lost",
    "member_access": "a member is always read",
    "member_private": "o.#x is no private member",
    "partial_base_lost": "a.b = 1 does not mark a",
    "logical_assign": "a ||= b is an AugAssign",
    "update_prefix": "a++ and ++a are the same",
    "for_await": "for await is for-of",
    "yield_star": "yield* is yield",
    "jump_label": "break out loses its label",
    "directive_expression": "a directive is an expression",
    "empty_dropped": "an empty statement makes no node",
    "declare_lost": "let x; makes no node",
    "sides_swapped": "the left side of a binary operator is its right",
    "arguments_reversed": "arguments are walked from the last to the first",
    "field_without_value": "a field without a value makes no node",
    "method_static": "static methods are not marked",
    "accessor_kind": "a setter is a getter",
    "arrow_kind": "an arrow is a function expression",
    "exit_missing": "an arrow has no exceptional exit",
    "parent_skipped": "what stands below a Chain hangs on the node around it",
    "text_untrimmed": "the text of a node is cut one character early",
    "doc_any_distance": "a comment before other code is the doc",
    "doc_plain_comment": "/* … */ is a doc",
    "doc_last_line": "the last line of the comment is the doc",
    "unstable_ids": "the numbers of the IDs depend on what was built before",
    "closure_lost": "the ref edges do not say that they leave the function",
    "bind_init_lost": "a declaration with a value does not say so",
    "bind_hoisted_lost": "a function declaration is not hoisted",
    "bind_second_lost": "the second declaration of a var has no edge",
    "bind_from_function": "a variable's bind edge starts at the function",
    "super_binds_file": "super belongs to the file",
    "import_meta_binds_function": "import.meta belongs to the first function",
    "uses_this_lost": "uses_this is never set",
    "uses_arguments_lost": "uses_arguments is never set",
    "direct_eval_lost": "has_direct_eval is never set",
    "depth_flat": "every Block has depth 1",
    "strict_flipped": "a function's strict is the wrong way round",
    "simple_params_always": "every parameter list is simple",
    "async_lost": "async functions are not marked",
    "imported_local": "an imported Var has the local name as imported",
    "member_field": "every private name is a field",
    "param_index_zero": "every parameter is the first one",
    "private_target_read": "[o.#x] = [1] reads o.#x",
    "list_no_arrows": "list: arrows are left out",
    "list_caller_class": "list: a call in a class body is the class's",
    "list_function_globals": "list: a var that is a function too is a global",
    "list_import_empty": "list: import \"m\" has no row",
    "list_origin": "list: node:fs is external",
    "list_methods": "list: static methods are not counted",
    "list_exports_first": "list: only the first name of an export",
    "list_optional": "list: the optional column is the conditional one",
    "analyze_expression_callee": "analyze: calls of expressions are calls of \"\"",
    "analyze_lines": "analyze: the lines of the symbols are 0-based",
}


def _wrap(owner, name, make):
    setattr(owner, name, make(getattr(owner, name)))


def _handler(cls, method, function):
    """Replace a method and its entries in the dispatch table."""
    old = getattr(cls, method)
    setattr(cls, method, function)
    counted = lambda *a, **k: getattr(cls, method)(*a, **k)  # noqa: E731 - the hook wraps the class's attribute
    for key, value in list(cls.handlers.items()):
        if value is old:
            cls.handlers[key] = counted
    return old


def apply(name):
    from orionparser.graph import js_builder as B
    from orionparser.graph import js_model as J
    C = B._Builder

    if name in MUTATIONS_J3:
        return apply_j3(name, B, J, C)
    if name not in MUTATIONS:
        raise SystemExit(f"unknown mutation {name}")

    if name in ("next_binding", "last_binding"):
        original = C.lookup

        def lookup(self, wanted, scope):
            found = original(self, wanted, scope)
            var = found[0]
            while var is not None and var.scope.parent is not None:
                further = original(self, wanted, var.scope.parent)[0]
                if further is None:
                    break
                found, var = (further, found[1]), further
                if name == "next_binding":
                    break
            return found
        C.lookup = lookup
    elif name == "body_never_separate":
        B._pattern_has_expression = lambda pattern: False
    elif name == "body_always_separate":
        original = C.function_body
        C.function_body = lambda self, body, inner, separate: original(self, body, inner, True)
    elif name == "var_in_block":
        original = C.block

        def block(self, span, ctx, role="body", scope_kind=None, **attrs):
            out = original(self, span, ctx, role, scope_kind, **attrs)
            if scope_kind == J.S_BLOCK:
                out.scope.var_scope = out.scope
            return out
        C.block = block
    elif name == "block_function_hoisted":
        original = C.on_function_declaration
        _handler(C, "on_function_declaration", lambda self, node, ctx, what: original(
            self, node, ctx.but(scope=ctx.scope.var_scope), what))
    elif name == "no_annexb":
        C.annex_b = lambda self: None
    elif name == "annexb_no_conflicts":
        original = C.annexb_conflict
        C.annexb_conflict = staticmethod(lambda wanted, block, target: (
            wanted in target.vars and target.vars[wanted].kind == J.D_PARAM))
    elif name == "annexb_parameters":
        original = C.annexb_conflict

        def annexb_conflict(wanted, block, target):
            var = target.vars.get(wanted) or (target.params is not None and target.params.vars.get(wanted)) or None
            return False if var is not None and var.kind == J.D_PARAM else original(wanted, block, target)
        C.annexb_conflict = staticmethod(annexb_conflict)
    elif name in ("annexb_all_kinds", "annexb_strict"):
        original = C.on_function_declaration

        def on_function_declaration(self, node, ctx, what):
            before = len(self.annexb)
            original(self, node, ctx, what)
            if node["id"] is None or len(self.annexb) > before or ctx.scope.var_scope is ctx.scope:
                return
            if (ctx.strict and self.goal != J.MODULE) == (name == "annexb_strict"):
                var = ctx.scope.vars[node["id"]["name"]]
                self.annexb.append((node["id"]["name"], ctx.scope, var, node["id"]["range"], var.sites[-1][1]))
        _handler(C, "on_function_declaration", on_function_declaration)
    elif name == "annexb_catch":
        original = C.annex_b

        def annex_b(self):
            for scope in self.scopes:
                for var in scope.vars.values():
                    var.simple_catch = False
            original(self)
        C.annex_b = annex_b
    elif name == "if_function_in_scope":
        original = C.on_function_declaration
        _handler(C, "on_function_declaration", lambda self, node, ctx, what: original(
            self, node, ctx, None if what == "if" else what))
    elif name in ("catch_in_function", "for_let_outside", "switch_case_scopes"):
        original = C.block
        kind = {"catch_in_function": J.S_CATCH, "for_let_outside": J.S_FOR, "switch_case_scopes": J.S_SWITCH}[name]

        def block(self, span, ctx, role="body", scope_kind=None, **attrs):
            out = original(self, span, ctx, role, scope_kind, **attrs)
            if scope_kind == kind and name != "switch_case_scopes":
                return out.but(scope=ctx.scope.var_scope if kind == J.S_CATCH else ctx.scope)
            return out
        C.block = block
        if name == "switch_case_scopes":
            case = C.on_case
            _handler(C, "on_case", lambda self, node, ctx, _: case(
                self, node, original(self, node["range"], ctx, "body", J.S_BLOCK), _))
    elif name == "catch_var_to_var":
        original = C.resolve_uses

        def resolve_uses(self):
            self.sites_dynamic = [s for s in self.sites_dynamic if self.lookup(s[1], s[2])[1]]
            original(self)
        C.resolve_uses = resolve_uses
    elif name == "switch_discriminant":
        def on_switch(self, node, ctx, _):
            inner = self.block(node["range"], ctx, scope_kind=J.S_SWITCH)
            self.stack.extend((case, inner, None) for case in reversed(node["cases"]))
            self.push(node["discriminant"], inner)
        _handler(C, "on_switch", on_switch)
    elif name in ("class_name_outer_only", "fn_name_missing", "fn_name_outside"):
        original = C.declare
        kind = J.D_CLASS_NAME if name == "class_name_outer_only" else J.D_FN_NAME

        def declare(self, scope, wanted, what, span=None, site=None, **rest):
            if what == kind:
                if name == "fn_name_outside":
                    return original(self, scope.parent, wanted, what, span, site, **rest)
                scope = B.Scope("lost", scope.node, None, scope.func, "lost", True)
            return original(self, scope, wanted, what, span, site, **rest)
        C.declare = declare
    elif name in ("heritage_outside", "private_heritage"):
        original = C.on_class

        def on_class(self, node, ctx, what):
            original(self, node, ctx, what)
            if node["superClass"] is not None:
                item, inner, _ = self.stack.pop()
                changed = inner.but(scope=ctx.scope) if name == "heritage_outside" else inner.but(privates=inner.scope)
                self.stack.append((item, changed, None))
        _handler(C, "on_class", on_class)
    elif name in ("arrow_arguments", "no_arguments"):
        original = C.function

        def function(self, node, ctx, *args, **kwargs):
            func = original(self, node, ctx, *args, **kwargs)
            func.scope.own_arguments = name == "arrow_arguments"
            return func
        C.function = function
    elif name == "params_reversed":
        original = C.on_param

        def on_param(self, item, ctx, _):
            original(self, item, ctx, _)
            if item["number"]:
                self.stack[-1][1].target.init_end = 0
        _handler(C, "on_param", on_param)
    elif name == "private_outermost":
        original = C.resolve_uses

        def resolve_uses(self):
            changed = []
            for node, wanted, scope, access, func in self.private_uses:
                best, outer = scope, scope
                while outer is not None:
                    if outer.kind == "class" and wanted in outer.vars:
                        best = outer
                    outer = outer.parent
                changed.append((node, wanted, best, access, func))
            self.private_uses = changed
            original(self)
        C.resolve_uses = resolve_uses
    elif name in ("eval_ignored", "eval_strict_counts", "eval_block"):
        original = C.mark_evals

        def mark_evals(self):
            if name == "eval_ignored":
                self.evals = []
            elif name == "eval_strict_counts":
                self.evals = [(scope, False) for scope, _ in self.evals]
            original(self)
            if name == "eval_block":
                for scope, strict in self.evals:
                    scope.var_scope.eval_vars = False
                    scope.eval_vars = not strict and scope.kind == J.S_BLOCK
        C.mark_evals = mark_evals
    elif name == "eval_optional_direct":
        original = C.on_call
        _handler(C, "on_call", lambda self, node, ctx, _: original(self, {**node, "optional": False}, ctx, _))
    elif name == "with_ignored":
        original = C.lookup

        def lookup(self, wanted, scope):
            var, dynamic = original(self, wanted, scope)
            return var, [why for why in dynamic if why != "with"]
        C.lookup = lookup
    elif name == "with_object_inside":
        def on_with(self, node, ctx, _):
            inner = self.block(node["range"], ctx, scope_kind=J.S_WITH)
            self.push(node["body"], inner)
            self.push(node["object"], inner)
        _handler(C, "on_with", on_with)
    elif name.startswith("tdz_"):
        original = C.maybe_tdz

        def maybe_tdz(var, func, position):
            if name == "tdz_never" or name == "tdz_import" and var.kind == J.D_IMPORT:
                return False
            if name == "tdz_always":
                return var.tdz
            if name == "tdz_straight_only" and var.scope.func is not func:
                return False
            if name == "tdz_switch" and var.scope.kind == J.S_SWITCH:
                return var.scope.func is not func or var.init_end >= position
            if name == "tdz_declarator_start" and var.kind in (J.D_LET, J.D_CONST) and var.sites:
                return var.tdz and (var.scope.func is not func or var.scope.kind == J.S_SWITCH
                                    or var.sites[0][0][1] >= position)
            return original(var, func, position)
        C.maybe_tdz = staticmethod(maybe_tdz)
    elif name == "implicit_everywhere":
        original = C.resolve_uses

        def resolve_uses(self):
            for node, wanted, scope, access, position, func in self.uses:
                if access == J.A_WRITE and self.lookup(wanted, scope)[0] is None and func.scope.kind == "function":
                    self.declare(func.scope, wanted, J.D_VAR, self.nodes[node]["range"], func.node)
            original(self)
        C.resolve_uses = resolve_uses
    elif name in ("implicit_compound", "implicit_never"):
        original = C.resolve_uses

        def resolve_uses(self):
            for node, wanted, scope, access, position, func in self.uses:
                if access == J.A_READWRITE and name == "implicit_compound" and self.lookup(wanted, scope)[0] is None:
                    var = self.unresolved[wanted] = B._Var(wanted, J.D_IMPLICIT, self.scopes[0])
                    var.sites.append((self.nodes[node]["range"], None, False, False))
            original(self)
            if name == "implicit_never":
                for var in self.unresolved.values():
                    if isinstance(var, B._Var):
                        var.kind = J.D_UNDECLARED
        C.resolve_uses = resolve_uses
    elif name == "strict_missed":
        B._use_strict = lambda statements: False
    elif name == "this_of_arrow":
        original = C.receiver

        def receiver(self, node, ctx, kind, what=None):
            original(self, node, ctx.but(this=ctx.func), kind, what)
        C.receiver = receiver
    elif name == "this_computed_key":
        original = C.receiver

        def receiver(self, node, ctx, kind, what=None):
            original(self, node, ctx, kind, what)
            above = {v: (u, d["role"]) for u, v, d in self.edges if d["layer"] == "ast"}
            at = len(self.nodes) - 1
            while at in above and self.nodes[at]["kind"] not in ("Func", "Type"):
                at, role = above[at]
                if role == J.R_KEY:
                    at = above[at][0] if self.nodes[at]["kind"] == "Ope" else at
                    if self.nodes[at]["kind"] == "Type":
                        self.nodes[-1]["binds_to"] = self.ids[at]
                        break
        C.receiver = receiver
    elif name == "this_field_outside":
        original = C.initializer

        def initializer(self, span, ctx, kind, label, what, static):
            out = original(self, span, ctx, kind, label, what, static)
            return out.but(this=ctx.this) if kind == J.F_FIELD else out
        C.initializer = initializer
    elif name == "static_block_outside":
        original = C.initializer

        def initializer(self, span, ctx, kind, label, what, static):
            out = original(self, span, ctx, kind, label, what, static)
            if kind == J.F_STATIC:
                out.scope.var_scope = ctx.scope.var_scope
            return out
        C.initializer = initializer
    elif name == "drop_shorthand":
        original = C.on_property

        def on_property(self, node, ctx, _):
            if not node["shorthand"]:
                original(self, node, ctx, _)
        _handler(C, "on_property", on_property)
    elif name == "drop_default":
        original = C.on_default

        def on_default(self, node, ctx, _):
            original(self, node, ctx, _)
            del self.stack[-2]          # the value (the target is on top)
        _handler(C, "on_default", on_default)
    elif name == "drop_export":
        original = C.on_export_named

        def on_export_named(self, node, ctx, _):
            if node["declaration"] is not None:
                original(self, node, ctx, _)
        _handler(C, "on_export_named", on_export_named)
    elif name == "label_is_name":
        original = C.on_label

        def on_label(self, node, ctx, _):
            original(self, node, ctx, _)
            self.use(node["label"], ctx, J.A_READ)
        _handler(C, "on_label", on_label)
    elif name == "delete_is_read":
        original = C.use
        C.use = lambda self, node, ctx, access, **attrs: original(
            self, node, ctx, J.A_READ if access == J.A_DEL else access, **attrs)
    elif name in ("utf16_columns", "line_separators"):
        original = B._Map.position

        def position(self, index):
            if name == "line_separators":
                self.starts = [s for s in self.starts if s == 0 or self.source[s - 1] not in "\u2028\u2029"]
            line, col = original(self, index)
            if name == "utf16_columns":
                start = self.starts[line - 1]
                col += sum(1 for c in self.source[start:index] if c > "\uffff")
            return line, col
        B._Map.position = position
    elif name == "paren_target_named":
        C.parenthesized = lambda self, node: False
    elif name == "proto_named":
        original = C.on_property

        def on_property(self, node, ctx, _):
            key = node["key"]
            if not node["computed"] and key.get("name") == "__proto__" and not node["shorthand"]:
                self.push(node["value"], ctx, "__proto__")
            else:
                original(self, node, ctx, _)
        _handler(C, "on_property", on_property)
    elif name in ("script_let_global", "const_mutable", "never_captured", "captured_always", "per_iteration_never",
                  "per_iteration_const", "aliased_never", "written_by_eval_never", "default_export_lost"):
        original = C.make_var

        def make_var(self, var, scope):
            if name == "default_export_lost" and var.kind == J.D_DEFAULT:
                var.sites = []
            original(self, var, scope)
            data = self.nodes[var.node]
            if name == "script_let_global" and "global_object" in data:
                data["global_object"] = True
            elif name == "const_mutable":
                data["mutable"] = True
            elif name == "never_captured":
                data["captured"] = False
            elif name == "captured_always":
                data["captured"] = True
            elif name == "per_iteration_never":
                data.pop("per_iteration", None)
            elif name == "per_iteration_const" and scope.kind == J.S_FOR:
                data["per_iteration"] = True
            elif name == "aliased_never":
                data.pop("aliased_by_arguments", None)
            elif name == "written_by_eval_never":
                data.pop("written_by_eval", None)
        C.make_var = make_var
    elif name == "indirect_calls_only":
        original = C.resolve_uses

        def resolve_uses(self):
            self.direct_evals = {node for node, wanted, *_ in self.uses if wanted == "eval"
                                 and self.nodes[node]["access"] != "call"} | self.direct_evals
            original(self)
        C.resolve_uses = resolve_uses
    elif name in ("indirect_member", "eval_marks_hidden", "eval_spares_arguments"):
        original = C.mark_evals

        def mark_evals(self):
            original(self)
            if name == "indirect_member":
                self.global_evals = []
            for scope, strict in self.evals:
                while scope is not None:
                    scope.eval_writes = scope.eval_writes and name != "eval_spares_arguments"
                    for var in scope.vars.values():
                        if name == "eval_marks_hidden":
                            var.written_by_eval = True
                    scope = scope.parent
        C.mark_evals = mark_evals
    elif name in ("alias_not_var", "alias_not_wrapper"):
        original = C.make_var

        def make_var(self, var, scope):
            original(self, var, scope)
            own = scope.vars.get("arguments")
            if var.kind == J.D_WRAPPER if name == "alias_not_wrapper" else own is not None and own.kind == J.D_VAR:
                self.nodes[var.node].pop("aliased_by_arguments", None)
        C.make_var = make_var
    elif name == "inherited_unknown":
        from orionparser.graph import js_globals
        original = B.builtin_of
        B.builtin_of = lambda wanted: None if wanted in js_globals.INHERITED_NAMES else original(wanted)
    elif name == "first_of_two_parameters":
        original = C.declare

        def declare(self, scope, wanted, kind, span=None, site=None, **rest):
            if kind == J.D_PARAM and wanted in scope.vars:
                rest = {k: v for k, v in rest.items() if k != "param_index"}
            return original(self, scope, wanted, kind, span, site, **rest)
        C.declare = declare
    elif name == "wrapper_annexb":
        original = C.annexb_conflict
        C.annexb_conflict = staticmethod(lambda wanted, block, target: original(wanted, block, target) and not (
            wanted in target.vars and target.vars[wanted].kind == J.D_WRAPPER))
    elif name in ("compound_is_write", "for_of_target_read"):
        original = C.use

        def use(self, node, ctx, access, **attrs):
            if name == "compound_is_write" and access == J.A_READWRITE:
                access = J.A_WRITE
            elif name == "for_of_target_read" and access == J.A_WRITE and ctx.role == J.R_TARGET:
                access = J.A_READ
            return original(self, node, ctx, access, **attrs)
        C.use = use
    else:
        raise SystemExit(f"mutation {name} has no patch")


def apply_j3(name, B, J, C):
    from orionparser.graph import js_analyze as A
    from orionparser.graph import js_lists as L
    from orionparser.graph import model as M

    def attributes(method, kind, change):
        """Change the attributes of the nodes ``method`` (put / add) makes of a kind."""
        original = getattr(C, method)

        def make(self, what, /, *args, **attrs):
            if what == kind:
                change(attrs)
            return original(self, what, *args, **attrs)
        setattr(C, method, make)

    def put(kind, change):
        attributes("put", kind, change)

    def renamed(kind, key, old, new):
        put(kind, lambda attrs: attrs.update({key: new}) if attrs.get(key) == old else None)

    def around(method, make):
        """A handler replaced by make(original)."""
        _handler(C, method, make(getattr(C, method)))

    def dropped(method, when, children=lambda node: []):
        """The node of some constructs is not made; what is in it hangs on the node around."""
        def make(original):
            def handler(self, node, ctx, what):
                if not when(node):
                    return original(self, node, ctx, what)
                self.stack.extend((child, ctx, None) for child in reversed(children(node)))
            return handler
        around(method, make)

    def unconditional(roles, method):
        def make(original):
            def handler(self, node, ctx, what):
                depth = len(self.stack)
                original(self, node, ctx, what)
                self.stack[depth:] = [(n, c.but(conditional=ctx.conditional) if c.role in roles else c, w)
                                      for n, c, w in self.stack[depth:]]
            return handler
        around(method, make)

    def finished(change):
        """Change the finished graph: change(graph)."""
        original = C.graph

        def graph(self):
            g = original(self)
            change(g)
            return g
        C.graph = graph

    def every(when, **values):
        finished(lambda g: [d.update(values) for _, d in g.nodes(data=True) if when(d)])

    def bind_edges(g):
        return [(u, v, k, d) for u, v, k, d in list(g.edges(keys=True, data=True)) if d.get("access") == J.A_BIND]

    # -- attributes of names, functions and their edges
    if name == "closure_lost":
        finished(lambda g: [d.pop("closure", None) for _, _, d in g.edges(data=True)])
    elif name == "bind_init_lost":
        finished(lambda g: [d.update(init=False) for _, _, _, d in bind_edges(g)])
    elif name == "bind_hoisted_lost":
        finished(lambda g: [d.pop("hoisted", None) for _, _, _, d in bind_edges(g)])
    elif name == "bind_second_lost":
        def change(g):
            seen = set()
            for u, v, k, _ in bind_edges(g):
                if v in seen:
                    g.remove_edge(u, v, k)
                seen.add(v)
        finished(change)
    elif name == "bind_from_function":
        def change(g):
            for u, v, k, d in bind_edges(g):
                if g.nodes[u]["kind"] == M.OPE:
                    g.remove_edge(u, v, k)
                    g.add_edge(next(iter(g.nodes)), v, **d)
        finished(change)
    elif name == "super_binds_file":
        finished(lambda g: [d.update(binds_to=next(iter(g.nodes))) for _, d in g.nodes(data=True)
                            if d.get("type") == J.OPE_SUPER])
    elif name == "import_meta_binds_function":
        finished(lambda g: [d.update(binds_to=n) for _, d in g.nodes(data=True) if d.get("name") == "import.meta"
                            and "binds_to" in d for n, f in g.nodes(data=True) if f["kind"] == M.FUNC])
    elif name == "uses_this_lost":
        every(lambda d: d.get("uses_this"), uses_this=False)
    elif name == "uses_arguments_lost":
        every(lambda d: d.get("uses_arguments"), uses_arguments=False)
    elif name == "direct_eval_lost":
        every(lambda d: d.get("has_direct_eval"), has_direct_eval=False)
    elif name == "depth_flat":
        every(lambda d: "depth" in d, depth=1)
    elif name == "strict_flipped":
        finished(lambda g: [d.update(strict=not d["strict"]) for _, d in g.nodes(data=True) if d["kind"] == M.FUNC])
    elif name == "simple_params_always":
        every(lambda d: "simple_params" in d, simple_params=True)
    elif name == "async_lost":
        every(lambda d: d.get("is_async"), is_async=False)
    elif name == "imported_local":
        finished(lambda g: [d.update(imported=d["name"]) for _, d in g.nodes(data=True) if "imported" in d])
    elif name == "member_field":
        every(lambda d: "member" in d, member="field")
    elif name == "param_index_zero":
        every(lambda d: "param_index" in d, param_index=0)
    elif name == "private_target_read":
        original = C.private_use
        C.private_use = lambda self, node, ctx, access: original(
            self, node, ctx, J.A_READ if access == J.A_WRITE else access)
    # -- calls
    elif name == "new_dropped":
        dropped("on_call", lambda n: n["type"] == "NewExpression", lambda n: [n["callee"], *n["arguments"]])
    elif name == "new_is_call":
        renamed(M.CALL, "call_kind", "new", "call")
    elif name == "super_is_call":
        renamed(M.CALL, "call_kind", "super", "call")
    elif name == "tagged_is_call":
        renamed(M.CALL, "call_kind", "tagged", "call")
    elif name == "import_is_call":
        renamed(M.CALL, "call_kind", "import", "call")
    elif name == "optional_lost":
        renamed(M.CALL, "optional", True, False)
    elif name == "conditional_never":
        renamed(M.CALL, "conditional", True, False)
    elif name == "conditional_logical":
        unconditional(("rhs",), "on_logical")
    elif name == "conditional_ternary":
        unconditional(("then", "else"), "on_ternary")
    elif name == "conditional_default":
        unconditional(("rhs",), "on_default")
    elif name in ("conditional_chain_rest", "conditional_chain_all"):
        def make(original):
            def on_chain(self, node, ctx, _):
                before = set(self.short)
                original(self, node, ctx, _)
                self.short.difference_update(self.short - before)
                at = node["expression"]
                while at["type"] in ("MemberExpression", "CallExpression"):
                    if at["optional"] or name == "conditional_chain_all":
                        self.short.add(id(at))
                    at = at["object"] if at["type"] == "MemberExpression" else at["callee"]
            return on_chain
        around("on_chain", make)
    elif name == "conditional_in_function":
        original = C.function

        def function(self, node, ctx, *args, **kwargs):
            depth = len(self.stack)
            func = original(self, node, ctx, *args, **kwargs)
            self.stack[depth:] = [(n, c.but(conditional=ctx.conditional), w) for n, c, w in self.stack[depth:]]
            return func
        C.function = function
    elif name == "conditional_use_lost":
        original = C.use

        def use(self, node, ctx, access, **attrs):
            index = original(self, node, ctx, access, **attrs)
            self.nodes[index].pop("conditional", None)
            return index
        C.use = use
    elif name in ("callee_optional", "callee_computed", "callee_kept_apart"):
        original = B._spelling

        def _spelling(node):
            if name == "callee_kept_apart" and node["type"] == "ChainExpression":
                return J.EXPRESSION
            if name == "callee_computed" and node["type"] == "MemberExpression" and node["computed"]:
                return _spelling(node["object"]) + "[]"
            found = original(node)
            return found.replace("?.", ".") if name == "callee_optional" else found
        B._spelling = _spelling
    # -- imports and exports
    elif name == "import_name_dropped":
        around("on_import", lambda original: lambda self, node, ctx, _: original(
            self, {**node, "specifiers": node["specifiers"][:-1]}, ctx, _))
    elif name in ("import_swapped", "import_default_star"):
        def make(original):
            def on_import(self, node, ctx, _):
                before = len(self.nodes)
                original(self, node, ctx, _)
                names = self.nodes[before]["names"]
                names[:] = [[b, a] if name == "import_swapped" else ["*" if a == "default" else a, b] for a, b in names]
            return on_import
        around("on_import", make)
    elif name == "require_shadowed":
        original, modules = C.lookup, C.modules

        def lookup(self, wanted, scope):
            if getattr(self, "in_modules", False) and wanted == "require":
                return self.scopes[0].vars["require"], []
            return original(self, wanted, scope)
        C.lookup = lookup

        def modules_(self):
            self.in_modules = True
            modules(self)
            self.in_modules = False
        C.modules = modules_
    elif name in ("require_replaced", "cjs_replaced_ignored"):
        original = C.modules

        def modules(self):
            if self.goal == J.COMMONJS:
                wanted = "require" if name == "require_replaced" else "exports"
                self.aliased.update(self.nodes[u]["range"][0] for u, *_ in self.uses if self.nodes[u]["name"] == wanted)
                self.aliased.update(site[0][0] for site in self.scopes[0].vars[wanted].sites)
            original(self)
        C.modules = modules
    elif name == "require_everywhere":
        original = C.on_call

        def on_call(self, node, ctx, _):
            before = len(self.nodes)
            original(self, node, ctx, _)
            if self.goal != J.COMMONJS and self.nodes[before].get("callee") == "require":
                self.module_node(J.IMPORT, before, form="require", module="?", names=[])
        _handler(C, "on_call", on_call)
    elif name == "require_not_string":
        original = C.string_of
        C.string_of = staticmethod(lambda node: node["name"] if node["type"] == "Identifier" else original(node))
    elif name == "require_names":
        C.received = lambda self, node: []
    elif name == "dynamic_import_lost":
        original = C.put

        def put_(self, kind, *args, **attrs):
            if kind == J.IMPORT and attrs["form"] == J.I_DYNAMIC:
                return None
            return original(self, kind, *args, **attrs)
        C.put = put_
    elif name == "export_swapped":
        put(J.EXPORT, lambda attrs: attrs.update(names=[[b, a] for a, b in attrs["names"]]))
    elif name == "export_declarators":
        original = C.declared_names
        C.declared_names = staticmethod(lambda declaration: original(declaration)[:1])
    elif name == "export_default_name":
        put(J.EXPORT, lambda attrs: attrs["form"] == J.E_DEFAULT and attrs.update(names=[["*default*", "default"]]))
    elif name == "cjs_alias_ignored":
        original = C.modules

        def modules(self):
            self.aliased = set()
            original(self)
        C.modules = modules
    elif name == "cjs_object_whole":
        C.given = lambda self, value: [[None, J.WHOLE]]
    elif name == "cjs_define_ignored":
        original = C.modules

        def modules(self):
            self.cjs_defines = []
            original(self)
        C.modules = modules
    # -- positions and statements
    elif name in ("position_shifted", "end_shifted"):
        original = C.add

        def add(self, kind, node_id, span, **attrs):
            if name == "position_shifted" and kind == M.JUMP:
                span = (span[0] + 1, span[1])
            elif name == "end_shifted" and kind == M.NUM and span[1] < self.map.length16:
                span = (span[0], span[1] + 1)
            return original(self, kind, node_id, span, **attrs)
        C.add = add
    elif name == "statement_range_lost":
        around("on_declarator", lambda original: lambda self, item, ctx, _: original(self, item, ctx.but(stmt=None), _))
    elif name == "elif_lost":
        put(M.SEL, lambda attrs: attrs.update(is_elif=False) if "is_elif" in attrs else None)
    elif name == "case_outside_block":
        def make(original):
            def on_switch(self, node, ctx, _):
                before = len(self.nodes)
                original(self, node, ctx, _)
                self.stack[:] = [(n, c.but(parent=before) if n["type"] == "SwitchCase" and n in node["cases"] else c, w)
                                 for n, c, w in self.stack]
            return on_switch
        around("on_switch", make)
    elif name == "finally_dropped":
        around("on_finally", lambda original: lambda self, item, ctx, _: self.push(item["node"], ctx))
    elif name == "catch_without_parameter":
        dropped("on_catch", lambda n: n["param"] is None, lambda n: [n["body"]])
    elif name == "directive_expression":
        around("on_expression_statement", lambda original: lambda self, node, ctx, _: original(
            self, {**node, "directive": None}, ctx, _))
    elif name == "empty_dropped":
        dropped("on_simple", lambda n: n["type"] == "EmptyStatement")
    elif name == "declare_lost":
        original = C.put

        def put_(self, kind, item, ctx, **attrs):
            return ctx.parent if attrs.get("type") == J.OPE_DECLARE else original(self, kind, item, ctx, **attrs)
        C.put = put_
    elif name == "jump_label":
        put(M.JUMP, lambda attrs: attrs.update(label=None) if attrs.get("label") else None)
    elif name == "yield_star":
        renamed(M.JUMP, "type", "yield*", "yield")
    elif name == "for_await":
        renamed(M.LOOP, "type", "for-await-of", "for-of")
    # -- constants and operators
    elif name == "template_text_dropped":
        dropped("on_template_text", lambda n: True)
    elif name == "template_empty_text":
        original = C.pieces

        def pieces(self, node, texts, values):
            for quasi in node["quasis"]:
                if not quasi["value"]["raw"]:
                    self.stack.append((quasi, texts, None))
            original(self, node, texts, values)
        C.pieces = pieces
    elif name == "tag_has_template":
        around("on_tagged", lambda original: lambda self, node, ctx, _: (
            original(self, {**node, "quasi": {**node["quasi"], "quasis": [], "expressions": []}}, ctx, _),
            self.push(node["quasi"], ctx.inside(len(self.nodes) - 1, "arg")))[0])
    elif name == "holes_lost":
        C.holes = staticmethod(lambda node: {})
    elif name == "bigint_is_number":
        renamed(M.NUM, "literal", "bigint", "number")
    elif name == "null_dropped":
        dropped("on_literal", lambda n: n.get("raw") == "null")
    elif name == "regex_flags":
        put(M.STR, lambda attrs: attrs.update(regex={**attrs["regex"], "flags": ""}) if "regex" in attrs else None)
    elif name == "member_access":
        put(M.OPE, lambda attrs: attrs.update(access="read") if "access" in attrs else None)
    elif name == "member_private":
        renamed(M.OPE, "private", True, False)
    elif name == "partial_base_lost":
        original = C.use
        C.use = lambda self, node, ctx, access, **attrs: original(
            self, node, ctx, access, **({} if access == J.A_READ and ctx.role == "base" else attrs))
    elif name == "logical_assign":
        renamed(M.OPE, "type", J.OPE_LOGICALASSIGN, J.OPE_AUGASSIGN)
    elif name == "update_prefix":
        renamed(M.OPE, "prefix", True, False)
    elif name == "sides_swapped":
        original = C.on_binary
        _handler(C, "on_binary", lambda self, node, ctx, _: (original(self, node, ctx, _), self.stack.__setitem__(
            slice(-2, None), [(n, c.but(role="lhs" if c.role == "rhs" else "rhs"), w) for n, c, w in self.stack[-2:]]))[0])
    elif name == "arguments_reversed":
        around("on_call", lambda original: lambda self, node, ctx, _: original(
            self, {**node, "arguments": node["arguments"][::-1]}, ctx, _))
    elif name == "parent_skipped":
        original = C.on_chain
        _handler(C, "on_chain", lambda self, node, ctx, _: (original(self, node, ctx, _), self.stack.append(
            (self.stack.pop()[0], ctx.but(stmt=None), None)))[0])
    # -- functions and classes
    elif name == "field_without_value":
        dropped("on_field", lambda n: n["value"] is None and n["key"]["type"] != "PrivateIdentifier",
                lambda n: [n["key"]] if n["computed"] else [])
    elif name == "method_static":
        attributes("add", M.FUNC, lambda attrs: attrs.update(is_static=False))
    elif name == "accessor_kind":
        attributes("add", M.FUNC, lambda attrs: attrs["func_kind"] == J.F_SETTER and attrs.update(func_kind=J.F_GETTER))
    elif name == "arrow_kind":
        attributes("add", M.FUNC, lambda attrs: attrs["func_kind"] == J.F_ARROW and attrs.update(func_kind=J.F_EXPRESSION))
    elif name == "exit_missing":
        original = C.child

        def child(self, parent, node, role):
            if self.nodes[node].get("how") != "raise" or self.nodes[parent].get("func_kind") != J.F_ARROW:
                original(self, parent, node, role)
        C.child = child
    elif name == "text_untrimmed":
        original = C.add

        def add(self, *args, **attrs):
            index = original(self, *args, **attrs)
            self.nodes[index]["text"] = self.nodes[index]["text"][:-1]
            return index
        C.add = add
    elif name == "doc_any_distance":
        original = C.doc

        def doc(self, start, others=()):
            source, self.source = self.source, " " * len(self.source)
            try:
                return original(self, start, others)
            finally:
                self.source = source
        C.doc = doc
    elif name == "doc_plain_comment":
        original = C.__init__

        def __init__(self, source, path, goal, reason, tree):
            tree = {**tree, "comments": [{**c, "value": "*" + c["value"]} for c in tree.get("comments") or ()]}
            original(self, source, path, goal, reason, tree)
        C.__init__ = __init__
    elif name == "doc_last_line":
        original = B._doc_line
        B._doc_line = lambda text: next(filter(None, (original("*" + line.strip().lstrip("*"))
                                                      for line in reversed(text.split("\n")))), "")
    elif name == "unstable_ids":
        original, count = C.numbered, [0]

        def numbered(self, func):
            count[0] += 1
            return f"{original(self, func)}.{count[0]}"
        C.numbered = numbered
    # -- the lists and analyze
    elif name == "list_no_arrows":
        original = L.Facts.is_written
        L.Facts.is_written = lambda self, func: original(self, func) and self.nodes[func]["func_kind"] != J.F_ARROW
    elif name == "list_caller_class":
        original = L.Facts.scope_name
        L.Facts.scope_name = lambda self, node, kinds=(M.FUNC, M.TYPE): original(self, node)
    elif name == "list_function_globals":
        original = L._BUILDERS["globals"]

        def rows(facts):
            changed = {n: d["kind"] for n, d in facts.nodes(data=True) if d["kind"] == M.FUNC}
            found = original(facts)
            file = next(n for n, d in facts.nodes(data=True) if d["kind"] == M.FILE)
            return found + [L._row(d, kind="global", decl_kind="var", mutable=True) for n, d in facts.nodes(data=True)
                            if d["kind"] == M.VAR and d["scope"] == file and any(
                                b in changed for b in facts.binders[n])]
        L._BUILDERS["globals"] = _counting(rows)
    elif name in ("list_import_empty", "list_exports_first", "list_optional", "list_methods"):
        kind = {"list_import_empty": "imports", "list_exports_first": "exports", "list_optional": "calls",
                "list_methods": "classes"}[name]
        original = L._BUILDERS[kind]

        def rows(facts):
            found = original(facts)
            if name == "list_import_empty":
                return [r for r in found if r["name"] is not None]
            if name == "list_exports_first":
                return [r for i, r in enumerate(found) if not i or (r["line"], r["col"]) != (
                    found[i - 1]["line"], found[i - 1]["col"])]
            if name == "list_methods":
                return [{**r, "methods": min(r["methods"], 1)} for r in found]
            return [{**r, "optional": r["conditional"]} for r in found]
        L._BUILDERS[kind] = _counting(rows)
    elif name == "list_origin":
        original = L.origin_of
        L.origin_of = lambda module: "external" if original(module) == "builtin" else original(module)
    elif name == "analyze_expression_callee":
        original = A.call_tree

        def call_tree(facts):
            tree = original(facts)
            tree["calls"] = [[d["caller"], d["callee"] or ""] for d in tree["call_details"]]
            return tree
        A.call_tree = call_tree
    elif name == "analyze_lines":
        original = A.symbols

        def symbols(g, facts):
            found = original(g, facts)
            for rows in found.values():
                for row in rows:
                    row["line"] -= 1
            return found
        A.symbols = symbols
    else:
        raise SystemExit(f"mutation {name} has no patch")


def _counting(function):
    """A patch in a table: counted here (the hook only sees attributes)."""
    import sitecustomize
    return sitecustomize._counted(function)


def command(check, folder):
    if check == "names":
        return [PY, str(HERE / "check_js_names.py"), str(folder / "cases.json"), "--state",
                str(folder / "state.jsonl"), "--jobs", "1", "--chunk", "1000", "--show", "2"]
    if check in ("graph", "lists"):
        return [PY, str(HERE / f"check_js_{check}.py"), str(folder / "graph-cases.json"), "--state",
                str(folder / "state.jsonl"), "--jobs", "1", "--chunk", "1000", "--show", "1"]
    return [PY, str(HERE / "check_js_scopes.py")]


def run(check, mutation, folder):
    """(failed?, calls of the patched code, last line)."""
    with tempfile.TemporaryDirectory(dir=folder) as own:
        own = Path(own)
        for name in ("cases.json", "graph-cases.json"):
            os.link(folder / name, own / name)
        log = own / "log"
        env = dict(os.environ)
        if mutation:
            env["ORION_JS_MUTATION"] = mutation
            env["ORION_JS_MUTATION_LOG"] = str(log)
            env["PYTHONPATH"] = str(HERE / "js_mutation_hook") + os.pathsep + env.get("PYTHONPATH", "")
        done = subprocess.run(command(check, own), cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        notes = log.read_text(encoding="utf-8").split() if log.exists() else []
    if any(not note.isdigit() for note in notes):
        raise SystemExit(f"{mutation}: the hook could not apply it: {notes} {done.stderr[-600:]}")
    why = [line for line in done.stdout.splitlines() if line.startswith((" ! ", "! "))]
    if done.returncode and not why and "RESULT" not in done.stdout:
        why = ["the check broke: " + done.stderr.strip()[-200:].replace("\n", " ")]
    return done.returncode != 0, sum(map(int, notes)), (why or done.stdout.splitlines()[-1:] or [done.stderr[-200:]])[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mutation", nargs="+")
    parser.add_argument("--stage", choices=("j2", "j3"), help="the mutations of this stage only")
    parser.add_argument("--all", action="store_true", help="run both checks for every mutation")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--state", help="keep the results here and go on from them")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    every = {**{name: "j2" for name in MUTATIONS}, **{name: "j3" for name in MUTATIONS_J3}}
    if args.list:
        for name, what in {**MUTATIONS, **MUTATIONS_J3}.items():
            print(f"{every[name]} {name:28s}{what}")
        return 0
    chosen = args.mutation or [name for name, stage in every.items() if args.stage in (None, stage)]
    unknown = [name for name in chosen if name not in every]
    if unknown:
        raise SystemExit(f"unknown mutation {unknown[0]}")
    done = {}
    if args.state and Path(args.state).exists():
        done = dict(json.loads(line) for line in Path(args.state).read_text(encoding="utf-8").splitlines())
    started = time.time()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        for name, *cases in (("cases.json",), ("graph-cases.json", "js_graph_cases")):
            subprocess.run([PY, str(HERE / "js_scope_cases.py"), str(folder / name), *cases], check=True,
                           stdout=subprocess.DEVNULL)
        for stage in sorted({every[name] for name in chosen if name not in done}):
            for check in CHECKS[stage]:
                failed, _, last = run(check, None, folder)
                print(f"unmutated {check}: {'FAIL' if failed else 'pass'}  {last}", flush=True)
                if failed:
                    return 1

        def look(name):
            found, last = [], ""
            for check in CHECKS[every[name]]:
                failed, calls, last = run(check, name, folder)
                if failed and calls:
                    found.append(check)
                    if not args.all:
                        break
            return name, found, last

        def say(name, found, last):
            print(f"{'detected' if found else 'MISSED  '} {name:28s}{','.join(found):14s}{last[:110]}", flush=True)
        with ThreadPoolExecutor(args.jobs) as pool:
            for name, found, last in pool.map(look, [n for n in chosen if n not in done]):
                say(name, found, last)
                done[name] = [found, last]
                if args.state:
                    with open(args.state, "a", encoding="utf-8") as handle:
                        handle.write(json.dumps([name, done[name]]) + "\n")
    missed = [name for name in chosen if not done[name][0]]
    total = len(chosen)
    print(f"RESULT js-mutations: mutations={total} detected={total - len(missed)} missed={len(missed)} "
          f"{' '.join(missed)} seconds={time.time() - started:.0f}")
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
