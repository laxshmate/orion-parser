"""Break the JavaScript graph builder on purpose and check that a check notices (spec §15.1).

    python tools/conformance/check_js_mutations.py [--mutation NAME …] [--all] [--list]

The mechanism of check_py_mutations.py: a mutation is an in-memory patch (``apply``) that js_mutation_hook/
sitecustomize.py puts in at interpreter start (ORION_JS_MUTATION); no source file is touched.  A check detects a
mutation when it ends with a failure AND the patched code ran in it.  The checks run on the cases of
tests/conformance/js_scope_cases: ``names`` (check_js_names.py: V8's bytecode and eslint-scope) and ``scopes``
(check_js_scopes.py: V8 running the case).  Without a mutation both must pass.  Exit code 1 when a mutation is not
detected (or could not be applied).
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PY = sys.executable
CHECKS = ("names", "scopes")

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
            for var in ctx.scope.vars.values():
                if var.kind == J.D_PARAM and var.tdz:
                    var.init_end = 0 if item["number"] else var.init_end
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
            if self.nodes[ctx.parent]["kind"] == "Type":
                self.nodes[-1]["binds_to"] = self.ids[ctx.parent]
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
        original = C.bind_pattern

        def bind_pattern(self, *args, **kwargs):
            depth = len(self.stack)
            original(self, *args, **kwargs)
            del self.stack[depth:]
        C.bind_pattern = bind_pattern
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
    else:
        raise SystemExit(f"mutation {name} has no patch")


def command(check, folder):
    if check == "names":
        return [PY, str(HERE / "check_js_names.py"), str(folder / "cases.json"), "--state",
                str(folder / "state.jsonl"), "--jobs", "1", "--chunk", "1000", "--show", "2"]
    return [PY, str(HERE / "check_js_scopes.py")]


def run(check, mutation, folder):
    """(failed?, calls of the patched code, last line)."""
    log = folder / "log"
    for path in (log, folder / "state.jsonl"):
        path.unlink(missing_ok=True)
    env = dict(os.environ)
    if mutation:
        env["ORION_JS_MUTATION"] = mutation
        env["ORION_JS_MUTATION_LOG"] = str(log)
        env["PYTHONPATH"] = str(HERE / "js_mutation_hook") + os.pathsep + env.get("PYTHONPATH", "")
    done = subprocess.run(command(check, folder), cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    notes = log.read_text(encoding="utf-8").split() if log.exists() else []
    if any(not note.isdigit() for note in notes):
        raise SystemExit(f"{mutation}: the hook could not apply it: {notes} {done.stderr[-600:]}")
    why = [line for line in done.stdout.splitlines() if line.startswith(" ! ") or line.startswith("! ")]
    return done.returncode != 0, sum(map(int, notes)), (why or done.stdout.splitlines()[-1:] or [done.stderr[-200:]])[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mutation", nargs="+")
    parser.add_argument("--all", action="store_true", help="run both checks for every mutation")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, what in MUTATIONS.items():
            print(f"{name:26s}{what}")
        return 0
    started = time.time()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        subprocess.run([PY, str(HERE / "js_scope_cases.py"), str(folder / "cases.json")], check=True,
                       stdout=subprocess.DEVNULL)
        for check in CHECKS:
            failed, _, last = run(check, None, folder)
            print(f"unmutated {check}: {'FAIL' if failed else 'pass'}  {last}", flush=True)
            if failed:
                return 1
        missed = []
        for name in args.mutation or MUTATIONS:
            found = []
            for check in CHECKS:
                failed, calls, last = run(check, name, folder)
                if failed and calls:
                    found.append(check)
                    if not args.all:
                        break
            print(f"{'detected' if found else 'MISSED  '} {name:26s}{','.join(found):14s}{last[:110]}", flush=True)
            if not found:
                missed.append(name)
    total = len(args.mutation or MUTATIONS)
    print(f"RESULT js-mutations: mutations={total} detected={total - len(missed)} missed={len(missed)} "
          f"{' '.join(missed)} seconds={time.time() - started:.0f}")
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
