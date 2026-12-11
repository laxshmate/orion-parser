"""Break the analyzer on purpose and check that some check notices (spec §12.8).

    python tools/conformance/check_c_mutations.py [--mutation NAME …] [--check NAME …] [--list]

Each mutation is an in-memory patch (``apply``), activated in every process of a check through
mutation_hook/sitecustomize.py and the ORION_MUTATION variable; the source files are not touched.  Every
check is run once without a mutation (all must pass), then once per mutation; a check "detects" a
mutation when it exits with a non-zero code.  The table shows which checks detected which mutation.
Exit code 1 if the unmutated run fails a check or any mutation goes undetected by every check.
"""
from __future__ import annotations

import argparse
import hashlib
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

CHECKS = {
    "cases": [PY, str(HERE / "check_c_cases.py")],
    "graph": [PY, str(HERE / "check_c_graph.py"), "--jobs", "2", "--show", "3"],
    "project": [PY, str(HERE / "check_c_project.py"), "--cases", "--show", "3"],
    "cache": [PY, str(HERE / "check_c_cache.py")],
    "pytest": [PY, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/graph"],
    "macro": [PY, str(HERE / "check_c_macro_origin.py"), "--jobs", "2", "--no-write", "--show", "3",
              "--corpus", "zlib", "--corpus", "lua", "--corpus", "vscode-triview-samples"],
    "variants": [PY, str(HERE / "check_c_variants.py"), "--corpus", "vscode-triview-samples"],
    "var_cases": [PY, str(HERE / "check_c_variants.py"), "--cases"],
    "pp_cases": [PY, str(HERE / "check_c_preprocessor.py"), "--cases", "--no-gnu"],
    "all_nodes": [PY, str(HERE / "check_c_macro_origin.py"), "--all-nodes", "--jobs", "2", "--corpus", "zlib",
                  "--corpus", "lua", "--corpus", "vscode-triview-samples"],
    "node_cases": [PY, str(HERE / "check_c_macro_origin.py"), "--all-nodes", "--cases", "--jobs", "2"],
    "pedantic": [PY, str(HERE / "check_c_pedantic.py")],
    "target_builtins": [PY, str(HERE / "check_c_target_builtins.py")],
    "dataflow": [PY, str(HERE / "check_c_dataflow.py"), "--seeds", "1", "--count", "200"],
}

MUTATIONS = {
    # the auditor's audit_breaks.py
    "i-static-external": "static functions merged across files like external ones",
    "ii-implicit-unlinked": "an implicitly declared call is not linked to the later definition",
    "iii-excess-unmarked": "excess initializers are not marked",
    "iv-alignas-expr-dropped": "_Alignas(expression) is not walked (only _Alignas(type))",
    "v-cache-stale": "the cache key ignores the content and every entry counts as fresh",
    # earlier audits
    "direct-as-funcptr": "a direct call is recorded as a function-pointer call",
    "call-edge-elsewhere": "a call edge points at another function",
    "call-twice": "a Call is reachable twice in the tree (counted twice)",
    "case-dropped": "one case label is not a Sel",
    "for-as-while": "a for loop is recorded as a while loop",
    "implicit-uncounted": "an implicit call is not a direct call",
    "caserange-twice": "a GNU case range is counted twice",
    "ternary-cond-twice": "the condition of ?: is reachable twice",
    "always-not-comparable": "the checker skips every function as not comparable",
    # this round
    "inline-as-external": "an inline definition counts as the external definition",
    "weak-as-strong": "weak definitions are treated as strong",
    # built-in preprocessor round
    "macro-stack-empty": "the recorded macro_stack of every node is empty",
    "expansion-line-is-spelling": "a node from a macro is placed at its spelling line, not the expansion",
    "drop-inactive-branches": "the all-branch graph loses the nodes of the inactive branches",
    "select-ignores-conditions": "select_config keeps every element whatever the configuration",
    # re-audit (the verifier's breaks)
    "pp-recursion-relaxed": "a macro may expand once more inside its own expansion",
    "pp-no-arg-preexpansion": "macro arguments are substituted without being expanded first",
    "pp-if-no-unsigned-promotion": "#if arithmetic never promotes to unsigned",
    "pp-elif-always-evaluated": "an #elif after a taken branch is evaluated (and may be taken too)",
    "pp-guard-skip-always": "every header is skipped the second time it is included",
    "pp-line-marker-plus-one": "line markers announce the next line",
    "recorded-call-line-def": "a node from a macro is seen at the #define line, not the invocation",
    "from-arg-flipped": "from_arg is negated",
    "select-ignores-nesting": "select_config enables a nested branch whose outer branch is not taken",
    "entry-default-when-refused": "graph_for_config returns the default configuration when select_config refuses",
    # 100% oracle round
    "extension-node-dropped": "the __extension__ operator leaves no node",
    "member-at-base": "the member name of a.b is placed at the base expression",
    "excess-shifted": "the excess mark is put on the item before the excess one",
    "semantic-order-kept": "designated initializers keep the written order as their semantic order",
    "vla-size-dropped": "the array lengths inside declarators and type names are not in the tree",
    "sizeof-plus-one": "sizeof of a type is one more than the target's",
    "case-value-off": "the value of a case label is one more",
    "constant-unsolved": "an integer constant expression with sizeof is left unsolved",
    "line-splice-place": "a token right after a line splice is placed after the splice, not at the backslash",
    # GNU asm statements
    "asm-outputs-read": "the output operands of an asm statement are recorded as reads, not writes",
    "asm-qualified-dropped": "an asm statement with a qualifier (volatile, inline, goto) leaves no node",
    "asm-label-anywhere": "an asm group anywhere (an expression, a parameter, a member) is dropped as an asm label",
    "asm-operands-unchecked": "asm operands, constraints and template references are not checked",
    "configs-rejected": "every non-default configuration is rejected after preprocessing, by the entry and afresh",
    "asm-constraints-unchecked": "asm constraints are not validated (matching numbers / names, = + & placement)",
    "columns-in-bytes": "node columns count UTF-8 bytes instead of characters",
    # audit3 (strict mode = clang -pedantic-errors, block-scope extern, error places)
    "block-extern-as-global": "a block-scope extern declaration is the file-scope Var with its children, no place",
    "error-column-preprocessed": "a parse error keeps the column of the preprocessed text (UCN spellings, macros)",
    "strict-accepts-extensions": "the strict mode accepts every GNU extension clang -pedantic-errors reports",
    "extension-silences-nothing": "__extension__ does not silence the pedantic checks of the strict mode",
    # audit4 (literal, specifier and semantic constraints, clang's CFG, GNU-mode preprocessing)
    "literal-checks-off": "numeric, character and string literals are not checked (suffixes, escapes, ranges)",
    "type-specifiers-unchecked": "type specifier combinations (long long long, signed float …) are accepted",
    "semantic-checks-off": "the builder's constraint checks reject nothing (static assert, case values, returns …)",
    "undeclared-accepted": "an identifier no declaration names is accepted",
    "gnu-pedwarns-fatal": "the GNU mode preprocesses with -pedantic-errors (a macro redefinition is an error)",
    "noreturn-ignored": "a call of a noreturn function does not end the flow",
    "constant-conditions-kept": "the cfg keeps the branch a constant condition never takes",
    "static-init-reaches": "a static local's initializer is a definition at every call",
    # the third ruling of audit4 (2026-12-11)
    "lenient-by-default": "the GNU mode takes implicit int / implicit function declarations without the lenient option",
    "main-unchecked": "the hosted checks on main (return type, parameter types) are skipped",
    "lenient-ignored": "the lenient option changes nothing (implicit int, implicit calls, main are rejected)",
    "same-construct-unseen": "a constraint error before a syntax error in the same declaration is not reported",
    "edited-places-unmapped": "an error is not placed by the preprocessor's record when the text is only looked at",
    # type compatibility, declaration constraints, "expected ';'" (2026-12-11, spec §12.17.1)
    "int-conversion-accepted": "an integer converted to a pointer (or back) as by assignment is accepted",
    "pointer-qualifiers-ignored": "pointer conversions compare the pointed-to types without their qualifiers",
    "redeclarations-unchecked": "a function or object declared again with another type is accepted",
    "declaration-constraints-off": "declarator shapes, incomplete types, bit-fields, members, constant initializers "
                                   "and designators are not checked",
    "semicolon-at-next-token": "a missing ';' is reported at the next token, not at the end of the previous one",
    "builtin-arguments-unchecked": "builtin calls are not checked (unknown names, prototypes, constant arguments)",
    "prototypes-not-required": "the strict mode accepts function declarators without a prototype (`int f();`)",
    # audit5 (Clang's folding, the reachable dfg, GNU designators, error places and order, the strict
    # preprocessor, the cache)
    "const-objects-unfolded": "Clang's folding does not read const objects (`const int k = 0; if (k)`, `case k:`)",
    "cfg-tautologies-unpruned": "the cfg ignores tryEvaluateBool's special cases (`x * 0`, `x < 2 && x > 5`)",
    "dfg-unreachable-defs": "definitions in statements Entry does not reach take part in the dataflow",
    "gnu-designators-rejected": "the GNU designators `[1] 2` and `y: 1` are syntax errors",
    "star-error-old-places": "a [*] in a function definition's parameter is reported at the `*`",
    "kr-undeclared-late": "an implicit-int K&R definition reports the missing type before an undeclared parameter",
    "kr-param-unplaced": "the Var of an undeclared K&R parameter has no place of its own",
    "pp-gcc-pedwarns": "the strict preprocessor rejects GCC's pedwarns clang accepts (overflow, multi-character)",
    "pp-errors-first": "a preprocessing error is reported before an earlier syntax / constraint error",
    "implicit-int-at-start": "implicit int is reported at the first token, before a syntax error in the declarator",
    "cache-key-drops-false": "the cache key leaves out options whose value is false (gnu_extensions=False)",
    "cache-probes-ignored": "the files __has_include looked at are not dependencies of a cache entry",
    "shift-count-unsolved": "a shift by the width or more is not a constant (Clang: width - 1)",
    "json-columns-bytes": "check_c_cases compares clang's JSON byte columns with libclang's character columns",
    # the orchestrator's rulings on audit5
    "implicit-func-unresolved": "a call no declaration names goes to an Unresolved, not to Clang's implicit Func",
    "va-opt-not-stringified": "the strict preprocessor rejects `#__VA_OPT__(…)` as GCC 11 does",
    "implicit-places-dropped": "the places of Clang's implicit declarations (Func.implicit_at) are not recorded",
    "fn-body-after-previous": "after a file-scope function declarator, a stray token is reported at the end of "
                              "the previous one (Clang: \"expected function body\" at the token)",
    # audit6 (constants, layout, Sema)
    "generic-controlling-evaluated": "_Generic is not a constant of its selected association (no selection)",
    "layout-attributes-ignored": "packed / aligned / #pragma pack do not change the layout",
    "multichar-as-char": "a multi-character constant has the value of its last character",
    "float-ice-accepted": "floating operands are allowed in integer constant expressions",
    "vla-bounds-unfolded": "array bounds Clang folds (file scope, static, members) stay variable",
    "init-extensions-unchecked": "excess initializers, long strings and braces around scalars are not reported",
    # audit6
    "c23-attributes-rejected": "C23 [[...]] attributes are not grouped: GNU mode rejects them",
    "c23-attributes-unchecked": "C23 attributes are dropped wherever they stand (no Clang errors for misplaced ones)",
    "strict-gcc-macros": "the strict mode keeps GCC's predefined macros (no __FILE_NAME__, __clang__, Clang's values)",
    "gnu-oracle-clang-macros": "the GNU-mode oracle lets clang-only macros expand (audit6 H6)",
    "elifdef-unreported": "the strict mode does not report #elifdef / #elifndef (C23)",
    "kr-undeclared-first-first": "the first undeclared K&R parameter is reported (Clang: the last)",
    "stray-character-lexical": "a stray character is a lexical error at itself (Clang: a token the parser stops at)",
    "pragma-error-gcc-place": "#pragma GCC error is reported at GCC's place (the string), not Clang's",
    "embedded-directive-at-hash": "a directive in macro arguments is reported at the `#` (Clang: the directive name)",
    "order-by-place": "the first error is chosen by place, not by Clang's order of processing",
    "macro-args-gcc-place": "too many macro arguments / an undefined function-like macro in #if at GCC's place",
    "implicit-per-block": "an implicit declaration is not seen by the blocks inside its compound statement",
    "stmt-expr-unfolded": "a statement expression with statements before its value is not folded",
    "lenient-library-noreturn": "the lenient tier (-ffreestanding) treats exit/abort/_Exit/longjmp as noreturn",
    "attribute-line-ignored": "a declaration that starts with attributes begins at its first specifier",
    "project-drops-false": "build_project drops gnu_extensions=False (every unit analyzed in GNU mode)",
    "fallthrough-unchecked": "a [[fallthrough]] that no case label follows in the CFG is accepted",
    "switch-case-not-hunted": "a statement expression's switch whose label stands inside a nested statement is not folded",
    "address-fold-off": "an integer constant expression that is not an ICE is never folded (`&a[5] - &a[1]` rejected)",
    "builtins-unevaluated": "no builtin is constant-evaluated (`__builtin_popcount(7)` is not a constant)",
    "builtin-calls-ice": "every builtin call is an integer constant expression (`__builtin_abs(-3)` accepted)",
    "literal-length-unknown": "a compound literal of unknown length gets no length (`sizeof (char[]){\"abc\"}` is 0)",
    "vector-mode-ignored": "vector_size and mode do not change the type (`sizeof(v4si)` is 4)",
    "tentative-arrays-incomplete": "a tentative `int t[];` keeps no length at the end of the unit",
    "float-formats-as-double": "float and long double values are rounded as doubles (no binary32 / x87 / quad)",
    "complex-division-naive": "complex division is (ac+bd)/(c²+d²), (bc-ad)/(c²+d²) without Annex G's scaling",
    "ub-ignored-in-ice": "undefined behavior (a signed overflow, a NaN) does not stop CheckEvalInICE",
    "pedantic-before-sema": "a pedantic parse error is reported before an earlier construct's constraint error",
    "prototype-bounds-unbuilt": "the array bounds of a prototype's parameters are neither nodes nor checked",
    "nested-parameter-bounds-skipped": "bounds in the parameters of a function type inside a declarator are skipped",
    "kr-names-visible": "a K&R identifier-list name is visible before its declaration (`f(a, n) int a[n];`)",
    "typedef-vla-ignored": "a VLA that comes through a typedef does not count (`typedef int T[n]; static T x;`)",
    "oracle-expanded-columns": "the GNU oracle keeps clang's column in GCC's expanded text (va_arg's argument at 2:63)",
    "minimum-before-promotion": "`MIN / -1` is judged in the dividend's own type (`(signed char)0x80 / -1` not an ICE)",
    # audit7 (Maker F)
    "noreturn-type-ignored": "a call through a noreturn function type is not noreturn (only the declaration's flag)",
    "noreturn-distribution-outermost": "a GNU noreturn attribute goes on the outermost function declarator",
    "fixed-enum-base-ignored": "the ':' after `enum E` is never a fixed underlying type",
    "fixed-enum-type-ignored": "an enumeration's fixed underlying type does not give its size and constants' type",
    "param-shapes-unchecked": "the declarators of parameters are not checked (arrays of an incomplete type)",
    "nested-definition-unreported": "a block-scope function definition is reported as a missing ';'",
    "ucn-paste-expanded": "an identifier pasted with a UCN is the identifier spelled with the character (strict)",
    "implicit-not-previous": "an implicit function declaration is not the previous declaration of a later one",
    "typo-immediate": "an undeclared identifier is reported before an error met later in its expression",
    "asm-lvalue-unchecked": "the types of asm operands and the clobber names are not checked",
    "pragma-once-by-path": "#pragma once compares paths in GNU mode (not size, time and contents)",
    "c90-skip-comment-ignored": "a '//' on a skipped C90 line is a comment",
    "raw-string-cleaned": "a GNU raw string keeps its line splices and trigraphs undone",
    # audit8 (Maker I)
    "comment-trigraph-escape-ignored": "a `//` comment ending in ??/ is not continued (Clang's lexer without trigraphs)",
    "comment-utf8-unchecked": "a byte that is not UTF-8 in a comment is not reported (strict)",
    "comment-diags-in-skipped-groups": "Clang's comment diagnostics of a skipped group are reported (not raw mode)",
    "comment-diags-at-line-read": "Clang's comment diagnostics are reported when the line is read, not when passed",
    "literal-bytes-as-characters": "a byte that is not UTF-8 in a literal is a character (no illegal encoding)",
    "string-kind-per-token": "each string literal of a concatenation keeps its own prefix (`\"\xE9\" L\"\"`)",
    "stray-bytes-passed": "a byte that is not UTF-8 between tokens is not an error (GNU cpp's pass-through)",
    "if-char-bytes-unchecked": "a byte that is not UTF-8 in a #if character constant is not reported",
    "pp-literals-unchecked": "the strings of #line and #pragma message / diagnostic are not checked as Clang does",
    "splice-places-ignored": "a place inside a token after a line splice or trigraph is the token's column plus the offset",
    "stringized-places-at-argument": "a place inside a # string is at the argument (not the macro's invocation)",
    "linemarker-leave-unchecked": "GNU cpp's `# N \"file\" 2` leaves whatever the stack holds (no nesting check)",
    "linemarker-clang-as-gnu": "the strict analysis reads line markers as GNU cpp does (no invalid pop error)",
    "unterminated-args-after-token": "an unterminated macro call is reported after its last token (not at the file's end)",
    "gnu-inline-as-c99": "gnu_inline is ignored: `extern inline` with it is an external definition (C99 rules)",
    "cache-once-unstamped": "the cache does not stamp the files the #pragma once identity compared",
    "cache-clock-ignored": "the cache serves a graph that used __TIME__ / __DATE__ / __TIMESTAMP__",
    "cache-probes-case-blind": "the cache asks a probe again with os.path.isfile (no sysroot case, no a/../b)",
    "cache-key-env-blind": "the cache key leaves out ORION_CLANG_TARGET and the folder of relative paths",
    "gnu-view-ignored": "the all-nodes / origin comparison hands clang the .c even where GNU cpp reads it otherwise",
    "gnu-view-line-strict": "the GNU view counts a different __LINE__ in multi-line macro arguments as another reading",
    # audit8 (Maker H)
    "element-alignment-unchecked": "an array of an element whose size is not a multiple of its alignment is accepted",
    "unnamed-bitfields-ignored-on-arm": "an unnamed bit-field does not give the record its alignment on ARM / AArch64",
    "atomic-brace-list-legal": "a brace-enclosed list initializes an _Atomic object",
    "atomic-as-qualifier": "_Atomic is a qualifier in pointer compatibility (`_Atomic(T) *` to `volatile void *`)",
    "atomic-builtins-unchecked": "the arguments of __atomic_* / __c11_atomic_* / __sync_* are not checked",
    "atomic-layout-plain": "an _Atomic type has the size and alignment of its value type",
    "vector-lists-scalar": "a brace-enclosed list of a GNU vector is checked as a scalar's",
    "convertvector-unchecked": "__builtin_convertvector's operand and type are not checked (SemaConvertVectorExpr)",
    "attribute-sema-off": "the GNU attributes' subjects, argument counts and handlers are not checked",
    "attribute-parse-off": "the GNU attributes' arguments are not checked when they are parsed",
    "cleanup-any-parameter": "a cleanup function's parameter type is not checked",
    "designators-unchecked": "an array designator is not checked when the designated initializer is parsed",
    "jumps-not-collected": "a jump into a VLA's scope is not found before a later syntax error",
    "deferred-declarators-late": "an identifier list / inner `static` before a later syntax error is reported after it",
    "typeof-parameters-unbuilt": "a typeof(expression) in a prototype's parameter is not a node",
    "literal-error-uncompleted": "a declaration with a bad literal is not built before that literal's error",
    "first-error-by-place": "before a syntax error, the earliest place is reported instead of the first checked",
    # audit8 (Maker G)
    "hexfloat-overflow-crash": "a hexadecimal floating constant beyond double's range raises OverflowError",
    "q-suffix-unread": "a floating constant with the q / Q suffix has no value (not binary128 __float128)",
    "literal-rank-by-width": "an integer literal's type is named by its width (`1LL` long on LP64, long on ILP32 too)",
    "string-prefix-first-piece": "a concatenated string literal takes the prefix of its first piece (`\"a\" U\"bc\"`)",
    "string-units-unencoded": "a UCN / character in a string literal is one code unit (no UTF-8 / UTF-16 encoding)",
    "bool-enum-as-byte": "an enumeration with the underlying type _Bool converts as an 8-bit unsigned integer",
    "float128-unknown-type": "__float128 / _Float128 is not a type the full types know (_Generic, conversions)",
    "ice-before-expression": "the integer constant expression check reports before the expression's own errors",
    "real-imag-promoted": "the type of __real__ / __imag__ of a non-complex operand is not known",
    "vla-outward-ignored": "an array of a variable length array keeps its constant length (`int b[3][m]`: [3, ?])",
    "wchar-int-everywhere": "wchar_t is int on every target (ARM / AArch64: unsigned int)",
    "size-t-unsigned-long": "size_t / ptrdiff_t are unsigned long / long on every target (ILP32: unsigned int / int)",
    "lock-free-x86-width": "__atomic_always_lock_free uses x86-64's 8 bytes on every target",
    "target-types-unchecked": "__int128 / __float128 are accepted on the targets that do not have them",
    "oracle-bool-enum-signed": "the libclang oracle reads a _Bool enumerator sign-extended (BT is -1)",
    # audit9 (Maker K)
    "sync-written-name": "an overloaded __sync_* call keeps the name written, not the sized builtin clang resolves",
    "replaced-lists-kept": "a brace list a later item replaces as a whole is not dropped (only its values)",
    "dropped-insides-kept": "the items inside an excess or overridden brace list are not dropped",
    "dfg-per-statement": "the dataflow takes a statement as one point (an assignment under ?: / && / || kills)",
    "dfg-truths-ignored": "the dataflow takes both ways of an operand of && / || / ?: whose truth clang's CFG knows",
    "unfolded-left-decides-nothing": "`X || 1` / `X && 0` with an X that does not fold is not known (CFG pruning)",
    "strict-pragma-args-like-gcc": "the strict mode runs a _Pragma of a macro argument before the expansion (GCC)",
    "oracle-pragma-lines-ignored": "the GNU oracle takes GCC and clang for the same preprocessing when a pragma moved",
}


def _statement_dataflow(self):
    """The dataflow before audit9 D9 (mutation dfg-per-statement): one statement is one node, every read of a
    statement gets the definitions reaching its start, every write in it is a definition at its end."""
    from collections import defaultdict
    from orionparser.graph import model as M
    from orionparser.graph.c_builder import sum_masks
    fn = self.fn
    nodes = self.b.nodes
    defs = []          # (site node, var node)
    gen = {}
    kill = {}
    masks = defaultdict(int)
    uses_at = {}
    # only the statements reachable from Entry take part (Clang's CFG drops the unreachable blocks: a
    # definition after `return`, after a noreturn call or in a pruned branch reaches no use)
    reachable = self.reachable()
    for node in self.order:
        if node not in reachable:
            continue
        sites = []
        if node == fn.entry:
            sites = [(param, param, True) for param in fn.params]
        elif node in fn.var_init:
            sites = [(node, node, True)]
        reads = []
        for use, var in fn.uses.get(node, ()):
            data = nodes[use]
            access = data["access"]
            partial = data.get("partial", False)
            if access in ("write", "readwrite"):
                sites.append((use, var, not partial))
            if access != "write" or partial:
                reads.append((use, var))
        if reads:
            uses_at[node] = reads
        gen_bits = 0
        kill_vars = set()
        last_full = {}
        for position, (site, var, full) in enumerate(sites):
            if full:
                last_full[var] = position
        numbered = []
        for site, var, full in sites:
            defs.append((site, var))
            numbered.append((len(defs) - 1, var, full))
        for position, (bit, var, full) in enumerate(numbered):
            masks[var] |= 1 << bit
            if var in last_full and position < last_full[var]:
                continue
            gen_bits |= 1 << bit
            if full:
                kill_vars.add(var)
        gen[node] = gen_bits
        kill[node] = kill_vars
    if not defs:
        return
    kill_mask = {node: sum_masks(masks, vars_) for node, vars_ in kill.items()}
    incoming = {node: 0 for node in self.order}
    outgoing = {node: gen.get(node, 0) for node in self.order}
    preds = self.preds
    changed = True
    while changed:
        changed = False
        for node in self.order:
            value = 0
            for pred in preds.get(node, ()):
                value |= outgoing.get(pred, 0)
            incoming[node] = value
            out = gen.get(node, 0) | (value & ~kill_mask.get(node, 0))
            if out != outgoing[node]:
                outgoing[node] = out
                changed = True
    edges = self.b.edges
    for node, reads in uses_at.items():
        reaching = incoming[node]
        if not reaching:
            continue
        for use, var in reads:
            bits = reaching & masks[var]
            while bits:
                low = bits & -bits
                bit = low.bit_length() - 1
                bits ^= low
                edges.append((defs[bit][0], use, {"layer": M.DFG, "var": var}))


def _after_build(change):
    """Wrap build_c_graph so that ``change(g)`` edits every graph it makes."""
    from orionparser.graph import c_builder

    original = c_builder.build_c_graph

    def build_c_graph(*args, **kwargs):
        g = original(*args, **kwargs)
        change(g)
        return g
    c_builder.build_c_graph = build_c_graph


def _ast_parent(g, node, M):
    for parent, _, data in g.in_edges(node, data=True):
        if data["layer"] == M.AST:
            return parent, data
    return None, None


def apply(name):
    from orionparser.graph import model as M

    if name == "i-static-external":
        from orionparser.graph import project
        original = project.merge_key
        project.merge_key = lambda node, data: (M.FUNC, data["name"]) if data["kind"] == M.FUNC \
            else original(node, data)
    elif name == "ii-implicit-unlinked":
        from orionparser.graph import c_builder, project
        finish = c_builder.CGraphBuilder.finish

        def patched(self):
            for _, _, callee, _ in self.implicit_calls:
                self.linkage.pop(callee, None)
            return finish(self)
        c_builder.CGraphBuilder.finish = patched
        project._link_implicit_calls = lambda merged: None
    elif name == "iii-excess-unmarked":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.check_initializer = lambda self, *a, **k: None
    elif name == "iv-alignas-expr-dropped":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.alignments
        c_builder.CGraphBuilder.alignments = lambda self, node, aligns: original(
            self, node, [a for a in aligns if a.get("type") == "TypeName"])
    elif name == "v-cache-stale":
        from orionparser.graph import cache
        key = cache.cache_key

        def cache_key(path, include_dirs=(), defines=(), root=None, **options):
            real, cache._sha256 = cache._sha256, (lambda p: "constant")
            try:
                return key(path, include_dirs, defines, root, **options)
            finally:
                cache._sha256 = real
        cache.cache_key = cache_key
        cache._deps_fresh = lambda *a, **k: (True, False)
    elif name == "direct-as-funcptr":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.CALL and data["resolved"] == M.DIRECT:
                    data["resolved"] = M.FUNCPTR
                    return
        _after_build(change)
    elif name == "call-edge-elsewhere":
        def change(g):
            funcs = [n for n, d in g.nodes(data=True) if d["kind"] == M.FUNC]
            for node, data in g.nodes(data=True):
                if data["kind"] != M.CALL or data["resolved"] != M.DIRECT:
                    continue
                for _, target, key, edge in list(g.out_edges(node, keys=True, data=True)):
                    if edge["layer"] == M.CALL_LAYER and edge["certainty"] == M.CERTAIN:
                        other = next((f for f in funcs if f != target and g.nodes[f]["name"] != g.nodes[target]["name"]), None)
                        if other is not None:
                            g.remove_edge(node, target, key)
                            g.add_edge(node, other, **edge)
                            return
        _after_build(change)
    elif name == "call-twice":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.CALL and data["resolved"] in M.DIRECT_RESOLUTIONS:
                    parent, edge = _ast_parent(g, node, M)
                    if parent is not None:
                        g.add_edge(parent, node, **edge)
                        return
        _after_build(change)
    elif name == "case-dropped":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.SEL and data.get("type") == "case":
                    data["kind"] = M.LABEL
                    return
        _after_build(change)
    elif name == "for-as-while":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.LOOP and data.get("type") == "for":
                    data["type"] = "while"
                    return
        _after_build(change)
    elif name == "implicit-uncounted":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.CALL and data["resolved"] == M.IMPLICIT:
                    data["resolved"] = M.UNKNOWN
        _after_build(change)
    elif name == "caserange-twice":
        def change(g):
            for node, data in list(g.nodes(data=True)):
                if data["kind"] == M.SEL and data.get("range"):
                    parent, edge = _ast_parent(g, node, M)
                    if parent is not None:
                        g.add_edge(parent, node, **edge)
        _after_build(change)
    elif name == "ternary-cond-twice":
        def change(g):
            for node, data in list(g.nodes(data=True)):
                if data["kind"] == M.OPE and data.get("type") == "Ternary":
                    for _, child, edge in list(g.out_edges(node, data=True)):
                        if edge["layer"] == M.AST and edge.get("role") == "cond":
                            g.add_edge(node, child, **edge)
                            break
        _after_build(change)
    elif name == "always-not-comparable":
        import check_c_graph
        facts = check_c_graph.facts_from_graph

        def patched(g, origin):
            functions = facts(g, origin)
            for function in functions or ():
                function["incomparable"] = [check_c_graph.REORDERED]
            return functions
        check_c_graph.facts_from_graph = patched
    elif name == "inline-as-external":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("inline_definition"):
                    data["inline_definition"] = False
        _after_build(change)
    elif name == "weak-as-strong":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("weak"):
                    data["weak"] = False
        _after_build(change)
    elif name == "macro-stack-empty":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("macro_stack"):
                    data["macro_stack"] = []
                    data["from_macro"] = []
        _after_build(change)
    elif name == "expansion-line-is-spelling":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("macro_stack") and data.get("spelling_file") == data["file"]:
                    data["line"] = data["spelling_line"]
        _after_build(change)
    elif name == "drop-inactive-branches":
        from orionparser.graph import variants
        original = variants.build_all_variants

        def build_all_variants(*args, **kwargs):
            g = original(*args, **kwargs)
            g.remove_nodes_from([n for n, d in list(g.nodes(data=True)) if not d.get("active", True)])
            return g
        variants.build_all_variants = build_all_variants
    elif name == "select-ignores-conditions":
        from orionparser.graph import variants
        original = variants.select_config

        def select_config(graph, *args, **kwargs):
            graph = graph.copy()
            for _, data in graph.nodes(data=True):
                data.pop("variant_constraints", None)
            for _, _, data in graph.edges(data=True):
                data.pop("variant_constraints", None)
            return original(graph, *args, **kwargs)
        variants.select_config = select_config
    elif name == "pp-recursion-relaxed":
        from orionparser.languages.c.cpp import preprocessor as pp
        original = pp._Run.enter_macro

        def enter_macro(self, m, t):
            r = original(self, m, t)
            relaxed = self.__dict__.setdefault("_relaxed", set())
            if r and m.name not in relaxed:
                relaxed.add(m.name)
                m.disabled = False
            return r
        pp._Run.enter_macro = enter_macro
    elif name == "pp-no-arg-preexpansion":
        from orionparser.languages.c.cpp import preprocessor as pp

        def expand_arg(self, a):
            a.expanded = list(a.first)
            return a.expanded
        pp._Run.expand_arg = expand_arg
    elif name == "pp-if-no-unsigned-promotion":
        from orionparser.languages.c.cpp import expr
        original = expr.Evaluator.apply
        expr.Evaluator.apply = lambda self, o, left, right, tok: original(self, o, (left[0], False),
                                                                          (right[0], False), tok)
    elif name == "pp-elif-always-evaluated":
        from orionparser.languages.c.cpp import preprocessor as pp
        original = pp._Run.do_elif

        def do_elif(self, b, toks):
            if b.ifs and b.ifs[-1].skip_elses and not b.ifs[-1].was_skipping:
                b.ifs[-1].skip_elses = False
            return original(self, b, toks)
        pp._Run.do_elif = do_elif
    elif name == "pp-guard-skip-always":
        from orionparser.languages.c.cpp import preprocessor as pp
        original = pp._Run.push_file

        def push_file(self, host, spelled, sysp, parent_ref, include_line, dir_, is_include):
            seen = self.__dict__.setdefault("_pushed", set())
            if is_include and host in seen:
                return None
            seen.add(host)
            return original(self, host, spelled, sysp, parent_ref, include_line, dir_, is_include)
        pp._Run.push_file = push_file
    elif name == "pp-line-marker-plus-one":
        from orionparser.languages.c.cpp import output
        original = output.Printer.print_line
        output.Printer.print_line = lambda self, name, line, *a, **k: original(self, name, line + 1 if line > 0 else line,
                                                                               *a, **k)
    elif name == "recorded-call-line-def":
        from orionparser.languages.c import recorded
        original = recorded.Recorded.visible_start

        def visible_start(token):
            if token.expansion and token.expansion[0].def_line:
                e = token.expansion[0]
                return e.call_ref, e.def_line, e.call_col
            return original(token)
        recorded.Recorded.visible_start = staticmethod(visible_start)
    elif name == "from-arg-flipped":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("macro_stack"):
                    data["from_arg"] = not data.get("from_arg")
        _after_build(change)
    elif name == "select-ignores-nesting":
        from orionparser.graph import variants
        original = variants.select_config

        def select_config(graph, *args, **kwargs):
            graph = graph.copy()
            groups = graph.graph["variants"]["groups"]
            nested = {gk for gk, m in groups.items() if m.get("context")}
            for data in [d for _, d in graph.nodes(data=True)] + [d for _, _, d in graph.edges(data=True)]:
                constraints = data.get("variant_constraints") or {}
                if nested & set(constraints):
                    data.pop("variant_constraints")        # the nested branch's elements: always there
            return original(graph, *args, **kwargs)
        variants.select_config = select_config
        # …and does not notice that those nodes have no tokens in the configuration (else it would refuse and
        # the entry point would preprocess again: an equivalent mutation)
        places = variants._replace_places

        def _replace_places(graph, unit, kept, node_attrs, reasons):
            places(graph, unit, kept, node_attrs, reasons)
            reasons[:] = [r for r in reasons if "トークン" not in r]
        variants._replace_places = _replace_places
    elif name == "entry-default-when-refused":
        from orionparser.graph import variants
        variants._analyze_again = lambda full, defines, undefines=None: variants.select_config(
            full, full.graph["variants"]["settings"]["defines"])
    elif name == "extension-node-dropped":
        def change(g):
            for node, data in list(g.nodes(data=True)):
                if data["kind"] == M.OPE and "__extension__" in (data.get("op"), data.get("name")):
                    parents = [(u, d) for u, _, d in g.in_edges(node, data=True) if d["layer"] == M.AST]
                    children = [(v, d) for _, v, d in g.out_edges(node, data=True) if d["layer"] == M.AST]
                    g.remove_node(node)
                    for (u, du), (v, _) in zip(parents, children):
                        g.add_edge(u, v, **du)            # the operand takes the operator's place
        _after_build(change)
    elif name == "member-at-base":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.USE and any(d["layer"] == M.AST and d.get("role") == "member"
                                                 for _, _, d in g.in_edges(node, data=True)):
                    parent = next(u for u, _, d in g.in_edges(node, data=True) if d["layer"] == M.AST)
                    data["line"], data["col"] = g.nodes[parent]["line"], g.nodes[parent]["col"]
        _after_build(change)
    elif name == "excess-shifted":
        def change(g):
            for node, data in list(g.nodes(data=True)):
                if data.get("excess"):
                    parent = next((u for u, _, d in g.in_edges(node, data=True) if d["layer"] == M.AST), None)
                    if parent is None:
                        continue
                    index = next(d.get("index", 0) for u, _, d in g.in_edges(node, data=True) if d["layer"] == M.AST)
                    before = [v for _, v, d in g.out_edges(parent, data=True)
                              if d["layer"] == M.AST and d.get("index") == index - 1]
                    if before:
                        data.pop("excess")
                        g.nodes[before[0]]["excess"] = True
                        return
        _after_build(change)
    elif name == "semantic-order-kept":
        def change(g):
            for _, data in g.nodes(data=True):
                data.pop("overridden", None)
            items = sorted((d["line"], d["col"], n) for n, d in g.nodes(data=True) if "semantic_index" in d)
            for _, _, node in items:
                g.nodes[node]["semantic_index"] = sorted(g.nodes[node]["semantic_index"])
            for parent in {u for _, _, n in items for u, _, d in g.in_edges(n, data=True) if d["layer"] == M.AST}:
                kids = sorted((g.nodes[v]["line"], g.nodes[v]["col"], v) for _, v, d in g.out_edges(parent, data=True)
                              if d["layer"] == M.AST and "semantic_index" in g.nodes[v])
                for position, (_, _, v) in enumerate(kids):
                    g.nodes[v]["semantic_index"] = [position]
        _after_build(change)
    elif name == "vla-size-dropped":
        def change(g):
            for u, v, k, d in list(g.edges(keys=True, data=True)):
                if d["layer"] == M.AST and d.get("role") == "size":
                    g.remove_edge(u, v, k)
        _after_build(change)
    elif name == "sizeof-plus-one":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.size_align

        def size_align(self, ct, dims=(), depth=0):
            found = original(self, ct, dims, depth)
            if isinstance(found, tuple) and found and isinstance(found[0], int) and depth == 0:
                return (found[0] + 1,) + tuple(found[1:])
            return found
        c_constant.Evaluator.size_align = size_align
    elif name == "case-value-off":
        def change(g):
            for _, data in g.nodes(data=True):
                if data["kind"] == M.SEL and data.get("type") == "case" and isinstance(data.get("value"), int):
                    data["value"] += 1
        _after_build(change)
    elif name == "constant-unsolved":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.evaluate

        def evaluate(self, e, depth=0):
            if isinstance(e, dict) and e.get("type") in ("UnaryExpression", "SizeofExpression") and \
                    "sizeof" in str(e.get("operator", "")) + str(e.get("type")):
                return None
            return original(self, e, depth)
        c_constant.Evaluator.evaluate = evaluate
    elif name == "line-splice-place":
        from orionparser.languages.c import recorded
        recorded.Recorded.lexer_place = lambda self, key, line, col: (line, col)
    elif name == "asm-outputs-read":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.asm_statement

        def asm_statement(self, s):
            node = original(self, s)
            outputs = {v for u, v, d in self.edges if u == node and d.get("role") == "output"}
            for use in outputs:
                if self.nodes[use]["kind"] == M.USE:
                    self.nodes[use]["access"] = "read"
            for u, _, d in self.edges:
                if u in outputs and d["layer"] == M.REF:
                    d["access"] = "read"
            return node
        c_builder.CGraphBuilder.asm_statement = asm_statement
    elif name == "asm-qualified-dropped":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.statement

        def statement(self, s):
            if s["type"] == "GNUAsmStatement" and s.get("qualifiers"):
                s.clear()           # erased, as before the asm statement was parsed: an empty statement
                s.update({"type": "ExpressionStatement", "expression": None})
            return original(self, s)
        c_builder.CGraphBuilder.statement = statement
    elif name == "asm-label-anywhere":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.at_declarator_end = staticmethod(lambda parser: True)
    elif name == "asm-operands-unchecked":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.check_asm = lambda self, body: None
    elif name == "configs-rejected":
        from orionparser.graph import variants
        from orionparser.languages.c import source_map
        original = source_map.analyze_c_unit
        select = variants.graph_for_config

        def analyze_c_unit(path, *args, defines=(), edit_preprocessed=None, **kwargs):
            if not defines:
                return original(path, *args, defines=defines, edit_preprocessed=edit_preprocessed, **kwargs)

            def edit(text):
                if edit_preprocessed is not None:
                    edit_preprocessed(text)
                raise ValueError(f"{path}:1:1: injected rejection")
            return original(path, *args, defines=defines, edit_preprocessed=edit, **kwargs)

        def graph_for_config(graph, defines, *args, **kwargs):
            if defines:
                raise ValueError("injected rejection")
            return select(graph, defines, *args, **kwargs)
        source_map.analyze_c_unit = analyze_c_unit
        variants.graph_for_config = graph_for_config
    elif name == "asm-constraints-unchecked":
        from orionparser.languages.c import pipeline
        pipeline._output_constraint = lambda text: {"readwrite": text[:1] == "+", "early": False,
                                                     "register": True, "memory": False}
        pipeline._input_constraint = lambda text, outputs, names: None
    elif name == "columns-in-bytes":
        from pathlib import Path as _Path

        def change(g):
            root = _Path(g.graph.get("root") or ".")
            lines = {}
            for _, data in g.nodes(data=True):
                col, line = data.get("col"), data.get("line")
                if not col or not line or not data.get("file"):
                    continue
                if data["file"] not in lines:
                    path = _Path(data["file"]) if _Path(data["file"]).is_absolute() else root / data["file"]
                    try:
                        lines[data["file"]] = path.read_text(encoding="utf-8").split(chr(10))
                    except OSError:
                        lines[data["file"]] = None
                text = lines[data["file"]]
                if text and 0 < line <= len(text):
                    data["col"] = len(text[line - 1][:col - 1].encode("utf-8")) + 1
        _after_build(change)
    elif name == "block-extern-as-global":
        from orionparser.graph import c_builder
        declare_var = c_builder.CGraphBuilder.declare_var

        def patched(self, name, info, chain, item):
            node = declare_var(self, name, info, chain, item)
            if self.fn is not None and self.block_decls.get(node):
                self.block_decls[node].pop()          # no decl_place: the old behaviour
            return node
        c_builder.CGraphBuilder.declare_var = patched
    elif name == "error-column-preprocessed":
        from orionparser.languages.c import source_map
        source_map._recorded_error_message = lambda result, error, message: message
    elif name == "strict-accepts-extensions":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.require_gnu = lambda self, offset, what: None
    elif name == "extension-silences-nothing":
        from orionparser.languages.c import pipeline
        original = pipeline.CGrammar.pedantic_silenced

        def silenced(self, offset):
            flags = getattr(self, "marker_flags", None) or []
            import bisect
            at = bisect.bisect_right(flags, (offset, 2)) - 1
            return at >= 0 and bool(flags[at][1])     # system headers only
        pipeline.CGrammar.pedantic_silenced = silenced
    elif name == "literal-checks-off":
        from orionparser.languages.c import lexer
        original_number = lexer.numeric_literal
        lexer.numeric_literal = lambda text: (None, original_number(text)[1])
        lexer.literal_problems = lambda spelling: []
    elif name == "type-specifiers-unchecked":
        from orionparser.languages.c import declarations

        def add(self, state, spec, offset):
            name = declarations._type_spec_name(spec)
            slot = "width" if name in ("short", "long") else "sign" if name in ("signed", "unsigned") else \
                "complex" if name in ("_Complex", "_Imaginary") else "type"
            state[slot] = (name, offset)
        declarations.DeclarationRules.add_type_specifier = add
        declarations.DeclarationRules.finish_type_specifiers = lambda self, state: None
    elif name == "semantic-checks-off":
        from orionparser.graph import c_checks
        c_checks.SemanticChecks.reject = lambda self, offset, message, pedantic=False: None
    elif name == "undeclared-accepted":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.undeclared = lambda self, token: None
    elif name == "gnu-pedwarns-fatal":
        from orionparser.languages.c import preprocess
        original = preprocess.OrionCpp.preprocess

        def preprocess_pedantic(self, path, **kwargs):
            if not kwargs.get("pedantic"):
                kwargs["pedantic"] = True
            return original(self, path, **kwargs)
        preprocess.OrionCpp.preprocess = preprocess_pedantic
    elif name == "noreturn-ignored":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.noreturn_callee = lambda self, name, target, arguments: False
    elif name == "constant-conditions-kept":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.known_condition = lambda self, expression, own=1: None
    elif name == "static-init-reaches":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.declare_var

        def declare_var(self, name, info, chain, item):
            node = original(self, name, info, chain, item)
            if self.fn is not None and item.get("initializer") is not None and node in self.fn.locals:
                self.fn.var_init.add(node)
            return node
        c_builder.CGraphBuilder.declare_var = declare_var
    elif name == "lenient-by-default":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.implicit_int_allowed = lambda self: getattr(self, "gnu_extensions", False)
        original = pipeline.CGrammar.undeclared

        def undeclared(self, token):
            saved = getattr(self, "lenient", False)
            self.lenient = True
            try:
                return original(self, token)
            finally:
                self.lenient = saved
        pipeline.CGrammar.undeclared = undeclared
    elif name == "main-unchecked":
        from orionparser.graph import c_checks
        c_checks.SemanticChecks.check_main = lambda self, info, chain, declarator: None
    elif name == "lenient-ignored":
        from orionparser.languages.c import pipeline, source_map
        pipeline.CGrammar.implicit_int_allowed = lambda self: bool(self.tolerant and
                                                                   getattr(self, "gnu_extensions", False))
        original = source_map._analyze_c_unit

        def analyze(*args, **kwargs):
            kwargs["lenient"] = False
            return original(*args, **kwargs)
        source_map._analyze_c_unit = analyze
    elif name == "same-construct-unseen":
        from orionparser.languages.c import pipeline
        pipeline.completion = lambda parser, states, limit=400: None
    elif name == "edited-places-unmapped":
        from orionparser.languages.c import source_map
        mapped, analyze = source_map._recorded_error_message, source_map._analyze_c_unit
        looking = []

        def recorded(result, error, message):
            return message if looking else mapped(result, error, message)

        def analyze_unit(*args, **kwargs):       # (the fault of audit4's item C: an edit that only looks)
            looking.append(kwargs.get("edit_preprocessed") is not None)
            if not looking[-1]:
                looking.pop()
                return analyze(*args, **kwargs)
            try:
                return analyze(*args, **kwargs)
            finally:
                looking.pop()
        source_map._recorded_error_message = recorded
        source_map._analyze_c_unit = analyze_unit
    elif name == "int-conversion-accepted":
        from orionparser.graph import c_types
        original = c_types.TypeChecks.type_reject
        c_types.TypeChecks.type_reject = lambda self, offset, message, level="error": None             if "integer conversion" in message else original(self, offset, message, level)
    elif name == "pointer-qualifiers-ignored":
        from orionparser.graph import c_types
        original = c_types.TypeChecks.check_pointer_conversion
        c_types.TypeChecks.check_pointer_conversion = lambda self, dst, src, offset, what: original(
            self, ("p", c_types.unqual(dst[1]), dst[2]), ("p", c_types.unqual(src[1]), src[2]), offset, what)
    elif name == "redeclarations-unchecked":
        from orionparser.graph import c_types
        c_types.TypeChecks.check_function_redeclaration = lambda self, *a, **k: None
        c_types.TypeChecks.check_variable_redeclaration = lambda self, *a, **k: False
    elif name == "declaration-constraints-off":
        from orionparser.graph import c_decls
        for method in ("check_declarator_shape", "check_object_type", "check_member", "check_flexible_members",
                       "check_constant_initializer", "check_designators", "check_generic", "check_alignas",
                       "check_atomic_specifier", "check_tag", "check_sizeof_complete", "finish_checks"):
            setattr(c_decls.DeclChecks, method, lambda self, *a, **k: None)
    elif name == "semicolon-at-next-token":
        from orionparser.languages.c import pipeline
        for value in vars(pipeline).values():
            if isinstance(value, type) and hasattr(value, "expected_after_previous"):
                value.expected_after_previous = lambda self, token: None
                value.after_previous_error = lambda self, offset, message: self.error(offset, message)
    elif name == "prototypes-not-required":
        from orionparser.languages.c import pipeline
        for value in vars(pipeline).values():
            if isinstance(value, type) and hasattr(value, "require_prototype"):
                value.require_prototype = lambda self, offset: None
    elif name == "builtin-arguments-unchecked":
        from orionparser.graph import c_decls
        from orionparser.languages.c import pipeline
        c_decls.DeclChecks.check_builtin_arguments = lambda self, e: None
        pipeline._implicitly_declared = lambda name: name in pipeline._IMPLICIT_NAMES or name.startswith(
            pipeline._IMPLICIT_PREFIXES)
    elif name == "const-objects-unfolded":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.note_const_object = lambda self, node, info, chain, init, ct: None
    elif name == "cfg-tautologies-unpruned":
        from orionparser.graph import c_constant
        c_constant.Evaluator.try_bool = lambda self, e, wrapped: None if e is None else self._bool_no_cache(e, wrapped)
        for check in ("_incorrect_logic", "_incorrect_equality", "_incorrect_relational", "_incorrect_bitwise_or"):
            setattr(c_constant.Evaluator, check, lambda self, e: None)
    elif name == "dfg-unreachable-defs":
        from orionparser.graph import c_builder
        c_builder._Flow.reachable = lambda self: set(self.order)
    elif name == "gnu-designators-rejected":
        from orionparser.languages.c import declarations

        def gnu_designation(self, p):
            raise self.error(p.lexpos(2) if len(p) == 4 else p.lexpos(3), "unexpected token")
        declarations.DeclarationRules.gnu_designation = gnu_designation
    elif name == "star-error-old-places":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.star_parameter_offset = lambda self, parameters, fallback: fallback
    elif name == "kr-undeclared-late":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.undeclared_kr_parameter = lambda self, offset: None
    elif name == "kr-param-unplaced":
        from orionparser.languages.c import declarations
        declarations.DeclarationRules.place_identifier = lambda self, name_, offset: None
    elif name == "pp-gcc-pedwarns":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.warn

        def warn(self, at, message, severity="warning", pedantic=False):
            if self.clang and message in ("integer overflow in preprocessor expression",
                                          "multi-character character constant"):
                severity = "pedwarn"
            return original(self, at, message, severity, pedantic)
        preprocessor._Run.warn = warn
    elif name == "pp-errors-first":
        from orionparser.languages.c import source_map
        source_map._error_before_preprocessing_error = lambda *args, **kwargs: None
    elif name == "implicit-int-at-start":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.defer_implicit_int = lambda self: False
    elif name == "cache-key-drops-false":
        from orionparser.graph import cache
        key = cache.cache_key

        def cache_key(path, include_dirs=(), defines=(), root=None, **options):
            return key(path, include_dirs, defines, root, **{n: v for n, v in options.items() if v})
        cache.cache_key = cache_key
    elif name == "cache-probes-ignored":
        from orionparser.graph import cache
        cache.probed = lambda unit: ([], [])
    elif name == "shift-count-unsolved":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.evaluate

        def evaluate(self, e, depth=0):
            if isinstance(e, dict) and e.get("type") == "BinaryExpression" and e.get("operator") in ("<<", ">>"):
                count = original(self, e["right"], depth + 1)
                if isinstance(count, c_constant.Int) and not 0 <= count.value < 32:
                    return None
            return original(self, e, depth)
        c_constant.Evaluator.evaluate = evaluate
    elif name == "json-columns-bytes":
        import c_clang_oracle
        c_clang_oracle.char_place = lambda at, col: (at[1], col)
    elif name == "implicit-func-unresolved":
        from orionparser.graph import c_builder
        from orionparser.graph import model as M_
        c_builder.CGraphBuilder.implicit_func = lambda self, name_, callee: self.unresolved_named(
            M_.WHAT_CALLEE, name_, callee, M_.REASON_IMPLICIT)
    elif name == "implicit-places-dropped":
        def change(g):
            for _, data in g.nodes(data=True):
                data.pop("implicit_at", None)
        _after_build(change)
    elif name == "fn-body-after-previous":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.reading_function_declarator = staticmethod(lambda parser: False)
    elif name == "generic-controlling-evaluated":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.generic_selected = lambda self, e: None
    elif name == "layout-attributes-ignored":
        from orionparser.graph import c_layout
        c_layout.LayoutAttributes.record_layout_attrs = lambda self, node, spec: None
        c_layout.LayoutAttributes.member_layout_attrs = lambda self, *args: None
    elif name == "multichar-as-char":
        from orionparser.graph import c_constant
        original = c_constant._char_units
        c_constant._char_units = lambda raw: (original(raw) or [])[-1:] or None
    elif name == "float-ice-accepted":
        from orionparser.graph import c_checks
        c_checks.SemanticChecks.floating_rules = staticmethod(lambda: False)
    elif name == "vla-bounds-unfolded":
        from orionparser.graph import c_decls
        c_decls.DeclChecks.bound_value = lambda self, size: (
            "?" if self.vla_bound(size) else self.constant(size))
    elif name == "init-extensions-unchecked":
        from orionparser.graph import c_decls
        c_decls.DeclChecks.init_extension = lambda self, element, message: None
    elif name == "va-opt-not-stringified":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor._Run.stringifies_va_opt = lambda self, variadic, t: False
    elif name == "c23-attributes-rejected":
        from orionparser.languages.c import system_headers
        system_headers._c23_attribute_groups = lambda tokens, extensions: iter(tokens)
    elif name == "c23-attributes-unchecked":
        from orionparser.languages.c import pipeline

        def c23_attributes(self, token, following, tokens, parser, previous):
            nxt = following if following is not None else next(tokens, None)
            while nxt is not None and nxt.type == "C23_ATTRIBUTE":
                nxt = next(tokens, None)
            if not getattr(self, "gnu_extensions", False):
                raise self.error(token.lexpos, "[[]] attributes are a C23 extension")
            return nxt, tokens
        pipeline.CGrammar.c23_attributes = c23_attributes
    elif name == "strict-gcc-macros":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor.clang_triple = lambda profile: None
    elif name == "gnu-oracle-clang-macros":
        import c_gnu_pp_oracle
        c_gnu_pp_oracle.clang_only_macros = lambda flags: []
        c_gnu_pp_oracle.same_preprocessing = lambda path, flags, text: c_gnu_pp_oracle.clang_text(path, flags) \
            is not None
    elif name == "elifdef-unreported":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor._Run._c23_conditional = lambda self, b, nt: None
    elif name == "kr-undeclared-first-first":
        from orionparser.languages.c import declarations
        declarations.DeclarationRules.kr_report_order = staticmethod(lambda parameters: iter(parameters))
    elif name == "stray-character-lexical":
        from orionparser.languages.c import pipeline

        def t_error(self, token):
            raise self.error(token.lexpos, f"unexpected character {token.value[0]!r}")
        pipeline.CGrammar.t_error = t_error
    elif name == "pragma-error-gcc-place":
        from orionparser.languages.c.cpp import preprocessor

        def pragma_gcc_error(self, rest, ref, line, b):
            msg = rest[2].text[1:-1] if len(rest) > 2 and rest[2].kind == preprocessor.STRING else ""
            self.error(rest[2] if len(rest) > 2 else rest[1], msg)
        preprocessor._Run.pragma_gcc_error = pragma_gcc_error
    elif name == "embedded-directive-at-hash":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.warn

        def warn(self, at, message, severity="warning", pedantic=False):
            if message.startswith("embedding a directive") and getattr(self, "buf", None) is not None \
                    and self.buf.cur:
                at = self.buf.cur[0]
            return original(self, at, message, severity, pedantic)
        preprocessor._Run.warn = warn
    elif name == "order-by-place":
        from orionparser.languages.c import source_map
        source_map._trigger_index = lambda result, error: None
    elif name == "macro-args-gcc-place":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.error

        def error(self, at, message, fatal=False, clang_at=None):
            if "arguments, but takes just" in message or message.startswith("missing binary operator"):
                clang_at = None
            return original(self, at, message, fatal, clang_at)
        preprocessor._Run.error = error
    elif name == "implicit-per-block":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.push

        def push(self, compound=False):
            return original(self, False)
        c_builder.CGraphBuilder.push = push
    elif name == "stmt-expr-unfolded":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.statement_expression

        def statement_expression(self, e, depth):
            items = e["body"]["items"]
            return original(self, e, depth) if len(items) == 1 else None
        c_constant.Evaluator.statement_expression = statement_expression
    elif name == "lenient-library-noreturn":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.noreturn_callee

        def noreturn_callee(self, name_, target, arguments):
            return name_ in c_builder._NORETURN_NAMES or original(self, name_, target, arguments)
        c_builder.CGraphBuilder.noreturn_callee = noreturn_callee
    elif name == "attribute-line-ignored":
        from orionparser.languages.c import pipeline
        pipeline._attributes_begin_declarations = lambda grammar: None
    elif name == "fallthrough-unchecked":
        from orionparser.graph import c_builder
        c_builder._Flow.check_fallthroughs = lambda self: None
    elif name == "noreturn-type-ignored":
        from orionparser.graph import c_builder
        c_builder.fn_noreturn = lambda t: False
    elif name == "noreturn-distribution-outermost":
        from orionparser.graph import c_types

        def mark_noreturn(t, chain):
            index = next((i for i in range(len(chain) - 1, -1, -1)
                          if chain[i]["type"] not in ("PointerDeclarator", "ArrayDeclarator")), None)
            if index is not None:
                return c_types._rebuild(t, index, c_types.set_noreturn)
            return c_types._rebuild(t, len(chain), c_types._unwrap_noreturn)
        c_types.mark_noreturn = mark_noreturn
    elif name == "fixed-enum-base-ignored":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.enum_base_colon = lambda self, parser, following: False
    elif name == "fixed-enum-type-ignored":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.set_fixed_enum

        def set_fixed_enum(self, node, name):
            original(self, node, name)
            self.enum_fixed.pop(node, None)
        c_builder.CGraphBuilder.set_fixed_enum = set_fixed_enum
    elif name == "param-shapes-unchecked":
        from orionparser.graph import c_decls
        c_decls.DeclChecks.check_parameter_shapes = lambda self, chain, definition=None, depth=0, names=False: None
    elif name == "nested-definition-unreported":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.nested_function_definition = staticmethod(lambda stack: False)
    elif name == "ucn-paste-expanded":
        from orionparser.languages.c import source_map
        source_map._raw_ucn_offsets = lambda result: frozenset()
    elif name == "implicit-not-previous":
        from orionparser.graph import c_types
        c_types.TypeChecks.check_implicit_redeclaration = lambda self, *a, **k: None
    elif name == "typo-immediate":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.pending_in_progress = lambda self, offset: False
    elif name == "asm-lvalue-unchecked":
        from orionparser.graph import c_types
        c_types.TypeChecks.check_asm_operands = lambda self, s: None
        c_types.TypeChecks.check_asm_clobbers = lambda self, s: None
    elif name == "pragma-once-by-path":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor._Run._once_copy = lambda self, native, key: False
    elif name == "c90-skip-comment-ignored":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor._Run.c90_skipped_line = lambda self, b, hit, record: False
    elif name == "raw-string-cleaned":
        from orionparser.languages.c.cpp import lexer
        lexer._raw_string_as_written = lambda *a, **k: None
    elif name == "comment-trigraph-escape-ignored":
        from orionparser.languages.c.cpp import clang_lex
        original = clang_lex.comment_diagnostics
        clang_lex.comment_diagnostics = lambda raw, trigraphs=True: original(raw, False)
    elif name == "comment-utf8-unchecked":
        from orionparser.languages.c.cpp import clang_lex
        original = clang_lex.comment_diagnostics
        clang_lex.comment_diagnostics = lambda raw, trigraphs=True: [
            x for x in original(raw, trigraphs) if x[2] != "invalid UTF-8 in comment"]
    elif name == "comment-diags-in-skipped-groups":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.extras_upto
        preprocessor._Run.extras_upto = lambda self, b, line, col, drop=False: original(self, b, line, col, False)
    elif name == "comment-diags-at-line-read":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.next_line

        def next_line(self):
            more = original(self)
            b = self.buf
            if more and b is not None and b.xs is not None and b.cur_index >= 0:
                self.extras_line(b, b.cur_index)
            return more
        preprocessor._Run.next_line = next_line
    elif name == "literal-bytes-as-characters":
        from orionparser.languages.c import lexer
        lexer._undecodable = lambda ch: False
    elif name == "string-kind-per-token":
        from orionparser.languages.c import lexer
        lexer.LexicalRules.string_kind = lambda self, token: None
    elif name == "stray-bytes-passed":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor.Preprocessor.__init__

        def __init__(self, *args, **kwargs):
            original(self, *args, **kwargs)
            self.invalid_utf8 = False
        preprocessor.Preprocessor.__init__ = __init__
    elif name == "if-char-bytes-unchecked":
        from orionparser.languages.c.cpp import expr
        original = expr.char_value
        expr.char_value = lambda text, types, warn: original(
            "".join("x" if "\udc80" <= c <= "\udcff" else c for c in text), types, warn)
    elif name == "pp-literals-unchecked":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor._Run._clang_literal = lambda self, s, at=None: True
    elif name == "splice-places-ignored":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor.token_char_place = lambda token, inside: None
    elif name == "stringized-places-at-argument":
        from orionparser.languages.c import source_map
        source_map._stringized_inside = lambda token, inside: False
    elif name == "linemarker-leave-unchecked":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.do_linemarker

        class _Any(str):
            def __ne__(self, other):
                return False

        def do_linemarker(self, b, toks):
            if not self.clang:
                self.lm_frames.append(preprocessor._Frame("fake", b, _Any(""), b.ref.sysp, 0, None))
                try:
                    return original(self, b, toks)
                finally:
                    if self.lm_frames and isinstance(self.lm_frames[-1].presumed, _Any):
                        self.lm_frames.pop()
            return original(self, b, toks)
        preprocessor._Run.do_linemarker = do_linemarker
    elif name == "linemarker-clang-as-gnu":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.do_linemarker

        def _linemarker_clang(self, b, toks):
            self.clang = False
            try:
                return original(self, b, toks)
            finally:
                self.clang = True
        preprocessor._Run._linemarker_clang = _linemarker_clang
    elif name == "unterminated-args-after-token":
        from orionparser.languages.c.cpp import preprocessor
        original = preprocessor._Run.lex_token

        def lex_token(self):
            previous = self.cur
            t = original(self)
            if t is preprocessor._EOF_BUF and previous is not None and previous.kind != preprocessor.EOF:
                self.cur = self._after(previous)
            return t
        preprocessor._Run.lex_token = lex_token
    elif name == "gnu-inline-as-c99":
        from orionparser.graph import c_builder
        c_builder._inline_externally_visible = lambda flags: any(not f[0] or f[1] for f in flags)
    elif name == "cache-once-unstamped":
        from orionparser.graph import cache
        cache.recorded_stamps = lambda unit: []
    elif name == "cache-clock-ignored":
        from orionparser.graph import cache
        original = cache._deps_fresh

        def _deps_fresh(meta, mode=None):
            meta = dict(meta)
            meta.pop("clock", None)
            return original(meta, mode)
        cache._deps_fresh = _deps_fresh
    elif name == "cache-probes-case-blind":
        import os as _os
        from orionparser.languages.c.cpp import preprocessor
        preprocessor.file_found = lambda host, sysroot=None: _os.path.isfile(host)
    elif name == "gnu-view-line-strict":
        import c_gnu_pp_oracle
        original = c_gnu_pp_oracle.gnu_cpp

        def gnu_cpp(path, include_dirs=None, options=(), quote_dirs=(), args=()):
            return original(path, include_dirs, options, quote_dirs, [a for a in args if "__ORION_BUILTIN__" not in a])
        c_gnu_pp_oracle.gnu_cpp = gnu_cpp
    elif name == "gnu-view-ignored":
        from pathlib import Path as _Path
        import c_gnu_pp_oracle
        c_gnu_pp_oracle.gnu_view = lambda path, flags, include_dirs=(), options=(): ("same", _Path(path))
    elif name == "cache-key-env-blind":
        import os as _os
        from orionparser.graph import cache
        original = cache.cache_key

        def cache_key(path, include_dirs=(), defines=(), root=None, **options):
            saved = _os.environ.pop("ORION_CLANG_TARGET", None)
            here = _os.getcwd()
            try:
                _os.chdir(_os.path.dirname(_os.path.abspath(str(path))))
                key, material = original(_os.path.abspath(str(path)), include_dirs, defines, root, **options)
                return key, material
            finally:
                _os.chdir(here)
                if saved is not None:
                    _os.environ["ORION_CLANG_TARGET"] = saved
        cache.cache_key = cache_key
    elif name == "switch-case-not-hunted":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator._case_labels
        c_constant.Evaluator._case_labels = staticmethod(
            lambda body: [x for x in original(body) if body.get("type") == "CompoundStatement"
                          and any(x is item or x is getattr(item, "get", lambda k: None)("body")
                                  for item in body["items"])])
    elif name == "project-drops-false":
        from orionparser.graph import project
        original = project._build_one

        def _build_one(job):
            path, options, root, use_cache, cache_dir = job
            options = {k: v for k, v in options.items() if v}
            return original((path, options, root, use_cache, cache_dir))
        project._build_one = _build_one
    elif name == "address-fold-off":
        from orionparser.graph import c_checks
        original = c_checks.SemanticChecks.ice_problem

        def ice_problem(self, e, boolean=False):
            found = original(self, e, boolean)
            if found == "fold":
                self.ice_error_at = self.fold_at
                return "error"
            return found
        c_checks.SemanticChecks.ice_problem = ice_problem
    elif name == "builtins-unevaluated":
        from orionparser.graph import c_constant_builtins
        c_constant_builtins._builtin = lambda ev, name, e, args, depth: None
    elif name == "builtin-calls-ice":
        from orionparser.graph import c_checks
        c_checks.SemanticChecks._eval_in_ice = lambda self, e: "ice"
    elif name == "literal-length-unknown":
        from orionparser.graph import c_constant
        c_constant.Evaluator.list_length = lambda self, elements, ct, dims: None
    elif name == "vector-mode-ignored":
        from orionparser.graph import c_layout
        c_layout.LayoutAttributes.typed_by_attributes = lambda self, ct, *rest: ct
    elif name == "float-formats-as-double":
        from orionparser.graph import c_float
        original = c_float.round_to
        c_float.round_to = lambda r, fmt: original(r, "double")
    elif name == "complex-division-naive":
        from orionparser.graph import c_float
        original = c_float.complex_binary

        def complex_binary(op, left, right, left_real, right_real, fmt):
            if op != "/":
                return original(op, left, right, left_real, right_real, fmt)
            (a, b), (c, d) = left, right
            F = c_float
            den = F.add(F.mul(c, c, fmt), F.mul(d, d, fmt), fmt)
            return (F.div(F.add(F.mul(a, c, fmt), F.mul(b, d, fmt), fmt), den, fmt),
                    F.div(F.add(F.mul(b, c, fmt), F.mul(a, d, fmt), fmt, negate_b=True), den, fmt))
        c_float.complex_binary = complex_binary
    elif name == "ub-ignored-in-ice":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.fold

        def fold(self, e, constant=False):
            found = original(self, e, constant)
            self.last_ub = False
            return found
        c_constant.Evaluator.fold = fold
    elif name == "pedantic-before-sema":
        from orionparser.languages.c import source_map
        original = source_map._semantic_error_before

        def _semantic_error_before(error, *args):
            if getattr(error, "pedantic", False):
                return None
            return original(error, *args)
        source_map._semantic_error_before = _semantic_error_before
    elif name == "prototype-bounds-unbuilt":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.prototype_bounds = lambda self, func, name, parameters: []
    elif name == "nested-parameter-bounds-skipped":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.parameter_bounds = lambda self, owner, parameters, path, index: index
    elif name == "kr-names-visible":
        from orionparser.languages.c import pipeline

        def name_binding(self, name, stack):
            for symbol in reversed(stack):
                if hasattr(symbol, "scope") and name in symbol.scope:
                    return symbol.scope[name]
            return self.file_scope.get(name, name in self.assumed_types)

        def is_declared(self, name, stack):
            for symbol in reversed(stack):
                if hasattr(symbol, "scope") and name in symbol.scope:
                    return True
            return name in self.file_scope or name in self.assumed_types
        pipeline.CGrammar.name_binding = name_binding
        pipeline.CGrammar.is_declared = is_declared
    elif name == "hexfloat-overflow-crash":
        from orionparser.graph import c_builder
        original = c_builder._number

        def _number(raw):
            text = raw.rstrip("uUlL")
            if text[:2] in ("0x", "0X") and ("." in text or "p" in text.lower()):
                return float.fromhex(raw.rstrip("fFlLqQ"))
            return original(raw)
        c_builder._number = _number
    elif name == "q-suffix-unread":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.floating_literal
        c_constant.Evaluator.floating_literal = lambda self, raw: None if raw[-1:] in "qQ" else original(self, raw)
    elif name == "literal-rank-by-width":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.integer_literal

        def integer_literal(self, raw):
            found = original(self, raw)
            if found is None:
                return None
            return found[0], c_constant._int_name(found[0])
        c_constant.Evaluator.integer_literal = integer_literal
    elif name == "string-prefix-first-piece":
        from orionparser.graph import c_constant
        c_constant.string_prefix = lambda parts: parts[0][:parts[0].index('"')] if parts and '"' in parts[0] else ""
    elif name == "string-units-unencoded":
        from orionparser.graph import c_constant
        original = c_constant._string_code_units

        def _string_code_units(parts):
            prefix, _ = original(parts)       # (every character and UCN one unit, as in a U literal)
            return prefix, original(["U" + part[part.index('"'):] for part in parts])[1]
        c_constant._string_code_units = _string_code_units
    elif name == "bool-enum-as-byte":
        from orionparser.graph import c_constant
        original = c_constant.Evaluator.enum_int
        c_constant.Evaluator.enum_int = lambda self, node: (8, False) if getattr(self.b, "enum_fixed", {}).get(
            node) == "_Bool" else original(self, node)
    elif name == "float128-unknown-type":
        from orionparser.graph import c_checks, c_types
        original = c_checks._canonical_words

        def _canonical_words(words):
            return None if any(w in ("__float128", "_Float128") for w in words.split()) else original(words)
        c_checks._canonical_words = c_types._canonical_words = _canonical_words
    elif name == "ice-before-expression":
        from orionparser.graph import c_checks

        def hold(self, check, *args):
            check(*args)
            return []
        c_checks.SemanticChecks.hold = hold
    elif name == "real-imag-promoted":
        from orionparser.graph import c_types
        c_types.TypeChecks.real_imag_ft = lambda self, operand: None
    elif name == "vla-outward-ignored":
        from orionparser.graph import c_builder
        c_builder._vla_outward = lambda dims: list(dims)
    elif name == "wchar-int-everywhere":
        from orionparser.graph import c_constant
        c_constant.Evaluator.wchar_type = lambda self: "int"
    elif name == "size-t-unsigned-long":
        from orionparser.graph import c_constant
        c_constant.Evaluator.size_type = lambda self: "unsigned long"
        c_constant.Evaluator.ptrdiff_type = lambda self: "long"
    elif name == "lock-free-x86-width":
        from orionparser.languages.c.cpp import target
        target.max_atomic_inline = lambda predefined: 8
    elif name == "target-types-unchecked":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.check_target_type = lambda self, specs: None
    elif name == "oracle-bool-enum-signed":
        import c_libclang_oracle
        c_libclang_oracle.enumerator_value = lambda cursor: cursor.enum_value
    elif name == "typedef-vla-ignored":
        from orionparser.graph import c_decls
        c_decls.DeclChecks.typedef_chain = lambda self, info: []
    elif name == "oracle-expanded-columns":
        import c_gnu_pp_oracle
        c_gnu_pp_oracle.original_place = lambda on_text, on_file: ("text", on_text)
    elif name == "minimum-before-promotion":
        from orionparser.graph import c_checks
        from orionparser.graph.c_constant import Int

        def _signed_minimum(self, e, divisor):
            found = self.evaluator.evaluate(e)
            return isinstance(found, Int) and found.signed and found.value == -(1 << (found.bits - 1))
        c_checks.SemanticChecks._signed_minimum = _signed_minimum
    elif name == "tentative-arrays-incomplete":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.complete_tentative_arrays = lambda self: None
    # audit8 (Maker H)
    elif name == "element-alignment-unchecked":
        from orionparser.graph import c_decls
        c_decls.DeclChecks.check_element_alignment = lambda self, base, specifiers, at: False
    elif name == "unnamed-bitfields-ignored-on-arm":
        from orionparser.graph import c_constant
        c_constant._zero_length_bitfield_alignment = lambda: False
    elif name == "atomic-brace-list-legal":
        from orionparser.graph import c_types
        original = c_types.TypeChecks.flush_init_checks

        def flush_init_checks(self):
            self.pending_init = [e for e in self.pending_init if e[0] != "illegal"]
            return original(self)
        c_types.TypeChecks.flush_init_checks = flush_init_checks
    elif name == "atomic-as-qualifier":
        from orionparser.graph import c_types
        c_types.atomic_of = lambda t: False
        c_types.strip_cvr = c_types.unqual
    elif name == "atomic-builtins-unchecked":
        from orionparser.graph import c_atomics
        c_atomics.AtomicChecks.check_atomic_builtin = lambda self, *args: False
        c_atomics.AtomicChecks.check_sync_builtin = lambda self, *args: False
    elif name == "atomic-layout-plain":
        from orionparser.graph import c_constant
        c_constant.Evaluator.atomic_size_align = lambda self, ct, dims, ft, found: found
    elif name == "vector-lists-scalar":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.shape

        def shape(self, ct, dims, depth=0):
            found = original(self, ct, dims, depth)
            return ("scalar",) if found is not None and found[0] == "vector" else found
        c_builder.CGraphBuilder.shape = shape
    elif name == "convertvector-unchecked":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.check_convertvector = lambda self, e: None
    elif name == "attribute-sema-off":
        from orionparser.graph import c_attributes
        c_attributes.AttributeChecks.check_attribute_sema = lambda self, *args, **kwargs: None
    elif name == "attribute-parse-off":
        from orionparser.graph import c_attributes
        c_attributes.AttributeChecks.check_attribute_parse = lambda self, groups: None
    elif name == "cleanup-any-parameter":
        from orionparser.graph import c_attributes
        c_attributes.AttributeChecks.assignment_compatible = lambda self, dst, src: True
    elif name == "designators-unchecked":
        from orionparser.graph import c_decls
        c_decls.DeclChecks.check_designation = lambda self, item: None
    elif name == "jumps-not-collected":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.jump_fail = lambda self, statement, message, definition: self.fail(statement, message)
    elif name == "deferred-declarators-late":
        from orionparser.languages.c import pipeline
        pipeline.CGrammar.declarations_end = lambda self, limit: 0
    elif name == "typeof-parameters-unbuilt":
        from orionparser.graph import c_builder
        c_builder._typeof_expression = lambda specifiers: False
    elif name == "literal-error-uncompleted":
        from orionparser.languages.c import source_map
        source_map._zero_literal_edit = lambda error: None
    elif name == "first-error-by-place":
        from orionparser.languages.c import source_map
        source_map._first_found = lambda found: min(found)[1] if found else None
    # audit9 (Maker K)
    elif name == "sync-written-name":
        from orionparser.graph import c_atomics
        c_atomics.AtomicChecks.sync_sized_name = lambda self, name, arguments: name
    elif name == "replaced-lists-kept":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.mark_replaced_lists = lambda self, node, standing, placed: None
    elif name == "dropped-insides-kept":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.mark_dropped_inside = lambda self, node: None
    elif name == "dfg-per-statement":
        from orionparser.graph import c_builder
        c_builder._Flow.dataflow = _statement_dataflow
    elif name == "dfg-truths-ignored":
        from orionparser.graph import c_builder
        original = c_builder._Fn.__init__

        def __init__(self, *args, **kwargs):
            original(self, *args, **kwargs)
            self.truth = type("Forgetful", (dict,), {"__setitem__": lambda d, k, v: None})()
        c_builder._Fn.__init__ = __init__
    elif name == "unfolded-left-decides-nothing":
        from orionparser.graph import c_constant
        c_constant.Evaluator.decided_by_right = lambda self, e, op, depth: None
    elif name == "strict-pragma-args-like-gcc":
        from orionparser.languages.c.cpp import preprocessor
        preprocessor._Run.pragma_in_argument = lambda self, t: self.pragma_operator(t)
    elif name == "oracle-pragma-lines-ignored":
        import c_gnu_pp_oracle
        original = c_gnu_pp_oracle.pp_tokens
        c_gnu_pp_oracle.pp_tokens = lambda text, pragmas=False: original(text)
    else:
        raise SystemExit(f"unknown mutation {name}")


def run(check, mutation):
    """(exit code, seconds, last line, times the patched code ran or None, the hook failed)."""
    import tempfile
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("ORION_MUTATION", None)
    log = None
    if mutation:
        handle, log = tempfile.mkstemp(suffix=".mutation.log")
        os.close(handle)
        env["ORION_MUTATION"] = mutation
        env["ORION_MUTATION_LOG"] = log
        env["PYTHONPATH"] = os.pathsep.join([str(HERE / "mutation_hook")] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    started = time.time()
    done = subprocess.run(CHECKS[check], cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace")
    tail = [line for line in done.stdout.splitlines() if line.strip()][-1:] or [""]
    applied, failed = None, False
    if log is not None:
        lines = Path(log).read_text(encoding="utf-8").split()
        os.unlink(log)
        failed = "UNKNOWN" in lines or "HOOK-ERROR" in lines
        applied = sum(int(x) for x in lines if x.isdigit())
    if "Traceback (most recent call last)" in done.stdout:
        # the check crashed: that is not a detection (a detection is a reported difference)
        failed = "CRASH"
        tail = [next((line for line in reversed(done.stdout.splitlines()) if "Error" in line), "traceback")]
    return done.returncode, round(time.time() - started), tail[0][:90], applied, failed


_FINGERPRINT = None


def code_fingerprint():
    """HEAD + the diff of the code under test (src, tools/conformance, tests) + the untracked files there."""
    global _FINGERPRINT
    if _FINGERPRINT is None:
        def git(*cmd):
            return subprocess.run(["git", *cmd], cwd=REPO, stdout=subprocess.PIPE, check=True).stdout
        h = hashlib.sha256()
        h.update(git("rev-parse", "HEAD"))
        h.update(hashlib.sha256(git("diff", "HEAD", "--", "src", "tools/conformance", "tests")).digest())
        untracked = sorted(git("ls-files", "-z", "--others", "--exclude-standard", "--", "src",
                                "tools/conformance", "tests").decode("utf-8", "replace").split("\0"))
        for name in filter(None, untracked):
            h.update(name.encode("utf-8") + b"\0")
            try:
                h.update(hashlib.sha256((REPO / name).read_bytes()).digest())     # an edit of a new file counts too
            except OSError:
                pass
        _FINGERPRINT = h.hexdigest()
    return _FINGERPRINT


def state_key(check, mutation):
    return {"check": check, "mutation": mutation or "unmutated", "command": CHECKS[check],
            "code": code_fingerprint()}


def state_file(state, key):
    digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()
    return Path(state) / f"{key['check']}__{key['mutation']}__{digest[:16]}.json"


def run_saved(check, mutation, state):
    """run(), or the result saved under the same key in ``state``.  Returns (result, was_saved)."""
    if not state:
        return run(check, mutation), False
    key = state_key(check, mutation)
    path = state_file(state, key)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("key") == key:
            return tuple(saved["result"]), True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    result = run(check, mutation)
    Path(state).mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=state, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as f:
        json.dump({"key": key, "result": list(result)}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
    return result, False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutation", action="append", choices=sorted(MUTATIONS))
    parser.add_argument("--check", action="append", choices=list(CHECKS))
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--state", metavar="DIR",
                        help="save each finished run here and reuse it on a later run (same check, mutation, "
                             "command line and code); lets an interrupted run continue")
    args = parser.parse_args(argv)
    if args.list:
        for name, text in MUTATIONS.items():
            print(f"{name:28} {text}")
        return 0
    checks = args.check or list(CHECKS)
    mutations = args.mutation or list(MUTATIONS)
    failures = 0
    print("unmutated run:")
    for check in checks:
        (code, seconds, tail, _, _), saved = run_saved(check, None, args.state)
        print(f"  {check:9} rc={code} {seconds:>4}s  {tail}" + (" (saved)" if saved else ""), flush=True)
        failures += code != 0
    rows = []
    for mutation in mutations:
        results, saved_count = {}, 0
        for check in checks:
            results[check], saved = run_saved(check, mutation, args.state)
            saved_count += saved
        # DETECT only when the patch ran in that check (applied > 0) and the check failed; a hook that could
        # not apply the mutation (unknown name, an error while patching) is an execution error, never DETECT
        errors = [c for c, r in results.items() if r[4]]
        detected = [c for c, r in results.items() if r[0] != 0 and not r[4] and (r[3] or 0) > 0]
        rows.append((mutation, results, detected, errors))
        state = "ERROR (" + ", ".join(errors) + ")" if errors else (", ".join(detected) or "NOTHING")
        note = " (saved)" if checks and saved_count == len(checks) else (
            f" ({saved_count} of {len(checks)} runs saved)" if saved_count else "")
        print(f"{mutation}: detected by {state}{note}", flush=True)
        failures += not detected or bool(errors)
    print()
    width = max(len(m) for m in mutations)
    print(f"{'mutation':{width}} " + " ".join(f"{c:>9}" for c in checks) + "  detected")
    for mutation, results, detected, errors in rows:
        cells = []
        for c in checks:
            code, _, _, applied, failed = results[c]
            if failed:
                cells.append("CRASH" if failed == "CRASH" else "ERROR")
            elif not applied:
                cells.append("n/a")        # the patched code never ran in this check
            elif code:
                cells.append(f"DET:{min(applied, 99999)}")
            else:
                cells.append(f"-:{min(applied, 99999)}")
        print(f"{mutation:{width}} " + " ".join(f"{x:>9}" for x in cells) + f"  {'yes' if detected and not errors else 'NO'}")
    print("\n(DET:n = the check exited non-zero and the patched code ran n times in it; -:n = it ran n times and "
          "the check passed; n/a = the patch never ran in that check; ERROR = the mutation could not be applied; CRASH = the check died with a traceback, which is not a detection)")
    for mutation, results, _, _ in rows:
        print(f"  {mutation}: " + "; ".join(f"{c}: {results[c][2]}" for c in checks if results[c][0]))
    print(f"undetected mutations, hook errors or failing unmutated checks: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
