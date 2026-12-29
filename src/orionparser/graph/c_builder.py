"""C AST → property graph (docs/specs/c-property-graph-spec.md §5, §6).

``build_c_graph(unit)`` turns one translation unit (a :class:`CUnit` from
``orionparser.languages.c.source_map.analyze_c_unit``) into a
``networkx.MultiDiGraph`` with the layers ast / ref / type / cfg / dfg / call / include.

Construction keeps nodes and edges in plain lists (indices) and creates the
networkx graph once at the end, after the IDs (§5) are known: a function
declared in a header and defined in the ``.c`` is named after its definition.

Per function the work is done in two passes over its body: the first creates
the nodes (expressions: one operator = one node) and resolves names; the second
walks the same statements again to lay the cfg edges, then reaching
definitions are solved on that cfg (dfg).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import contextmanager
import math
import re

import networkx as nx

from . import model as M
from .c_constant import Evaluator, Int, _has_side_effects, _string_length, has_statement_expression
from .c_flow import FlowFacts, R   # noqa: F401
from .c_checks import SemanticChecks
from .c_types import TypeChecks, fn_noreturn, unqual
from .c_vectors import VectorChecks
from .c_decls import DeclChecks
from .c_atomics import AtomicChecks, sync_fixed
from .c_attributes import AttributeChecks
from .c_layout import LayoutAttributes, _VECTOR_KINDS

_STORAGE = {"typedef", "extern", "static", "auto", "register", "_Thread_local"}
_FUNCSPEC = {"inline", "_Noreturn"}
_QUALS = {"const", "volatile", "restrict", "_Atomic"}
_IMPLICIT_LOCALS = {"__func__", "__FUNCTION__", "__PRETTY_FUNCTION__"}
# calls Clang's CFG ends a block at without a declared noreturn attribute: noreturn library builtins (Builtins.def
# 'r': recognized when declared, and when implicitly declared) and noreturn builtins
_NORETURN_NAMES = {"exit", "abort", "_Exit", "longjmp", "__builtin_trap", "__builtin_unreachable",
                   "__builtin_abort", "__builtin_longjmp"}
# Clang builtins whose "call" is not a CallExpr (AtomicExpr, ChooseExpr, SourceLocExpr, ...).
_NOT_CALL = re.compile(
    r"__(?:atomic|c11_atomic|opencl_atomic|hip_atomic|scoped_atomic)_"
    r"(?!(?:thread_fence|signal_fence|is_lock_free|always_lock_free|test_and_set|clear)$)\w+"
    r"|__builtin_(?:choose_expr|shufflevector|convertvector|types_compatible_p|FILE|LINE|FUNCTION|COLUMN"
    r"|astype|bit_cast)")
_BUILTIN = re.compile(r"__builtin_\w+|__sync_\w+|__atomic_\w+|__c11_atomic_\w+")
_NEWLINE = re.compile(r"\r\n|[\r\n]")
_MARKER_LINE = re.compile(r'^[ \t]*#[ \t]*\d+[ \t]+".*$', re.M)
_SPACE = re.compile(r"\s+")
_WORD = re.compile(r"[A-Za-z_]\w*")
TEXT_LIMIT = 120

_CONTROL_STATEMENTS = frozenset({"IfStatement", "SwitchStatement", "WhileStatement", "DoWhileStatement",
                                 "ForStatement"})

PTR, ARR, FUN = "ptr", "array", "func"
_STRUCTS = ("struct", "union")


def names_a_tag(x):
    """A struct / union / enum specifier in the syntax tree ``x``, outside the blocks of statement expressions."""
    stack = [x]
    while stack:
        x = stack.pop()
        if isinstance(x, list):
            stack.extend(x)
        elif isinstance(x, dict):
            if x.get("type") in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier"):
                return True
            if x.get("type") != "CompoundStatement":
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
    return False


_MISSING = object()
# the builtin integer types an enumeration's fixed underlying type may be (Clang's CheckEnumUnderlyingType)
_ENUM_BASE_TYPES = {"_Bool", "char", "signed char", "unsigned char", "short", "unsigned short", "int", "unsigned int",
                    "long", "unsigned long", "long long", "unsigned long long", "__int128", "unsigned __int128"}


def _representable(value, bits, signed):
    """Clang's isRepresentableIntegerValue: ``value`` fits a ``bits``-wide integer type of that sign (a negative
    value by its significant bits, also for an unsigned type)."""
    if value >= 0:
        return value.bit_length() <= bits - (1 if signed else 0)
    return (~value).bit_length() + 1 <= bits


def _wrap_int(value, bits, signed):
    value &= (1 << bits) - 1
    return value - (1 << bits) if signed and value >> (bits - 1) else value


class _Fn:
    """State of the function definition being built."""

    def __init__(self, node, name, file):
        self.node, self.name, self.file = node, name, file
        self.edge_start = 0
        self.labels = {}
        self.gotos = []
        self.label_refs = []    # (Use node, label) of GNU `&&label`
        self.label_stmts = {}   # label key -> its LabeledStatement (-Wunused-label)
        self.label_uses = set() # label keys an asm goto names
        # jumps into a protected scope (Clang: "cannot jump …"): the variably modified locals and the GNU statement
        # expressions open at each point; a label records them, a goto must have them all (spec §12.1.2)
        self.protected = []
        self.label_context = {}  # label key -> tuple(protected) at the label
        self.jumps = []          # (ast statement, label key, tuple(protected), message)
        self.computed = []      # GNU `goto *expr` Jump nodes
        self.indirect = []      # (GNUComputedGoto statement, protected scopes there)
        self.complexity = 1
        self.stmt_map = {}      # id(ast statement / for-clause) -> node, list of nodes, or None
        self.gnu = {}           # cfg node -> [GNUStatementExpression ast]
        self.uses = {}          # cfg node -> [(Use node, Var node)]
        self.locals = set()
        self.var_init = set()   # local Var nodes with an initializer
        self.params = []
        self.entry = self.exit = None
        self.implicit = {}
        self.noreturn = set()   # cfg nodes whose evaluation always calls a noreturn function (Clang: the block ends)
        self.maybe_noreturn = set()   # cfg nodes that call one under ?: / && / || (one more way: to Exit)
        self.cond_gnu = {}            # id(GNU statement expression) -> the ?: / && / || operands around it that may be skipped
        self.dead_gnu = set()         # id(GNU statement expression) in an arm a constant condition never takes
        self.gnu_block = {}           # Block node of a GNU statement expression -> id(its ast)
        self.known = {}               # if / loop node -> the truth Clang's CFG gives its condition (tryEvaluateBool)
        # (audit9 D9) `&&` / `||` node -> (truth of the left operand, of the right one) and `?:` node -> truth of
        # its condition, as CFGBuilder prunes the edges inside the expression (VisitLogicalOperator,
        # VisitConditionalOperator): the dataflow follows them
        self.truth = {}
        self.switch_value = {}        # switch node -> the int its condition folds to (EvaluateAsRValue)


class CGraphBuilder(FlowFacts, SemanticChecks, TypeChecks, VectorChecks, DeclChecks, AtomicChecks, AttributeChecks,
                    LayoutAttributes):
    def __init__(self, unit, root=None):
        self.flow_init()
        self.unit = unit
        self.checks_init(unit)
        self.types_init(unit)
        self.decls_init()
        self.error_done = set()       # indices of unit.errors that have an Error node
        self.error_nodes = []
        self.error_keep = []
        self.root = root if root is not None else unit.root
        self.source = unit.source
        self.positions = unit.positions
        self.layout_init(unit)
        self.noreturn_init()
        self.recorded = getattr(unit, "recorded", None)
        self.starts = unit._line_starts
        self.line_map = unit._line_map
        self.nodes = []
        self.idspec = []
        self.edges = []
        self.ctype = {}
        self.typedef_ct = {}
        self.fields = defaultdict(list)
        self.scopes = [{}]
        self.tags = [{}]
        self.compound_scopes = [False]   # per scope: a compound statement's (Clang's isCompoundStmtScope)
        self.saved_scopes = {}           # id(block or for statement) -> (scope, tags) it had
        self.linkage = {}
        self.fn = None
        self.referenced = set()       # Var / Func nodes named by an identifier expression (Clang's isReferenced)
        self.record_offsets = {}      # file-scope Func / Var node -> the name offset of each of its decls records
        self.cast_types = {}
        self.comma_places = {}      # id(comma expression that is a cast's operand) -> its `(`
        self.used = set()             # Var / Func nodes an evaluated expression names (not from their own body)
        self.unused_attr_decls = set()  # (name) of file-scope declarations with `unused` / `used` attributes
        self.param_offsets = {}       # parameter Var -> offset of its name (-Wunused-parameter)
        self.param_unused = {}        # parameter Var -> `__attribute__((unused))`
        self.local_decls = {}         # local Var node -> (name offset, unused attribute?): -Wunused-variable
        self.nonfn_ctx = 0            # >0 inside an enumerator value / bit-field width: Clang's CurContext is no function
        self.owner = None
        self.ctx = []
        self.noreturn_ctx = []        # per statement context: a noreturn call is always evaluated in it
        self.maybe_noreturn_ctx = []  # per statement context: a noreturn call is evaluated in it on some path
        self.conditional_depth = 0    # inside the operands ?: / && / || may skip
        self.ctx_depths = []          # len(cond_path) where each statement context began
        self.cond_path = []           # (site, arm, arms): the ?: / && / || operands (that may be skipped) being read
        self.dead_depth = 0           # inside the arm of ?: a constant condition never takes
        # inside an unevaluated operand (sizeof / _Alignof of an expression, typeof, the controlling expression of
        # _Generic): the nodes are made (what is written), but no read, write or statement reaches the cfg / dfg
        self.unevaluated = 0
        self.unevaluated_operand = 0        # (of these, the operands of sizeof, _Alignof, typeof, _Generic: spec 12.22.21)
        self.direct_calls = []
        self.unresolved = {}
        self.builtins = {}
        self._variants = {}
        self.main = next((key for key in unit.files if not key.startswith("<")), str(unit.path))
        self.here = (self.main, 1, 0, 1, False, [], [], "", None, False)
        self.tok_offsets = sorted(unit._tokens)
        self.macro_defs = {macro.name: macro for macro in unit.macros}
        self.macro_bodies = {macro.name: _SPACE.sub(" ", macro.body) for macro in unit.macros}
        self._invocations = {}
        self.file_nodes = {}
        self.depth = 0
        self.fallbacks = 0      # nodes whose AST dict had no position (they take the previous location)
        self.needs_complete = set()   # incomplete Types used where a complete type is required
        self.var_dims = {}            # Var -> lengths of its leading array derivations
        self.typedef_dims = {}        # typedef Type -> lengths of its leading array derivations
        self.typeof_dims = {}         # id(GNUTypeof specifier) -> lengths of the leading arrays of its type
        self.extra_dims = {}          # Var -> lengths of a typeof base type after those of its declarator
        self.typedef_decl = {}        # typedef Type -> (specs info, declarator chain) it was declared with
        self.func_flags = {}          # Func -> [(inline, extern, gnu_inline, definition)] of its file-scope declarations
        self.decl_attributes = ()     # [(offset, name)] of the GNU attributes of the declaration being read
        self.list_node_of = {}        # id(InitializerList ast) -> its Init(list) node
        self.vector_lists = set()     # id(InitializerList / CompoundLiteral ast) of a vector's braces
        self.scalar_lists = set()     # id(InitializerList ast) of the braces around a scalar's value (`int x = {1};`)
        self.formats = {}             # function name -> [(family, format argument, first formatted one)] of `format`
        self.format_args = {}         # function name -> [argument] of its `format_arg` attributes
        self.object_formats = {}      # Var (a pointer to a function) -> the same as ``formats``
        self.library_formats = {}     # printf, scanf …: declared with the type of Clang's builtin?
        self.written_inits = {}       # id(initializer read as its string literal) -> the expression as written
        self.plain_lists = set()      # ids of the initializer lists plain_initializer has gone through
        self.format_inits = {}        # constant array / pointer Var -> its initializer (a format string it may be)
        self.block_decls = {}         # Func -> [(place, parameter places)] of block-scope declarations
        self.scope_restores = {}      # id of a scope -> what to undo when it ends (restore_on_pop)
        self.hidden_ft = {}           # Var -> the type of a block-scope `extern` declaration no longer visible
        self.designated_value = {}    # designated item node -> its value node
        self.init_depth = 0
        self.list_items = {}          # Init(list) -> its item nodes in order
        self.implicit_calls = []      # (Call, Use, name, callee ast): resolved at the end of the unit
        self.implicit_funcs = {}      # name -> the implicit Func of the calls with no declaration in the unit
        self.implicit_marks = set()   # (id(block scope), name) that has an implicit declaration of the name
        self.implicit_places = {}     # name -> places of its implicit declarations (Func.implicit_at)
        self.implicit_names = set()   # names implicitly declared by a call so far (Clang's implicit FunctionDecl)
        self.alive_scopes = []        # (keeps the scope dicts of implicit_marks alive: their ids stay unique)
        self.completed = None         # length of the array of unknown size the last initializer completed
        self.enum_members = defaultdict(list)   # enum Type -> its enumerator Vars
        self.vm_typedefs = set()      # typedef Types of a variably modified type (in a function)
        self.enum_fixed = {}          # enum Type with a fixed underlying type -> its integer type's name (None: invalid)
        self.enum_defined = set()     # enum Types whose enumerator list was read
        self.enum_const_type = {}     # enumerator Var -> the name of its integer type (int when not here)
        self.bitfield_vars = set()    # field Vars declared with a bit width
        self.layout_items = defaultdict(list)   # struct / union Type -> its field Vars in order (unnamed bit-fields too)
        self.field_aligns = {}        # field Var -> its _Alignas value
        self.defined_tags = {}        # id(struct / union / enum specifier with a body) -> its Type (defined once)
        self.last_tentative = {}      # global Var -> index of its last tentative definition in its decls
        self.const_fold = {}          # const object Var -> the value Clang's evaluator folds it to (c_constant.fold)
        # integer constant expressions with the target's type layout (sizeof, _Alignof, offsetof)
        tool = getattr(self.recorded, "tool", None) if self.recorded is not None else None
        profile = getattr(tool, "profile", None)
        types = getattr(profile, "types", None) or {}
        self.evaluator = Evaluator(self, getattr(profile, "type_layout", None), types.get("char_signed", True),
                                   types.get("wchar_signed", True))
        if profile is not None:
            from orionparser.languages.c.cpp.target import max_atomic_inline
            inline = max_atomic_inline(getattr(profile, "predefined", ()))
            if inline is not None:
                self.evaluator.layout["max_atomic_inline"] = (inline, inline)

    # -- locations ------------------------------------------------------------
    @staticmethod
    def clip(text):
        text = _SPACE.sub(" ", text).strip()
        return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT - 1] + "…"

    def invocations(self, file, line):
        """[(start, end, name)] of macro invocations on an original line (0-based character indices)."""
        key = (file, line)
        found = self._invocations.get(key)
        if found is not None:
            return found
        found = []
        original = self.unit.original(file)
        code = original.code[line - 1] if original is not None and 1 <= line <= len(original.code) else ""
        if not code.lstrip().startswith("#"):
            names = self.unit._macro_names
            for match in _WORD.finditer(code):
                name = match[0]
                if name not in names:
                    continue
                end = match.end()
                definition = self.macro_defs.get(name)
                if definition is not None and definition.function_like:
                    j = end
                    while j < len(code) and code[j] in " \t":
                        j += 1
                    if j < len(code) and code[j] == "(":
                        depth = 0
                        while j < len(code):
                            depth += code[j] == "("
                            depth -= code[j] == ")"
                            j += 1
                            if depth == 0:
                                break
                        end = j
                found.append((match.start(), end, name))
        self._invocations[key] = found
        return found

    def pick_invocation(self, file, line, text, after=0):
        """The invocation a node inside an expansion came from: the first one (at or after ``after``)
        whose macro body contains the node's first token, else the first one."""
        candidates = [inv for inv in self.invocations(file, line) if inv[0] >= after]
        first = text.split(" ", 1)[0] if text else ""
        for inv in candidates:
            if first and first in self.macro_bodies.get(inv[2], ""):
                return inv
        return candidates[0] if candidates else None

    def source_text(self, start, end, file, line, col, system, text):
        """(src_text, src_text_exact) of the range [start, end): the original spelling before macro expansion.

        Exact when the first and the last token are both found on their original lines of one file.
        A node inside a macro expansion gets the spelling of that invocation (``MAX(a, b)``), not exact.
        """
        if system or file.startswith("<"):
            return None, False
        original = self.unit.original(file)
        if original is None:
            return None, False
        code = original.code
        index = bisect_left(self.tok_offsets, end) - 1
        if index < 0 or self.tok_offsets[index] < start:
            return None, False
        last = self.tok_offsets[index]
        spelling = self.unit._tokens[last]
        if last == start:
            line_e, col_e, same_file = line, col, True
        else:
            out = bisect_right(self.starts, last) - 1
            mapped = self.line_map[out]
            if mapped is None:
                return None, False
            same_file = mapped[0] == file
            line_e = mapped[1] if same_file else line
            col_e = self.unit._column(out, last, mapped[0], mapped[1])[0] if same_file else 0
        if not (1 <= line <= len(code) and 1 <= line_e <= len(code)) or line_e < line:
            return None, False
        if col > 0:
            s_index = col - 1
        else:
            inv = self.pick_invocation(file, line, text)
            if inv is None:
                return None, False
            s_index = inv[0]
        if col_e > 0:
            e_index = col_e - 1 + len(spelling)
        elif same_file:
            after = s_index if line_e == line else 0
            invs = [inv for inv in self.invocations(file, line_e) if inv[0] >= after]
            # the invocation the last token came from: the last one whose body has that token
            # the nearest call whose body holds the last token (not the last call of the line)
            holding = [inv for inv in invs if spelling in self.macro_bodies.get(inv[2], "")]
            e_index = (holding or invs)[0][1] if invs else len(code[line_e - 1])
        else:
            e_index = len(code[line_e - 1])
        exact = col > 0 and col_e > 0 and same_file
        if not exact:
            # a range that starts or ends inside a macro call is widened to the whole call
            for inv in self.invocations(file, line):
                if inv[0] < s_index < inv[1]:
                    s_index = inv[0]
                    if line_e == line:
                        e_index = max(e_index, inv[1])
            if same_file:
                for inv in self.invocations(file, line_e):
                    if inv[0] < e_index < inv[1] and (line_e > line or inv[0] >= s_index):
                        e_index = inv[1]
        if line_e == line:
            if e_index <= s_index:
                return None, False
            parts = [code[line - 1][s_index:e_index]]
        else:
            parts = [code[line - 1][s_index:]]
            skipped = self.skipped_lines(file)
            parts += [code[n - 1] for n in range(line + 1, line_e)
                      if not code[n - 1].lstrip().startswith("#") and n not in skipped]
            parts.append(code[line_e - 1][:e_index])
        result = " ".join(parts)
        if not _balanced(result) and _balanced(text):
            # the spelling-based mapping overshot or stopped inside a call: re-cut the last line at the first
            # end of a macro call (else the longest prefix) that gives balanced brackets; not exact
            exact = False
            head = " ".join(parts[:-1]) + " " if line_e > line else ""
            last = code[line_e - 1]
            start = s_index if line_e == line else 0
            ends = [inv[1] for inv in self.invocations(file, line_e) if inv[1] > start]
            ends += list(range(len(last), start, -1))
            for end in ends:
                candidate = head + last[start:end]
                if _balanced(candidate):
                    result = candidate.rstrip()
                    break
        if exact and _SPACE.sub(" ", result).strip() != _SPACE.sub(" ", text).strip() \
                and not (set(_WORD.findall(result)) & self.unit._macro_names) and not text.endswith("…"):
            exact = False   # differs from the expansion with no macro in it: the mapping picked a wrong token
        return self.clip(result), exact

    def skipped_lines(self, file):
        """Lines of the file's inactive branches (not part of any node's source text)."""
        cache = self.__dict__.setdefault("_skipped", {})
        if file not in cache:
            info = self.unit.files.get(file)
            cache[file] = {n for region in (info.inactive_regions if info is not None else ())
                           for n in range(region["start_line"], region["end_line"] + 1)}
        return cache[file]

    def text(self, start, end):
        cut = min(end, start + 4 * TEXT_LIMIT)
        while True:
            raw = self.source[start:cut]
            if "#" in raw:
                raw = _MARKER_LINE.sub(" ", raw)
            text = _SPACE.sub(" ", raw).strip()
            if len(text) > TEXT_LIMIT or cut >= end:
                break
            cut = min(end, cut + 8 * TEXT_LIMIT)
        if len(text) > TEXT_LIMIT or cut < end:
            return text[:TEXT_LIMIT - 1] + "…"
        return text

    def raw(self, node):
        span = self.positions.get(id(node))
        if span is None:
            return ""
        return self.text(*span)

    def variants(self, file, line):
        key = (file, line)
        found = self._variants.get(key)
        if found is None:
            found = self._variants[key] = self.unit.variants_at(file, line)
        return found

    def loc(self, node):
        span = self.positions.get(id(node))
        if span is None:
            return None
        return self.loc_at(*span)

    def loc_at(self, start, end, text_start=None):
        """Location of the source range [start, end); line/col from ``start``, text from ``text_start``."""
        if self.recorded is not None:
            return self.recorded_loc(start, end, text_start)
        first = bisect_right(self.starts, start) - 1
        mapped = self.line_map[first]
        if mapped is None:
            return None
        file, line, system = mapped
        info = self.unit.files.get(file)
        if info is not None:
            # in a system header = the place where the node is seen is in one (like Clang's isInSystemHeader,
            # which looks at the expansion location): GNU cpp also flags user lines that expand a system
            # header's macro (`NULL`) with 3, which does not make them system code
            system = bool(info.system)
        last = bisect_right(self.starts, max(start, end - 1)) - 1
        tail = self.line_map[last]
        end_line = tail[1] if tail is not None and tail[0] == file else line
        col, macros = self.unit._column(first, start, file, line)
        text = self.text(start if text_start is None else min(start, text_start), end)
        src_text, exact = self.source_text(start, end, file, line, col, system, text)
        loc = _Loc((file, line, col, end_line, system, macros, self.variants(file, line), text, src_text, exact))
        self.here = loc
        return loc

    def recorded_loc(self, start, end, text_start=None):
        """loc_at from the preprocessor's records (provenance "recorded")."""
        rec = self.recorded
        i0 = rec.first_at(start)
        i1 = rec.last_before(end)
        if i0 >= len(rec.tokens) or i1 < i0:
            return None
        file, line, col, end_line, system, stack, src_text, exact, extra = rec.describe(i0, i1, self.code_of)
        text_from = start if text_start is None else min(start, text_start)
        text = self.text(text_from, end)
        loc = _Loc((file, line, col, end_line, system, stack, self.variants(file, line), text, src_text, exact))
        # the token range behind the location (kept only for the all-branch graph, which recomputes the text of
        # a node in another configuration from it): first, last and text-start token indices
        extra = dict(extra)
        extra["_tokens"] = (i0, i1, rec.first_at(text_from))
        loc.extra = extra
        self.here = loc
        return loc

    def code_of(self, key):
        original = self.unit.original(key)
        return original.code if original is not None else None

    def declarator_loc(self, outer, declarator):
        """A declared name: line/col of the identifier; text from the name to the end of ``outer`` (the
        declarator with its initializer) — ``char buf[10]`` is ``buf`` / ``buf[10]``, ``int *z`` is ``z``."""
        ident = declarator
        while ident is not None and ident["type"] != "Identifier":
            ident = ident.get("declarator")
        name_span = self.positions.get(id(ident)) if ident is not None else None
        outer_span = self.positions.get(id(outer))
        if name_span is None:
            return self.loc(outer)
        if outer_span is None:
            return self.loc_at(*name_span)
        return self.loc_at(name_span[0], max(name_span[1], outer_span[1]))

    def member_loc(self, e, spelling=None):
        """The last token of ``e`` when it is ``spelling`` (``b`` of ``a.b`` / ``a->b``, ``L`` of ``&&L``)."""
        spelling = e["member"] if spelling is None else spelling
        span = self.positions.get(id(e))
        if span is None:
            return None
        start = span[1] - len(spelling)
        if self.unit._tokens.get(start) != spelling:
            return self.loc(e)
        return self.loc_at(start, span[1])

    def where(self, loc):
        if loc is None:
            self.fallbacks += 1
            return self.here
        return loc

    def placed(self, node):
        loc = self.loc(node)
        if loc is None:
            self.fallbacks += 1
            loc = self.here
        return loc

    # -- nodes and edges ------------------------------------------------------
    def add(self, kind, src, idspec, loc=None, **attrs):
        if loc is None:
            loc = self.loc(src) if src is not None else None
            if loc is None:
                self.fallbacks += 1
                loc = self.here
        file, line, col, end_line, system, macros, variants, text, src_text, exact = loc
        data = {"kind": kind, "file": file, "line": line, "col": col, "end_line": end_line, "text": text,
                "variants": variants, "from_macro": macros, "in_system_header": system, "src_text": src_text,
                "src_text_exact": exact}
        extra = getattr(loc, "extra", None)
        if extra:
            data.update(extra)
        data.update(attrs)
        self.nodes.append(data)
        self.idspec.append(idspec)
        return len(self.nodes) - 1

    def fail(self, node, message):
        """An AST node the builder does not know: always report where it is (file:line:col)."""
        loc = self.loc(node) or self.here
        raise ValueError(f"{loc[0]}:{loc[1]}:{loc[2]}: {message}")

    def jump_fail(self, statement, message, definition):
        """A jump into the scope of a variably modified declaration (Clang's JumpScopeChecker, when the function
        body is complete): reported at once, or collected with the function definition as its construct when the
        errors before a syntax error are looked for (source_map._semantic_error_before; audit8 R20)."""
        if getattr(self.unit, "collected_semantic", None) is not None and self.start_of(statement) is not None:
            self.about(definition)
            self.reject(self.start_of(statement), message)
            return
        self.fail(statement, message)

    def num(self):
        return ("n",) + self.owner

    def edge(self, u, v, layer, **attrs):
        attrs["layer"] = layer
        self.edges.append((u, v, attrs))

    def ast(self, u, v, role, index):
        self.edges.append((u, v, {"layer": M.AST, "role": role, "index": index}))

    # -- scopes ---------------------------------------------------------------
    def push(self, compound=False):
        self.scopes.append({})
        self.tags.append({})
        self.compound_scopes.append(compound)

    def pop(self):
        scope = self.scopes.pop()
        self.tags.pop()
        self.compound_scopes.pop()
        for restore in reversed(self.scope_restores.pop(id(scope), ())):
            restore()

    def restore_on_pop(self, node):
        """The type facts of the file-scope Var ``node`` come back when the current block ends (a block-scope
        `extern` declaration's composite type is that declaration's only: C17 6.2.7p4, Clang's VarDecl per
        scope)."""
        saved = {table: getattr(self, table).get(node, _MISSING) for table in ("var_ft", "var_dims", "extra_dims")}
        lengths = self.nodes[node].get("array_lengths", _MISSING)

        def restore():
            if saved["var_ft"] is _MISSING and self.var_ft.get(node) is not None:
                # (no file-scope declaration yet: a later one is still checked against this type, Clang's
                # redeclaration chain, but takes no composite from it)
                self.hidden_ft[node] = self.var_ft[node]
            for table, value in saved.items():
                if value is _MISSING:
                    getattr(self, table).pop(node, None)
                else:
                    getattr(self, table)[node] = value
            if lengths is _MISSING:
                self.nodes[node].pop("array_lengths", None)
            else:
                self.nodes[node]["array_lengths"] = lengths
        self.scope_restores.setdefault(id(self.scopes[-1]), []).append(restore)

    def lookup(self, name):
        for scope in reversed(self.scopes):
            found = scope.get(name)
            if found is not None:
                return found
        return None

    def lookup_tag(self, name):
        walked = self.walked_tag(name) if self.walked_tags else None
        for scope in reversed(self.tags if walked is None else self.tags[walked[0]:]):  # (what a prototype declares hides it)
            found = scope.get(name)
            if found is not None:
                return found
        return None

    def nodes_category(self, node):
        return self.nodes[node].get("category") if node is not None else None

    def at_file_scope(self):
        return len(self.scopes) == 1

    # -- types ----------------------------------------------------------------
    def resolve(self, ct):
        seen = 0
        while ct is not None and isinstance(ct[0], int) and ct[0] in self.typedef_ct and seen < 64:
            base = self.typedef_ct[ct[0]]
            ct = (base[0], ct[1] + base[1])
            seen += 1
        return ct

    def deref(self, ct):
        ct = self.resolve(ct)
        if ct is not None and ct[1] and ct[1][0] in (PTR, ARR):
            return (ct[0], ct[1][1:])
        return None

    def returned(self, ct):
        ct = self.resolve(ct)
        if ct is None:
            return None
        derivs = ct[1]
        if derivs[:1] == (PTR,):
            derivs = derivs[1:]
        if derivs[:1] == (FUN,):
            return (ct[0], derivs[1:])
        return None

    def struct_of(self, ct):
        ct = self.resolve(ct)
        if ct is not None and not ct[1] and isinstance(ct[0], int) \
                and self.nodes[ct[0]].get("category") in _STRUCTS:
            return ct[0]
        return None

    def find_field(self, struct, name, depth=0):
        for field_name, node in self.fields.get(struct, ()):
            if field_name == name:
                return node
            if field_name is None and depth < 16:
                inner = self.struct_of(self.ctype.get(node))
                if inner is not None:
                    found = self.find_field(inner, name, depth + 1)
                    if found is not None:
                        return found
        return None

    @staticmethod
    def chain(declarator):
        """(name, [declarator nodes from the name outward])."""
        nodes = []
        while declarator is not None and declarator["type"] != "Identifier":
            nodes.append(declarator)
            declarator = declarator.get("declarator")
        nodes.reverse()
        return (declarator["name"] if declarator is not None else None), nodes

    @staticmethod
    def derivs(chain):
        return tuple(PTR if d["type"] == "PointerDeclarator" else ARR if d["type"] == "ArrayDeclarator" else FUN
                     for d in chain)

    def spec_words(self, specs):
        words = []
        for spec in specs:
            if isinstance(spec, str):
                if spec not in _STORAGE and spec not in _FUNCSPEC:
                    words.append(spec)
                continue
            kind = spec["type"]
            if kind == "TypedefName":
                words.append(spec["name"])
            elif kind in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier"):
                keyword = {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum"}[kind]
                words.append(f"{keyword} {spec['tag'] or '<anonymous>'}")
            elif kind == "AtomicType":
                words.append(f"_Atomic({self.type_text(spec['target'])})")
            elif kind == "GNUTypeof":
                words.append(self.raw(spec) or "typeof(…)")
        return " ".join(words)

    def type_text(self, type_name):
        _, chain = self.chain(type_name["declarator"])
        return self.render(self.spec_words(type_name["specifiers"]), chain)

    def render(self, base, chain, values=False):
        """The type as text.  ``values``: an array length that is a constant expression is written as its value
        (``char[15*sizeof(int)-4]`` → ``char[20]``), as Clang prints it (the lists, spec §12.16)."""
        text = ""
        for node in chain:
            kind = node["type"]
            if kind == "PointerDeclarator":
                quals = " ".join(node.get("qualifiers") or ())
                text = "*" + quals + (" " if quals and text else "") + text
            else:
                if text.startswith("*"):
                    text = f"({text})"
                if kind == "ArrayDeclarator":
                    size = node.get("size")
                    if size is not None and values:
                        found = []          # (only the text is made here: the errors in it are found at the declaration)
                        self.hold(lambda: found.append(self.constant(size)))
                        value = found[0]
                        inner = str(value) if isinstance(value, int) else self.raw(size)
                    else:
                        inner = self.raw(size) if size is not None else ""
                    if values:       # `int x[static const 5]`: the qualifiers of an array parameter
                        inner = " ".join((["static"] if node.get("static") else []) + list(node.get("qualifiers") or ())
                                         + ([inner] if inner else []))
                    text += f"[{inner}]"
                else:
                    self.push()             # (a tag a length names first is the prototype's: `int (int x[sizeof(enum t *)])`)
                    try:
                        text += "(" + ", ".join(self.param_text(p, values) for p in node["parameters"]) + ")"
                    finally:
                        self.pop()
        return base + (" " + text if text else "")

    def param_text(self, param, values=False):
        kind = param["type"]
        if kind == "Ellipsis":
            return "..."
        if kind == "Identifier":
            return param["name"]
        _, chain = self.chain(param["declarator"])
        return self.render(self.spec_words(param["specifiers"]), chain, values)

    def specs(self, specs, standalone=False, declarator=None, nameless=False, hold_type=False):
        """Storage, qualifiers, function specifiers, base ctype and the Type nodes defined here.  ``nameless``: of a
        declaration without a declarator (its type is never made: `__int128;` is no error on ARM; audit9 Zg).
        ``hold_type``: the errors of the specified type are kept (``held``) for the declarator, whose own expressions
        and parameters are read first."""
        held = []
        storage, quals, funcspecs, created, aligns = [], [], [], [], []
        base = None
        typeof_dims = []
        for spec in specs:
            if isinstance(spec, str):
                if spec in _STORAGE:
                    storage.append(spec)
                elif spec in _FUNCSPEC:
                    funcspecs.append(spec)
                elif spec in _QUALS:
                    quals.append(spec)
                continue
            kind = spec["type"]
            if kind == "TypedefName":
                found = self.lookup(spec["name"])
                base = (found, ()) if found is not None and self.nodes[found]["kind"] == M.TYPE else (
                    (spec["name"], M.REASON_TYPE_NAME, spec), ())
            elif kind in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier"):
                if spec.get("members") is not None or spec.get("enumerators") is not None \
                        or self.attribute_offsets and self.visible_tag(spec.get("tag")) not in (None, self._TAGGED[kind]):
                    self.attributes_read_before(spec, specs)        # (an error of the specifier comes after them)
                # (`enum s;` declares the tag, `enum s const;` and `enum s __attribute__((x));` refer to it: ParseEnumSpecifier)
                alone = standalone and self.followed_by(spec, ";")
                node, defined = self.tag(spec, alone)
                base = (node, ())
                if defined:
                    created.append(node)
            elif kind == "AtomicType":
                self.attributes_read_before(spec, specs)
                self.typeof_errors(spec["target"])
                # (ConvertDeclSpecToType, with the declarator; audit9 Zg)
                base = self.type_name(spec["target"])
                if standalone or nameless or getattr(self, "in_evaluator", 0):      # (read again there: no error)
                    continue
                held = self.hold(self.acting_on, ("specifiers", self.name_offset(declarator)) if declarator is not None
                                 else self.acting, self.check_atomic_specifier, spec)
                if not hold_type:
                    self.release(held)
            elif kind == "GNUTypeof":
                self.attributes_read_before(spec, specs)
                self.typeof_errors(spec["operand"])
                # (one that defines a structure: once that is made — its type would be remembered as not known)
                late = self.defines_tag(spec["operand"])
                base = self.typeof_type(spec) if late else None
                if not standalone and not nameless and self.is_bitfield(self.strip_to_written(spec["operand"])):
                    if self.check_on and not late and not has_statement_expression(spec["operand"]) \
                            and not self.names_unresolved(spec["operand"]):
                        self.unevaluated_operand += 1       # (what is wrong in the operand, before what it is)
                        self.release(self.with_built(spec["operand"], ()))
                        self.unevaluated_operand -= 1
                    held += self.hold(self.acting_on, ("specifiers", self.name_offset(declarator))
                                      if declarator is not None else self.acting, self.check_typeof_specifier, spec)
                    if not hold_type:
                        self.release(held)
                base = base if late else self.typeof_type(spec)
                typeof_dims = self.typeof_dims.get(id(spec), [])
            elif kind == "AlignmentSpecifier":
                aligns.append(spec["operand"])
                self.attributes_read_before(spec, specs)
                self.operand_errors(spec["operand"])
        words = self.spec_words(specs)
        if not standalone and not nameless:
            self.check_target_type(specs, declarator)
        if base is None:
            plain = " ".join(w for w in words.split() if w not in _QUALS)
            if not plain:
                # C89 implicit int (`main()`, `static x;`; GNU mode): the type is int
                plain = "int"
                words = (words + " int").strip()
            base = (plain, ())
        return {"storage": storage, "quals": quals, "funcspecs": funcspecs, "base": base, "words": words,
                "created": created, "align": aligns, "typeof_dims": typeof_dims, "specifiers": specs, "held": held}

    def check_param_target_types(self, chain):
        """The parameters of the function declarators of ``chain`` are converted (and their unsupported types
        reported) before the declaration specifiers of the declaration they are in (Clang: the parameter list is
        parsed with the declarator, ConvertDeclSpecToType of the declaration comes after)."""
        for d in chain:
            if d["type"] == "FunctionDeclarator":
                for param in d.get("parameters") or ():
                    if param.get("type") == "Parameter":
                        self.check_target_type(param["specifiers"], param.get("declarator"))

    def check_target_type(self, specs, declarator=None):
        """Clang's err_type_unsupported at the type specifier (ConvertDeclSpecToType): `__int128` where the target
        has no 128-bit integer (32-bit ARM), `__float128` where it has no __float128 (ARM, AArch64: only x86-64
        here has it).  The parser recorded where the keyword is (TARGET_TYPE_KEYWORDS)."""
        if declarator is not None and self.check_on:
            self.check_param_target_types(self.chain(declarator)[1])
        found = self.positions.get(("type_keyword", id(specs)))
        if found is None:
            return
        name, offset = found
        target = self.builtin_target()
        if (name == "__float128" and target != "x86") or (name == "__int128" and target == "arm") \
                or (name == "__bf16" and target == "arm" and not self.arm_hard_float()):
            reported = self.__dict__.setdefault("target_type_reported", set())
            if offset not in reported:
                reported.add(offset)
                self.acting_on(self.name_offset(declarator) if declarator is not None else self.acting,
                               self.type_reject, offset, f"{name} is not supported on this target")

    def typeof_type(self, spec):
        """The ctype ``__typeof__(…)`` names: of a type name, or of an expression whose type the constant
        evaluator's ``type_of`` knows (a variable, a call of a declared function, member access, …); otherwise
        Unresolved(what=type, reason=typeof) as before."""
        operand = spec["operand"]
        ct = None
        if operand.get("type") == "TypeName":
            ct = self.type_name(operand)
            self.typeof_dims[id(spec)] = self.array_dims(self.chain(operand["declarator"])[1])
        else:
            try:
                typed = self.evaluator.type_of(operand)
            except (KeyError, TypeError, AttributeError):
                typed = None
            if typed is not None and typed[0] is not None:
                ct = typed[0]
                self.typeof_dims[id(spec)] = list(typed[1] or [])
        if ct is None or (isinstance(ct[0], tuple) and len(ct[0]) == 3):
            return (self.raw(spec) or "typeof", M.REASON_TYPEOF, spec), ()
        return ct

    def type_name(self, type_name):
        info = self.specs(type_name["specifiers"], declarator=type_name["declarator"])
        _, chain = self.chain(type_name["declarator"])
        base = info["base"]
        found = self.type_name_attributes(type_name) if self.type_attribute_offsets else []
        if found and chain:             # (one of a chunk is of the type there: check_type_name)
            found = [f for f in found if f[1] not in _VECTOR_KINDS or not self.chunk_attribute(f[0], chain)]
        if found:
            # (`(__attribute__((vector_size(16))) int)`: a type attribute of the type name makes the vector of
            # the specifier type — audit9 T)
            self.about(self.made_with(type_name))
            typed = []
            held = self.hold(lambda: typed.append(self.typed_by_attributes(base, found, [], 0, info.get("words", ""))))
            if not getattr(self, "in_evaluator", 0):    # (a type name read again: its errors are those of the first time)
                self.release(held)
            typed = typed[0]
            base = typed if typed is not None else base
        return (base[0], self.derivs(chain) + base[1])

    def type_name_of(self, node, type_name, start=50, record=True, evaluated=False):
        """A type name used by an operator: ``operand_type``, type edges and its array bounds as nodes."""
        if (self.attribute_offsets and self.type_name_groups(type_name) != ([], []) or any(
                isinstance(s, dict) and s.get("type") == "AtomicType" for s in type_name["specifiers"]) or any(
                d["type"] == "ArrayDeclarator" and isinstance(d.get("size"), dict) and not self.read_at_once(d["size"])
                for d in self.chain(type_name["declarator"])[1])) \
                and not self.defines_tag(type_name):
            # (the bounds are read before the type is made: `sizeof(__attribute__((regparm(9))) int[y.m])`)
            self.type_name_read(type_name)
        made = []                           # (declares a tag it names first: `sizeof(struct X[1])`)
        held = self.hold(lambda: made.append(self.type_name(type_name)))
        ct = made[0]
        # (`_Atomic( )` makes its type with the type name's: `sizeof(_Atomic(int [2]) __attribute__((aligned(08))))`)
        held = [(*kept[:2], self.made_with(type_name), *kept[3:]) if kept[1].startswith("_Atomic cannot be applied")
                and any(kept[2] is spec for spec in type_name["specifiers"]) else kept for kept in held]
        # (the vector of its specifiers is made with the type, after its parameters are read)
        vectors = [kept for kept in held if re.match(r"(?:zero )?vector size|invalid vector element type", kept[1])]
        self.release([kept for kept in held if kept not in vectors])
        self.check_type_name(type_name)
        self.release(vectors)
        if record:
            self.nodes[node].setdefault("operand_type", self.type_text(type_name))
        self.type_edge(node, ct)
        self.unresolved_type_edge(node, ct)
        _, chain = self.chain(type_name["declarator"])
        self.attach_typeof(node, type_name["specifiers"], start=start - 10)
        self.bounds(node, chain, start=start, evaluated=evaluated)
        return ct

    def type_target(self, ct):
        """The named Type a ctype refers to, and the relation of the first derivation."""
        if ct is None or not isinstance(ct[0], int):
            return None, None
        derivs = ct[1]
        relation = M.OF if not derivs else M.POINTER_TO if derivs[0] in (PTR, FUN) else M.ARRAY_OF
        return ct[0], relation

    def type_edge(self, node, ct, relation=None):
        target, rel = self.type_target(ct)
        if target is not None:
            self.edge(node, target, M.TYPE_LAYER, relation=relation or rel)

    def unresolved_type_edge(self, node, ct, relation=None):
        """A type that cannot be named (unknown typedef name, ``typeof``) → Unresolved(what=type)."""
        if ct is None or not isinstance(ct[0], tuple):
            return
        name, reason, src = ct[0]
        target = self.unresolved_named(M.WHAT_TYPE, name, src, reason)
        derivs = ct[1]
        rel = relation or (M.OF if not derivs else M.POINTER_TO if derivs[0] in (PTR, FUN) else M.ARRAY_OF)
        self.edge(node, target, M.TYPE_LAYER, relation=rel)

    def tag_idspec(self, keyword, tag, loc):
        if self.fn is not None:
            return self.num()
        name = f"{keyword} {tag}" if tag else f"{keyword}@{loc[1] if loc else 0}"
        return ("s", loc[0] if loc else self.main, name)

    def tag(self, spec, standalone=False):
        """(the Type node of a struct / union / enum specifier, whether it defines it).  A type name that is evaluated is
        read where its scope may not be open (`int f(int p[sizeof(enum t *)]); struct t *y;`): the tag it names first is
        kept for the builder, which declares it in its place; spec 12.22.24 L2."""
        name = spec["tag"]
        if not name or not getattr(self, "in_evaluator", 0):
            return self.tag_node(spec, standalone)
        scope = self.tags[-1]
        before = scope.get(name)
        found = self.tag_node(spec, standalone)
        if before is None:
            scope.pop(name, None)
        else:
            scope[name] = before
        return found

    def declare_again(self, tree):
        """The tags the definition ``tree`` defines, its own and those among its members, in the scope open now."""
        pending = [tree]
        while pending:
            x = pending.pop()
            if isinstance(x, list):
                pending.extend(x)
            elif isinstance(x, dict) and x.get("type") != "FunctionDeclarator":
                found = self.defined_tags.get(id(x)) if x.get("tag") else None
                if found is not None and self.tags[-1].get(x["tag"]) is None:
                    self.tags[-1][x["tag"]] = found
                pending.extend(v for v in x.values() if isinstance(v, (dict, list)))

    def tag_node(self, spec, standalone=False):
        keyword = {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum"}[spec["type"]]
        tag = spec["tag"]
        body = spec.get("members") if keyword != "enum" else spec.get("enumerators")
        done = self.defined_tags.get(id(spec)) if body is not None else None
        if done is not None:
            # (the same definition read again — a type name the evaluator reads for `sizeof(struct S {…})`, then
            # the builder: one declaration, Clang's TagDecl)
            if not getattr(self, "in_evaluator", 0):
                self.declare_again(spec)        # (where the builder reads it: the body of a definition sees it)
            return done, True
        fixed = keyword == "enum" and spec.get("fixedType") is not None
        fixed_name = self.fixed_enum_type(spec) if fixed else None
        groups = self.tag_reference_groups(spec) if body is None else ()
        self.check_attribute_parse(groups)
        self.check_tag(spec, keyword, standalone)
        if groups:
            self.check_attribute_sema(groups, "enum" if keyword == "enum" else "tag", None, tag or "")
        if body is None:
            if tag:
                found = self.tags[-1].get(tag) if standalone or fixed else self.lookup_tag(tag)
                if found is not None:
                    if keyword == "enum":
                        self.check_enum_redeclaration(spec, found, fixed, fixed_name, standalone)
                    if standalone and self.attribute_offsets and not self.nodes[found].get("is_complete"):
                        self.forward_attributes.setdefault(found, []).extend(
                            self.attributes_in(self.start_of(spec), self.end_of(spec)))
                    return found, False
            node = self.evaluated_tags.get(id(spec))
            if node is None and tag and getattr(self, "in_evaluator", 0):
                # (the same tag named twice before it is declared: `_Generic((struct s *)0, struct s *: 8)`)
                node = next((made for scope, name, kind, made in self.evaluated_names
                             if scope is self.tags[-1] and (name, kind) == (tag, keyword)), None)
            if node is None:
                node = self.new_type(spec, keyword, tag, complete=fixed)
            elif tag:
                self.tags[-1][tag] = node
            if getattr(self, "in_evaluator", 0):
                self.evaluated_tags[id(spec)] = node
                if tag:
                    self.evaluated_names.append((self.tags[-1], tag, keyword, node))
            self.forward_attributes[node] = self.attributes_in(self.start_of(spec), self.end_of(spec))
            if fixed:
                self.set_fixed_enum(node, fixed_name)
            return node, False
        node = self.tags[-1].get(tag) if tag else None
        if node is not None and keyword == "enum":
            self.check_enum_redeclaration(spec, node, fixed, fixed_name, True)
        if node is not None and (not self.nodes[node]["is_complete"] or
                                 (keyword == "enum" and node not in self.enum_defined)):
            loc = self.loc(spec)
            if loc is not None:
                self.relocate(node, loc)
            self.nodes[node]["is_complete"] = True
        else:
            node = self.new_type(spec, keyword, tag, complete=True)
        self.record_layout_attrs(node, spec)
        head, tail = self.tag_attribute_groups.get(id(spec), ([], []))
        # (ActOnTag: the attributes before the body; ActOnFields / ActOnEnumBody: those after it — audit8 R17)
        self.check_attribute_parse(head)
        self.check_attribute_sema(head, "enum" if keyword == "enum" else "tag", None, tag or "")
        self.defined_tags[id(spec)] = node
        if keyword == "enum":
            if fixed:
                self.set_fixed_enum(node, fixed_name)
            self.enum_defined.add(node)
            # (incomplete until its `}`, but for a fixed one: `enum e { A = 8, B = sizeof(enum e) };`; spec 12.22.25 M6)
            opened = not fixed and node not in self.defining
            if opened:
                self.defining.add(node)
            try:
                self.enumerators(node, spec)
            finally:
                if opened:
                    self.defining.discard(node)
        else:
            self.members(node, spec, keyword, tag)
        if keyword == "enum":           # (a struct's: member_list, before ActOnFields)
            self.check_attribute_parse(tail)
        self.check_attribute_sema(tail, "enum" if keyword == "enum" else "tag", None, tag or "")
        return node, True

    def new_type(self, spec, keyword, tag, complete):
        loc = self.placed(spec)
        node = self.add(M.TYPE, None, self.tag_idspec(keyword, tag, loc), loc=loc, name=tag or "",
                        category=keyword, is_complete=complete, anonymous=not tag,
                        file_scope=self.fn is None and len(self.tags) == 1)
        if tag:
            self.tags[-1][tag] = node
        return node

    def relocate(self, node, loc):
        data = self.nodes[node]
        _set_loc(data, loc)
        spec = self.idspec[node]
        if spec[0] == "s":
            self.idspec[node] = ("s", loc[0], spec[2])

    def type_label(self, node):
        data = self.nodes[node]
        if data["name"]:
            return f"{data['category']} {data['name']}"
        return f"{data['category']}@{data['line']}"

    def members(self, node, spec, keyword, tag):
        self.defining.add(node)
        try:
            self.member_list(node, spec, keyword, tag)
        finally:
            self.defining.discard(node)

    def member_list(self, node, spec, keyword, tag):
        label = self.type_label(node)
        index = 0
        seen, flexible = set(), []
        for member in spec["members"]:
            if member["type"] != "MemberDeclaration":
                continue
            info = self.specs(member["specifiers"], nameless=not member["members"], hold_type=True, declarator=next(
                (field["declarator"] for field in member["members"][:1]), None))
            for nested in info["created"]:
                self.ast(node, nested, "member", index)
                index += 1
            if not member["members"]:
                self.nameless_attributes(member)
                for nested in info["created"]:
                    if self.nodes[nested]["anonymous"] and self.nodes[nested]["category"] in _STRUCTS:
                        holder = self.field_holder(node, nested, member, label)
                        self.check_anonymous_member(nested, seen)
                        flexible.append(("<anonymous>", self.var_ft.get(holder), None))
                        stack = [nested]
                        while stack:
                            for inner_name, inner in self.fields.get(stack.pop(), ()):
                                if inner_name is None:
                                    inner_t = self.var_ft.get(inner)
                                    if inner_t is not None and inner_t[0] == "s":
                                        stack.append(inner_t[1])
                                else:
                                    seen.add(inner_name)
                        self.fields[node].append((None, holder))
                        self.layout_items[node].append(holder)
                        self.ast(node, holder, "member", index)      # Clang's unnamed FieldDecl
                        index += 1
                continue
            first_field = True
            for field in member["members"]:
                if field["declarator"] is None:
                    if field.get("width") is not None:
                        # (its attributes are read and acted on as a named one's: spec 12.22.24 L8)
                        groups = self.member_attribute_groups(member, field) if self.attribute_offsets else []
                        at = self.start_of(field["width"])
                        field_ft = self.unnamed_ft(member, field, info)
                        colon = self.source.rfind(":", 0, at) if at is not None else self.start_of(member)
                        self.check_attribute_parse([g for g in groups if at is None or g < at])
                        if (groups or info.get("held")) and not self.names_unresolved(field["width"]):
                            # (the attributes of its type are made with the declarator, before ActOnField)
                            self.operand_errors(field["width"])
                            self.check_attribute_parse([g for g in groups if at is not None and g > at])
                            held, info["held"] = info.get("held") or (), ()
                            self.acting_on(("later", colon), self.release, [kept[:3] for kept in held])
                            counts = self.type_attribute_errors(groups, [], None, self.specified_ft(info))
                            self.acting_on(("later", colon), self.release, [kept[:3] for kept in counts[0] + counts[1]])
                        self.acting_on(("later", colon), self.check_member, node, None,
                                       field_ft, None, [], field["width"], None,
                                       self.leading_attributes(self.start_of(member)), seen)
                        index = self.unnamed_bitfield(node, field, member, info, label, index, field_ft)
                        self.check_attribute_parse([g for g in groups if at is not None and g > at])
                        # (its `aligned` / `packed` / `mode` place it as a named one's do — audit8 R22)
                        position = next(i for i, f in enumerate(member["members"]) if f is field)
                        following = member["members"][position + 1:]
                        modes = self.hold(self.member_layout_attrs, self.layout_items[node][-1], member, field,
                                          following[0] if following else None)
                        sema = self.hold(self.check_attribute_sema, groups, "field", field_ft, "",
                                         spec_start=self.start_of(member)) if groups else []
                        # (the vector type is made with the declarator's, before the attributes of the declaration)
                        vectors = [kept for kept in modes if "vector" in kept[1]]
                        made = vectors + self.attributes_as_written(
                            self.by_place(sema, [kept for kept in modes if kept not in vectors]),
                            self.hold(self.check_alignas, info, info["base"], [], None, (), True))
                        self.acting_on(("later", colon), self.release, [kept[:3] for kept in made])
                    continue
                name, chain = self.chain(field["declarator"])
                own = self.name_offset(field["declarator"])     # (Sema of this declarator: acting_on; audit9 Zc)
                variably = self.hold(self.acting_on, own, self.fix_variably_modified, chain, "field", own, info=info)
                ct = (info["base"][0], self.derivs(chain) + info["base"][1])
                width = field.get("width")
                first_declarator = next((f["declarator"] for f in member["members"] if f["declarator"] is not None),
                                        None)
                marks, declared_at = self.noreturn_marks(
                    self.leading_attrs(self.start_of(member)), field["declarator"],
                    self.trailing_attrs(self.end_of(field["declarator"])), member["specifiers"],
                    self.start_of(first_declarator))
                self.check_noreturn_appertains(declared_at)
                saved_member = self.cur_member
                position = next(i for i, f in enumerate(member["members"]) if f is field)
                self.cur_member = (member, field, member["members"][position + 1]
                                   if position + 1 < len(member["members"]) else None)
                groups = self.member_attribute_groups(member, field)
                leading, trailing = self.attributes_beside(groups, field["declarator"])
                self.check_attribute_parse(leading)
                trailing = self.attributes_before_parameters(chain, trailing)
                self.check_parameter_shapes(chain)
                # (the width is read before the declarator is acted on; its value is one of ActOnField's checks, before
                # the attributes: spec 12.22.23 K7)
                early = width is not None and not has_statement_expression(width) and not self.names_unresolved(width) \
                    and self.read_at_once(width, assignments=True)
                if early:
                    self.bound_errors(chain, ())
                    self.operand_errors(width)
                typed = []
                try:
                    self.type_attributes(own, lambda: typed.append(self.declaration_ft(info, chain, marks=marks)))
                    field_ft = typed[0]
                    # (one that `mode` changes: as it is written, for the checks before the attributes)
                    member_ft = field_ft if field_ft is not None else self.derive_ft(self.info_ft(info), chain)
                finally:
                    self.cur_member = saved_member
                field_at = self.name_offset(field["declarator"])
                shape = self.hold(self.check_attribute_parse, trailing)
                shape += self.hold(self.release_specified, info)
                first, last, modes = self.made_type_errors(
                    member, field, member["members"][position + 1] if position + 1 < len(member["members"]) else None,
                    info, chain, own)
                first, last = self.with_chunks(first, last, chain, own)
                counts = self.type_attribute_errors(groups, chain, own,
                                                 self.specified_ft(info))
                shape += self.in_place(counts[0], first)
                near, last = self.near_attributes(self.in_place(counts[1], last), own)
                shape += self.hold(self.acting_on, own, self.check_declarator_shape, self.specified_ft(info), chain,
                                  name, info.get("specifiers"), near)
                prebuilt = None
                if width is not None and self.fn is not None and _has_statement_expression(width):
                    self.nonfn_ctx += 1
                    try:
                        prebuilt = self.expr(width)     # (its body's scopes are needed to evaluate it: audit9 O)
                    finally:
                        self.nonfn_ctx -= 1
                # (the range of a width is checked with the other checks of VerifyBitField (check_bitfield, held),
                # with its folded value, after the width's own diagnostics - audit9 U B1/B2)
                # (Sema::ActOnField: CheckFieldDecl, then the attributes; audit9 Zg)
                later = last + variably + self.hold(self.acting_on, ("later", own), self.check_member, node, name, member_ft, field_at, chain,
                                  width, None, self.start_of(member), seen)
                bit_width = self.folded(width) if width is not None else None   # None when not solved
                held = None
                if width is not None:
                    held = self.hold(self.acting_on, ("later", own), self.check_bitfield, width, bit_width, name,
                                     self.name_offset(field["declarator"]), member_ft, self.start_of(member))
                if early:
                    later, held = later + held, None
                later += self.attributes_as_written(
                    self.by_place(self.hold(
                        self.acting_on, ("later", own), self.check_attribute_sema, groups, "field", field_ft, name,
                        declarator=field["declarator"], spec_start=self.start_of(member)), modes),
                    self.hold(self.acting_on, ("later", own), self.check_alignas, info, ct, self.array_dims(chain),
                              field_ft, groups, width is not None))
                seen.add(name)
                flexible.append((name, field_ft, field_at))
                idspec = self.num() if self.fn is not None else ("s", self.nodes[node]["file"], f"{label}.{name}")
                var = self.add(M.VAR, None, idspec, loc=self.where(self.declarator_loc(field, field["declarator"])),
                               name=name, type=self.render(info["words"], chain),
                               type_value=self.render(info["words"], chain, True),
                               role="field", storage="", qualifiers=info["quals"],
                               pointer_depth=self.derivs(chain).count(PTR), array_dims=self.dims(chain),
                               bit_width=bit_width, scope=label)
                self.ctype[var] = ct
                self.var_ft[var] = field_ft
                self.field_offsets[var] = field_at
                self.ast(node, var, "member", index)
                index += 1
                self.edge(node, var, M.TYPE_LAYER, relation=M.MEMBER)
                self.type_edge(var, ct)
                self.fields[node].append((name, var))
                self.field_owner[var] = node
                if self.nodes[node].get("category") == "union":
                    self.union_fields.add(var)
                self.layout_items[node].append(var)
                if first_field:
                    self.attach_typeof(var, member["specifiers"])
                    first_field = False
                saved = self.owner
                if self.fn is None:
                    self.owner = (self.nodes[var]["file"], f"{label}.{name}")
                self.var_dims[var] = self.array_dims(chain)
                self.nodes[var]["array_lengths"] = self.var_dims[var]
                if width is not None and (shape or later or held) and not has_statement_expression(width) \
                        and not self.names_unresolved(width):
                    # (braces in it, `x : (int){ y.m }`: what is wrong in the width is found as it is read)
                    shape = self.with_built(width, ()) + shape
                outer_held, self.decl_held = self.decl_held, (shape, later, self.held_rejects)
                self.acting_on(own, self.bounds, var, chain, evaluated=False, declared=True)
                self.decl_held = outer_held
                if width is not None:
                    self.bitfield_vars.add(var)
                    self.nonfn_ctx += 1
                    try:
                        built = prebuilt if prebuilt is not None else self.expr(width)
                    finally:
                        self.nonfn_ctx -= 1
                    self.ast(var, built, "width", 90)
                    if has_statement_expression(width):
                        held = self.refold_bitfield(var, width, name, field_ft, field_at, member) or held
                    self.acting_on(own, self.release, held, width)      # (after the expression's own checks: Clang's order)
                    self.check_value_known(width, self.nodes[var].get("bit_width"), "bit-field width")
                explicit = [self.kept_alignment(self.alignment_value(a)) for a in info["align"]]
                if explicit:
                    self.field_aligns[var] = max((a for a in explicit if a), default=0) or None
                position = next(i for i, f in enumerate(member["members"]) if f is field)
                following = member["members"][position + 1:]
                self.type_attributes(own, self.member_layout_attrs, var, member, field, following[0] if following else None)
                self.note_object_format(var, groups)
                self.acting_on(None, self.alignments, var, info["align"])
                self.owner = saved
        for member in spec["members"]:
            if member["type"] == "StaticAssertion":
                self.ast(node, self.static_assert(member), "member", index)
                index += 1
        self.member_spec = spec
        # (the attributes after the `}` are read before ActOnFields, the struct not complete yet; spec 12.22.22)
        self.check_attribute_parse(self.tag_attribute_groups.get(id(spec), ([], []))[1])
        self.check_flexible_members(node, keyword, flexible)      # (ActOnFields: after the members' own errors)
        if not seen and any(member["type"] == "MemberDeclaration" for member in spec["members"]):
            # (Clang's ActOnFields, C: a struct / union with members but none named — only unnamed bit-fields, or
            # tags and types without declarators — ext_no_named_members_in_struct_union, at the keyword)
            self.about(spec)
            self.type_reject(self.start_of(spec), f"{keyword} without named members is a GNU extension", "pedantic")

    def unnamed_ft(self, member, field, info):
        """The type of an unnamed bit-field, with its own attributes (not those of the other members)."""
        position = next(i for i, f in enumerate(member["members"]) if f is field)
        following = member["members"][position + 1:]
        saved, self.cur_member = self.cur_member, (member, field, following[0] if following else None)
        try:
            made = self.declaration_ft(info, [])
            if made is None and not any(f[1] in _VECTOR_KINDS for found in self.vector_attribute_scope() or () for f in found):
                return self.info_ft(info)       # (one that `mode` changes: as it is written)
            return made
        finally:
            self.cur_member = saved

    def unnamed_bitfield(self, node, field, member, info, label, index, field_ft):
        """``int : 3;`` — no member to initialize or name, but a place in the layout (and Clang's FieldDecl):
        Var(role field, name "", unnamed=True), placed where Clang places it (the start of the member
        declaration)."""
        width = field["width"]
        prebuilt = self.expr(width) if self.fn is not None and _has_statement_expression(width) else None
        begins = self.leading_attributes(self.start_of(member))
        at = self.start_of(width)
        colon = self.source.rfind(":", 0, at) if at is not None else begins        # (its place for source_map: member_in_width)
        held = self.hold(self.acting_on, ("later", colon), self.check_bitfield, width, self.folded(width), None, begins,
                         field_ft, begins)
        loc = self.loc(member)
        ct = (info["base"][0], info["base"][1])
        idspec = self.num() if self.fn is not None else ("s", self.nodes[node]["file"], f"{label}.:{index}")
        var = self.add(M.VAR, None, idspec, loc=self.where(loc), name="", type=info["words"], role="field",
                       storage="", qualifiers=info["quals"], pointer_depth=0, array_dims=[],
                       bit_width=self.folded(width), scope=label, unnamed=True)
        self.ctype[var] = ct
        self.ast(node, var, "member", index)
        self.edge(node, var, M.TYPE_LAYER, relation=M.MEMBER)
        self.bitfield_vars.add(var)
        self.layout_items[node].append(var)
        saved = self.owner
        if self.fn is None:
            self.owner = (self.nodes[var]["file"], f"{label}.:")
        self.ast(var, prebuilt if prebuilt is not None else self.expr(width), "width", 90)
        if has_statement_expression(width):
            # (audit9 N's refold also runs the "exceeds the width of its type" check, which the unnamed path has
            # nowhere else - also when O's prebuilt expression already let the first fold succeed)
            held = self.refold_bitfield(var, width, None, field_ft, None, member) or held
        self.release(held, width)
        self.check_value_known(width, self.nodes[var].get("bit_width"), "bit-field width")
        self.owner = saved
        return index + 1

    def refold_bitfield(self, var, width, name, field_ft, field_at, member):
        """(audit9 N) A width with a GNU statement expression, folded again once built (its names are known then):
        the width and the checks of VerifyBitField with it; the checks kept (``hold``), or None when it still does
        not fold."""
        value = self.folded(width)
        if not isinstance(value, int):
            return None
        self.nodes[var]["bit_width"] = value
        return self.hold(self.acting_on, field_at, self.check_bitfield, width, value, name,
                         field_at if name is not None else self.start_of(member), field_ft, self.start_of(member))

    def alignment_value(self, operand):
        """The value of ``_Alignas(type)`` / ``_Alignas(constant)``, or None."""
        if operand.get("type") == "TypeName":
            found = self.evaluator.size_align(self.type_name(operand),
                                              self.array_dims(self.chain(operand["declarator"])[1]))
            return None if found is None else found[1]
        return self.constant(operand)

    def field_holder(self, owner, nested, member, label):
        """An anonymous struct/union member: a nameless field Var typed by the nested Type."""
        idspec = self.num() if self.fn is not None else ("s", self.nodes[owner]["file"],
                                                         f"{label}.{self.type_label(nested)}")
        var = self.add(M.VAR, member, idspec, name="", type=self.type_label(nested), role="field", storage="",
                       qualifiers=[], pointer_depth=0, array_dims=[], bit_width=None, scope=label, anonymous=True)
        self.ctype[var] = (nested, ())
        self.var_ft[var] = self.tag_ft(nested)
        self.edge(owner, var, M.TYPE_LAYER, relation=M.MEMBER)
        self.edge(var, nested, M.TYPE_LAYER, relation=M.OF)
        return var

    def fixed_enum_type(self, spec):
        """The integer type of `enum E : T` (audit7 R7): T unqualified when it is a builtin integer type, else
        Clang's CheckEnumUnderlyingType error "non-integral type 'T' is an invalid underlying type" at T (for
        `_Atomic(T)`, at T); None when it is not known."""
        base = spec["fixedType"]
        if any(isinstance(s, dict) and (s.get("members") is not None or s.get("enumerators") is not None)
               for s in base.get("specifiers") or ()):
            self.specs(base["specifiers"])     # (`enum E : struct S { … }`: the tag it defines, then the error)
        t = self.type_name_ft(base)
        if t is None:
            return None
        if t[0] == "b" and t[1] in _ENUM_BASE_TYPES and "_Atomic" not in t[2]:
            return t[1]
        at = self.start_of(base)
        atomic = next((s for s in base.get("specifiers") or () if isinstance(s, dict) and
                       s.get("type") == "AtomicType"), None)
        if atomic is not None and self.start_of(atomic.get("target")) is not None:
            at = self.start_of(atomic["target"])
        self.about(base)
        self.type_reject(at, f"non-integral type {self.show(t)} is an invalid underlying type")
        return None

    def set_fixed_enum(self, node, name):
        """An enumeration with a fixed underlying type: its integer type (Type.fixed_type: "unsigned char", …;
        "" when the type written is not one — Clang reported it)."""
        self.enum_fixed[node] = name
        self.nodes[node]["fixed_type"] = name or ""

    def check_enum_redeclaration(self, spec, found, fixed, fixed_name, declaration):
        """`enum E` again in a scope (Clang's ActOnTag): a fixed underlying type must be the one declared first;
        a fixed enumeration declared (`enum E;`) or defined again without one, or one declared without one and
        then with one, is an error — at the tag."""
        if not self.check_on or self.nodes[found].get("category") != "enum":
            return
        # (Clang's ActOnTag runs once the base is read: after the extension diagnostic at its `:`)
        self.about(spec.get("fixedType"))
        at = self.tag_name_offset(spec)
        was_fixed = found in self.enum_fixed
        if fixed and was_fixed:
            old = self.enum_fixed[found]
            if old is not None and fixed_name is not None and old != fixed_name:
                self.type_reject(at, f"enumeration redeclared with different underlying type '{fixed_name}' "
                                     f"(was '{old}')")
        elif fixed:
            self.type_reject(at, "enumeration previously declared with nonfixed underlying type")
        elif was_fixed and declaration:
            self.type_reject(at, "enumeration previously declared with fixed underlying type")

    def enumerators(self, node, spec):
        value = 0
        fixed = node in self.enum_fixed
        fixed_name = self.enum_fixed.get(node)
        width = self.evaluator.int_type(fixed_name) if fixed_name is not None else None
        if width is not None and fixed_name == "_Bool":
            width = (1, False)
        for index, item in enumerate(spec["enumerators"]):
            name = item["name"]
            self.check_enumerator_name(name, self.start_of(item))
            idspec = self.num() if self.fn is not None else ("s", (self.placed(item))[0], name)
            # the attributes after the enumerator's name (GNU, then C23: Parser::ParseEnumBody), parsed before its
            # value, acted on after it (ActOnEnumConstant: CheckEnumConstant, then ProcessDeclAttributeList; audit9)
            following = spec["enumerators"][index + 1] if index + 1 < len(spec["enumerators"]) else None
            name_end = self.start_of(item) + len(name) if self.start_of(item) is not None else None
            groups = self.group_offsets(name_end, self.start_of(item["value"]) if item["value"] is not None else
                                        self.start_of(following) if following is not None else self.end_of(spec))
            self.check_attribute_parse(groups)
            held = None
            prebuilt = None
            if item["value"] is not None and self.fn is not None and _has_statement_expression(item["value"]):
                # (the evaluation of a statement expression needs the scopes its blocks are built with: the
                # expression is walked first — audit9 O: the place Clang's first note is at)
                self.nonfn_ctx += 1
                try:
                    prebuilt = self.expr(item["value"])
                finally:
                    self.nonfn_ctx -= 1
            if item["value"] is not None:
                if prebuilt is None and (self.attribute_offsets or self.names_tag(item["value"])) \
                        and self.read_at_once(item["value"]):
                    self.operand_errors(item["value"])      # (the attributes in its type names, before it is evaluated)
                # (with a name that is not declared the value is not evaluated: that name is reported as it is read)
                found = None if self.names_unresolved(item["value"]) and prebuilt is None else self.folded(item["value"])
                value = found if isinstance(found, int) else None
                held = self.hold(self.check_enumerator_value, item, value, width, fixed, fixed_name)
                if width is not None and value is not None:
                    value = _wrap_int(value, *width)
            elif index and width is not None and value is not None and not _representable(value, *width):
                # (the previous value + 1 does not fit: err_enumerator_wrapped, with the value)
                self.about(None)
                self.type_reject(self.start_of(item), f"enumerator value {value} is not representable in the "
                                                      f"underlying type '{fixed_name}'")
            self.check_predeclared_typedef(name, self.start_of(item), None, enumerator=True)
            var = self.add(M.VAR, item, idspec, name=name, type=self.type_label(node), role="enumerator",
                           storage="", qualifiers=[], pointer_depth=0, array_dims=[], bit_width=None,
                           scope=self.fn.name if self.fn is not None else "file")
            if value is not None:
                self.nodes[var]["value"] = value
            self.enum_members[node].append(var)
            self.ctype[var] = ("int", ())
            if fixed and fixed_name is not None:
                # (an enumeration constant of a fixed enumeration has its underlying type: Clang's ActOnEnumBody)
                self.ctype[var] = (fixed_name, ())
                self.enum_const_type[var] = fixed_name
            self.ast(node, var, "member", index)
            self.edge(node, var, M.TYPE_LAYER, relation=M.MEMBER)
            if item["value"] is not None:
                saved = self.owner
                if self.fn is None:
                    self.owner = (self.nodes[var]["file"], name)
                self.nonfn_ctx += 1
                try:
                    built = prebuilt if prebuilt is not None else self.expr(item["value"])
                finally:
                    self.nonfn_ctx -= 1
                self.ast(var, built, "value", 0)
                self.owner = saved
                if value is None and has_statement_expression(item["value"]):
                    # (audit9 N: folded again once built - the names its statement expressions declare are known)
                    found = self.folded(item["value"])
                    if isinstance(found, int):
                        value = found
                        held = self.hold(self.check_enumerator_value, item, value, width, fixed, fixed_name)
                        if width is not None:
                            value = _wrap_int(value, *width)
                        self.nodes[var]["value"] = value
                self.release(held, item["value"])     # (after the expression's own checks: Clang's order)
                self.check_value_known(item["value"], value, "enumerator")
            if groups:
                self.check_attribute_sema(groups, "enumerator", None, name)
            self.scopes[-1][name] = var
            value = value + 1 if isinstance(value, int) else None
        if not fixed:
            # (Clang's ActOnEnumBody in C: a constant whose value is no int has the enumeration's integer type)
            best = self.underlying(node)
            for var in self.enum_members[node]:
                found = self.nodes[var].get("value")
                if best is not None and isinstance(found, int) and not -(1 << 31) <= found < (1 << 31):
                    self.ctype[var] = (best, ())
                    self.enum_const_type[var] = best

    def check_bitfield(self, width, value, name, offset, field_ft=None, member_offset=None):
        """A bit-field's width: an integer constant expression (VerifyIntegerConstantExpression), then VerifyBitField:
        negative, zero for a named one, wider than its type - with the value GNU folding gives it (`int a : (0, 33)`,
        `const int k = 33; … : k`: audit9 U B1)."""
        self.check_ice(width, "bit-field")
        self.check_bitfield_width(width, value, name, offset)
        if isinstance(value, int) and value > 0 and field_ft is not None:
            self.check_bitfield_exceeds(name, field_ft, value, offset, member_offset)

    def check_enumerator_value(self, item, value, width, fixed, fixed_name):
        """The value of an enumerator written with one: an integer constant expression (VerifyIntegerConstantExpression)
        that a fixed underlying type can represent (CheckEnumConstant, in C), else in the range of int."""
        self.check_ice(item["value"], "enumerator")
        if width is not None and value is not None:
            # (Clang's CheckEnumConstant with a fixed underlying type, in C: the value must be representable in it,
            # then it is converted to it)
            if not _representable(value, *width):
                self.about(None)
                self.type_reject(self.start_of(item), f"enumerator value is not representable in the underlying "
                                                      f"type '{fixed_name}'")
        elif not fixed:
            self.check_enumerator_range(value, self.start_of(item), item)       # (once its value is read)

    def constant(self, node):
        """Integer value of an integer constant expression (C17 6.6, graph/c_constant.py), else None."""
        return self.evaluator.value(node)

    def folded(self, node):
        """The value Clang gives an integer constant expression it may fold (a case value, an enumerator, a bit-field
        width, a static assertion: VerifyIntegerConstantExpression with GNU folding, `const int k = 2; case k:`): the
        folded int without side effects, else None.  (In a constant context: Sema folds an integer constant
        expression with InConstantContext; ``vla_fold`` is the fold of TryToFixInvalidVariablyModifiedType.)"""
        return self.evaluator.fold_int(node, constant=True)

    def vla_fold(self, node):
        """Expr::EvaluateAsInt of an array bound Clang folds to fix a variably modified type (not in a constant
        context)."""
        return self.evaluator.fold_int(node)

    def wrapped(self, e, own=0):
        """``e`` is written inside parentheses of its own (Clang's ParenExpr), ``own`` pairs around it not counted
        (the parentheses of `if (…)`)."""
        start, end = self.start_of(e), self.end_of(e)
        if start is None or end is None:
            return False
        source = self.source
        levels = 0
        while True:
            before = start - 1
            while before >= 0 and source[before].isspace():
                before -= 1
            after = end
            while after < len(source) and source[after].isspace():
                after += 1
            if before >= 0 and source[before] == "(" and after < len(source) and source[after] == ")":
                start, end = before, after + 1
                levels += 1
                if levels > own:
                    return True
            else:
                return False

    def known_condition(self, expression, own=1):
        """The truth value Clang's CFG builder gives a condition (CFGBuilder::tryEvaluateBool), or None."""
        top = expression
        return self.evaluator.try_bool(expression, lambda e: self.wrapped(e, own if e is top else 0))

    def object_qualifiers(self, info, chain, depth=0):
        """The qualifiers of the object a declarator declares (of its elements for an array)."""
        for d in chain:
            if d["type"] == "PointerDeclarator":
                return set(d.get("qualifiers") or ())
            if d["type"] != "ArrayDeclarator":
                return set()
        quals = set(info["quals"])
        base = info["base"][0]
        if isinstance(base, int) and base in self.typedef_decl and depth < 32:
            quals |= self.object_qualifiers(*self.typedef_decl[base], depth=depth + 1)
        return quals

    def note_const_object(self, node, info, chain, init, ct):
        """A const, non-volatile object with an initializer: the value Clang's evaluator folds it to (read by
        c_constant when it folds a condition or a case value; its initializer is evaluated where it is written)."""
        if init is None:
            return
        quals = self.object_qualifiers(info, chain)
        if "const" not in quals or "volatile" in quals:
            return
        dims = list(self.var_dims.get(node) or []) + list(self.extra_dims.get(node, ()))
        value = self.evaluator.initial_value(init, ct, dims)
        if value is not None:
            self.const_fold[node] = value

    def dims(self, chain):
        return [self.raw(d["size"]) if d.get("size") is not None else "" for d in chain
                if d["type"] == "ArrayDeclarator"]

    # -- declarations ---------------------------------------------------------
    def declaration(self, decl):
        """Nodes declared by one Declaration, in order (Types it defines, then each declarator)."""
        saved, self.cur_decl = self.cur_decl, decl
        saved_item = self.cur_item, self.cur_following
        self.cur_item = self.cur_following = None
        self.label_groups = []
        try:
            made = self.declaration_nodes(decl)
            if self.label_groups:           # (those of the label before it: once the declaration is read and acted on)
                groups, self.label_groups = self.label_groups, []
                name = self.name_offset(decl["declarators"][-1]["declarator"]) if decl["declarators"] else None
                self.acting_on(("later", name), self.check_attribute_sema, groups, "label", None, declarator=decl)
            return made
        finally:
            self.cur_decl = saved
            self.cur_item, self.cur_following = saved_item

    def declaration_nodes(self, decl):
        standalone = not decl["declarators"]
        info = self.specs(decl["specifiers"], standalone, hold_type=True,
                          declarator=None if standalone else decl["declarators"][0]["declarator"])
        out = list(info["created"])
        if standalone and self.check_on:
            # (the attributes of what declares no name are read all the same: `__attribute__((aligned(y.m))) int;`)
            self.nameless_attributes(decl)
            # (`typeof(int[-1]);`: the type name of a typeof is checked though nothing is declared)
            for spec in decl["specifiers"]:
                if isinstance(spec, dict) and spec.get("type") == "GNUTypeof"                         and spec["operand"].get("type") == "TypeName":
                    for d in self.chain(spec["operand"]["declarator"])[1]:
                        if d["type"] == "ArrayDeclarator" and d.get("size") is not None:
                            self.check_bound(d["size"], self.constant(d["size"]))
        if standalone:
            for spec in decl["specifiers"]:
                if isinstance(spec, dict) and spec["type"] in ("StructSpecifier", "UnionSpecifier") \
                        and spec["members"] is None and spec["tag"]:
                    if self.tags[-1].get(spec["tag"]) is None:
                        continue            # (one of an outer scope: `struct s const;`)
                    out.append(self.tags[-1][spec["tag"]])
                    if self.fn is not None:
                        # a block-scope `struct S;` is a declaration of its own (Clang: a RecordDecl there), also
                        # when a definition later in the block completes the type (the Type moves there): its
                        # place goes on the decl edge (block()), as for a block-scope `extern`
                        self.block_decls.setdefault(out[-1], []).append(
                            (self.place_dict(self.placed(spec)), []))
        for position, item in enumerate(decl["declarators"]):
            self.cur_item = item
            self.cur_following = decl["declarators"][position + 1] if position + 1 < len(decl["declarators"]) \
                else None
            name, chain = self.chain(item["declarator"])
            derivs = self.derivs(chain)
            if "typedef" in info["storage"]:
                # (acting: what is not said otherwise is a later step of its Sema: audit9 Zc)
                out.append(self.acting_on(("later", self.name_offset(item["declarator"])), self.typedef, name, info, chain,
                                          item))
                if item.get("initializer") is not None:
                    self.acting_on(self.name_offset(item["declarator"]), self.check_initializer_allowed, name,
                                   self.name_offset(item["declarator"]), "typedef", item["initializer"])
            elif derivs[:1] == (FUN,):
                out.append(self.acting_on(("later", self.name_offset(item["declarator"])), self.declare_func, name, info,
                                          chain, decl, item))
                if item.get("initializer") is not None:
                    self.acting_on(self.name_offset(item["declarator"]), self.check_initializer_allowed, name,
                                   self.name_offset(item["declarator"]), "function", item["initializer"])
                continue
            elif not derivs and self.function_typedef(info["base"]) is not None:
                # `fn_t f;` with `typedef int fn_t(int);`: a function declaration (Clang: a FunctionDecl), with
                # the typedef's declarator for its type
                tinfo, tchain = self.function_typedef(info["base"])
                out.append(self.declare_func(name, {**info, "base": tinfo["base"], "words": tinfo["words"],
                                                    "specifiers": tinfo.get("specifiers")},
                                             tchain, decl, item, via_typedef=True,
                                             typedef_noreturn=fn_noreturn(self.tag_ft(info["base"][0]))))
                continue
            elif not derivs and self.typeof_redeclaration(name, decl["specifiers"]) is not None:
                # `__typeof__(time) time __asm__("__time64");` (musl's __REDIR): the function itself again
                out.append(self.typeof_redeclaration(name, decl["specifiers"]))
                self.acting_on(self.name_offset(item["declarator"]), self.redeclare_old_style, out[-1], name,
                               self.name_offset(item["declarator"]))
                self.scopes[-1][name] = out[-1]
                continue
            else:
                following = decl["declarators"][position + 1] if position + 1 < len(decl["declarators"]) else None
                out.append(self.acting_on(("later", self.name_offset(item["declarator"])), self.declare_var, name, info,
                                          chain, item))
                self.about(None)
                self.acting_on(("later", self.name_offset(item["declarator"])), self.var_layout_attrs, out[-1], info, item,
                               following)
            if position == 0:
                self.attach_typeof(out[-1], decl["specifiers"])
        return out

    def nameless_attributes(self, decl):
        """The arguments of the attributes of a declaration (or a member's) without a declarator, but for those of the
        structures and in the operands among its specifiers."""
        if not self.check_on or not self.attribute_offsets:
            return
        spans = [(self.start_of(s) or 0, self.end_of(s) or 0) for s in decl["specifiers"] if isinstance(s, dict)]
        self.acting_on(None, self.check_attribute_parse, [
            g for g in self.group_offsets(self.leading_attributes(self.start_of(decl)), self.end_of(decl))
            if not any(a <= g < b for a, b in spans)])

    def redeclare_old_style(self, node, name, offset):
        """`__typeof__(f) f;` after an old-style definition of ``f``: its type is `int ()` in an expression, declared
        against the prototype of the definition, which the new declaration takes (audit9 Zc)."""
        merged = self.knr_merged.get(node)
        if merged is None or not self.check_on:
            return
        self.about(None)
        if self.compatible(merged, ("f", merged[1], None, False, None)) is False:
            self.type_reject(offset, f"conflicting types for '{name}'")
            return
        if self.fn is None:
            self.knr_merged.pop(node)
            self.var_ft[node] = merged

    def typeof_redeclaration(self, name, specifiers):
        """The Func ``name`` when the specifiers are ``__typeof__(name)``: a declarator without parentheses whose
        type is that of the function is a redeclaration of it, not a variable (musl's ``__REDIR``)."""
        for spec in specifiers:
            if isinstance(spec, dict) and spec.get("type") == "GNUTypeof":
                operand = spec["operand"]
                if operand.get("type") == "Identifier" and operand.get("name") == name:
                    node = self.linkage.get(name)
                    if node is not None and self.nodes[node]["kind"] == M.FUNC:
                        return node
        return None

    def attach_typeof(self, node, specifiers, start=-60):
        """The operand of ``__typeof__(expr)`` in a declaration's specifiers / a type name: an unevaluated expression
        written in the type → ``ast(typeof)`` children of the first node declared (the declarators share it)."""
        index = start
        for spec in specifiers:
            if isinstance(spec, dict) and spec.get("type") == "GNUTypeof" and spec["operand"].get("type") == "TypeName":
                # `typeof(int[3])`: the array bounds of the type name are nodes (Clang's TypeLoc), unevaluated
                saved = self.owner
                if self.fn is None and self.owner is None:
                    self.owner = (self.nodes[node]["file"], self.nodes[node].get("name") or "typeof")
                self.unevaluated += 1
                self.unevaluated_operand += 1
                index = self.bounds(node, self.chain(spec["operand"]["declarator"])[1], start=index, named="")
                self.attach_typeof(node, spec["operand"]["specifiers"], start=index)
                self.unevaluated -= 1
                self.unevaluated_operand -= 1
                self.owner = saved
                continue
            if isinstance(spec, dict) and spec.get("type") == "GNUTypeof" and spec["operand"].get("type") != "TypeName":
                saved = self.owner
                if self.fn is None and self.owner is None:
                    self.owner = (self.nodes[node]["file"], self.nodes[node].get("name") or "typeof")
                self.unevaluated += 1
                self.unevaluated_operand += 1
                self.no_decay.add(id(spec["operand"]))
                self.ast(node, self.expr(spec["operand"]), "typeof", index)
                self.unevaluated -= 1
                self.unevaluated_operand -= 1
                self.owner = saved
                index += 1

    def attach_typeof_at(self, owner, specifiers, index):
        """attach_typeof for a parameter of a function type inside a declarator: the children of ``owner`` from
        ``index`` on; the next index."""
        if not _typeof_expression(specifiers):
            return index
        before = len(self.edges)
        self.attach_typeof(owner, specifiers, start=index)
        return index + sum(1 for edge in self.edges[before:] if edge[0] == owner)

    def typedef(self, name, info, chain, item):
        with self.declarator_held():
            return self.typedef_held(name, info, chain, item)

    def typedef_held(self, name, info, chain, item):
        shape, self.held_rejects = self.decl_held[:2]
        if self.fn is None:
            self.acting_on(self.name_offset(item["declarator"]), self.fix_variably_modified, chain, "typedef",
                           self.name_offset(item["declarator"]), info=info)
        loc = self.where(self.declarator_loc(item, item["declarator"]))
        idspec = self.num() if self.fn is not None else ("s", loc[0], name)
        node = self.add(M.TYPE, None, idspec, loc=loc, name=name, category="typedef", is_complete=True,
                        anonymous=False, type=self.render(info["words"], chain), file_scope=self.fn is None,
                        type_value=self.render(info["words"], chain, True))
        base = info["base"]
        self.typedef_ct[node] = (base[0], self.derivs(chain) + base[1])
        groups = self.item_attribute_groups(item)
        later, self.held_rejects = self.held_rejects, self.decl_held[2]     # (read with the declarator: at once)
        leading, trailing = self.attributes_beside(groups, item["declarator"])
        self.acting_on(None, self.check_attribute_parse, leading)
        trailing = self.acting_on(None, self.attributes_before_parameters, chain, trailing)
        self.acting_on(None, self.check_parameter_shapes, chain)
        self.held_rejects = shape           # (read with the declarator, after its bounds)
        self.acting_on(None, self.check_attribute_parse, trailing)
        self.release_specified(info)
        self.held_rejects = later
        at = self.name_offset(item["declarator"])
        first, last, modes = self.made_type_errors(self.cur_decl, item, self.item_after(item), info, chain, at)
        first, last = self.with_chunks(first, last, chain, at)
        counts = self.type_attribute_errors(self.unlabelled(groups), chain, at,
                                                 self.specified_ft(info))
        shape += self.in_place(counts[0], first)
        near, last = self.near_attributes(self.in_place(counts[1], last), at)
        shape += self.hold(self.acting_on, at, self.check_declarator_shape, self.specified_ft(info), chain, name,
                           info.get("specifiers"), near)
        later[:0] = last                                # (after the bounds of its arrays)
        self.acting_on(("later", at), self.check_alignas_subject, info.get("specifiers"))
        self.release(self.by_place(self.hold(
            self.acting_on, ("later", at), self.check_attribute_sema, groups, "typedef", self.declaration_ft(info, chain),
            name, info["storage"], local=self.fn is not None, declarator=item["declarator"],
            spec_start=self.start_of(self.cur_decl)), modes))
        marks, declared_at = self.item_noreturn(item)
        self.check_noreturn_appertains(declared_at)
        self.typedef_ft[node] = self.declaration_ft(info, chain, marks=marks)
        self.typedef_decl[node] = (info, chain)
        declarators = (self.cur_decl or {}).get("declarators") or []
        position = next((i for i, d in enumerate(declarators) if d is item), None)
        following = declarators[position + 1] if position is not None and position + 1 < len(declarators) else None
        self.acting_on(("later", at), self.typedef_layout_attrs, node, item, following)
        if self.fn is not None and self.variably_modified(info, chain):
            self.fn.protected.append(("variably modified type", node))
            self.vm_typedefs.add(node)
        self.typedef_dims[node] = self.full_dims(chain, info)
        self.nodes[node]["array_lengths"] = self.array_dims(chain)     # (as written: not those of a typeof)
        target, _ = self.type_target(base)
        if target is not None:
            self.edge(node, target, M.TYPE_LAYER, relation=M.ALIAS, pointer_depth=self.derivs(chain).count(PTR))
        self.unresolved_type_edge(node, (base[0], self.derivs(chain) + base[1]), M.ALIAS)
        saved = self.owner
        if self.fn is None:
            self.owner = (loc[0], name)
        self.bounds(node, chain, innermost_first=True, declared=True)
        self.owner = saved
        self.check_typedef_redefinition(name, node, self.name_offset(item["declarator"]))
        self.check_predeclared_typedef(name, self.name_offset(item["declarator"]), node)
        self.scopes[-1][name] = node
        return node

    def variably_modified(self, info, chain):
        """The declared type is variably modified: an array declarator in it whose length is no constant, or a
        typedef of such a type as its base."""
        if any(d["type"] == "ArrayDeclarator" and d.get("size") is not None
               and not isinstance(self.constant(d["size"]), int) and self.ice_problem(d["size"]) == "error"
               for d in chain):
            return True
        base = (info.get("base") or (None,))[0]
        return isinstance(base, int) and base in self.vm_typedefs

    def name_offset_of_var(self, node):
        """The offset in the preprocessed text where the name of the Var being declared stands, or None."""
        return self.declaring_offset

    def name_offset(self, declarator):
        """The offset of the identifier a declarator declares (None if unknown)."""
        while declarator is not None and declarator.get("type") != "Identifier":
            declarator = declarator.get("declarator")
        return self.start_of(declarator) if declarator is not None else None

    def function_typedef(self, base, depth=0):
        """(specs info, chain) of the typedef a base type names when that is a function type, else None."""
        node = base[0] if base is not None and not base[1] else None
        if not isinstance(node, int) or node not in self.typedef_decl or depth > 20:
            return None
        tinfo, tchain = self.typedef_decl[node]
        if tchain:
            return (tinfo, tchain) if self.derivs(tchain)[:1] == (FUN,) else None
        return self.function_typedef(tinfo["base"], depth + 1)

    def declare_func(self, name, info, chain, decl, item, via_typedef=False, typedef_noreturn=False):
        with self.declarator_held():
            node = self.declare_func_held(name, info, chain, decl, item, via_typedef, typedef_noreturn)
            if item is None:
                # (a definition: its parameters' bounds are built by function_body, which reports what is held then)
                self.func_held = self.decl_held
                self.decl_held = None
            return node

    func_held = None

    def declare_func_held(self, name, info, chain, decl, item, via_typedef, typedef_noreturn):
        outer = item if item is not None else decl
        if item is not None:
            marks, declared_noreturn = self.item_noreturn(item)
        else:
            declarator = decl["declarator"]
            marks, declared_noreturn = self.noreturn_marks(
                self.leading_attrs(self.start_of(decl)), declarator, self.trailing_attrs(self.end_of(declarator)),
                decl.get("specifiers"))
        if typedef_noreturn:
            marks = marks + ["decl"]        # (`nr_fn f;`: the typedef's noreturn function type)
        groups = self.item_attribute_groups(item) if item is not None else self.definition_attribute_groups(decl)
        self.note_unused_attribute(groups, name)
        self.note_format(groups, name)
        leading, trailing = self.attributes_beside(groups, outer["declarator"])
        self.acting_on(None, self.check_attribute_parse, leading)
        if not via_typedef:
            trailing = self.acting_on(None, self.attributes_before_parameters, chain, trailing)
            self.acting_on(None, self.check_parameter_shapes, chain, names=True)
        self.decl_held[0].extend(self.hold(self.acting_on, None, self.check_attribute_parse, trailing))
        self.decl_held[0].extend(self.hold(self.release_specified, info))
        saved_acting, self.acting = self.acting, self.name_offset(outer.get("declarator"))
        outer_held, self.held_rejects = self.held_rejects, self.decl_held[1]
        counts = self.type_attribute_errors(self.unlabelled(groups), chain, self.acting,
                                                 self.specified_ft(info))
        self.decl_held[0].extend(counts[0])
        if not via_typedef:
            if self.check_on and self.cur_decl is not None and self.attribute_around(self.cur_decl):
                found = self.vector_attribute_scope()       # (a vector of the return type: audit9 Z)
                if found is not None and found[0]:
                    self.decl_held[0].extend((*kept[:3], ("specifiers", self.acting), *kept[4:]) for kept in self.hold(
                        self.check_parameter_specifiers, None, info.get("specifiers") or (), chain, [
                            f for f in found[0] if f[1] != "mode"], ()))
            near, last = self.near_attributes(counts[1], self.acting)
            counts = counts[0], last
            self.check_declarator_shape(self.specified_ft(info), chain, name, info.get("specifiers"), near)
            if item is None:
                self.check_knr_types(decl)
            if self.check_on and any(self.vla_bound(b) for b in self.vm_bounds(chain[1:] + self.typedef_chain(info))):
                # (CheckFunctionDeclaration: a variably modified return type, at the name)
                self.about(None)
                self.type_reject(self.name_offset(outer.get("declarator")),
                                 "function declaration cannot have variably modified type")
        type_last, type_acting = counts[1], self.acting
        self.acting = ("later", self.acting)
        self.attribute_decl_at = self.name_offset(outer.get("declarator"))
        sema = self.hold(self.check_attribute_sema, groups, "function", self.declaration_ft(info, chain, definition=decl if item is None
                                                                         else None, marks=marks),
                                  name, info["storage"], definition=item is None, local=self.fn is not None,
                                  inline="inline" in info["funcspecs"], declarator=outer.get("declarator"),
                                  spec_start=self.start_of(decl if item is None else self.cur_decl))
        vectors = [kept for kept in sema if type_last and "vector element type" in kept[1]]     # (type attributes: as written)
        self.acting_on(type_acting, self.release, self.in_place(vectors, list(type_last)))
        if "_Thread_local" in info["storage"]:
            self.check_thread_local_function(decl, self.name_offset(outer.get("declarator")))
        self.check_alignas_subject(decl.get("specifiers"))
        self.release([kept for kept in sema if kept not in vectors])
        self.check_ordinary_redefinition(name, self.name_offset(outer.get("declarator")))
        self.check_predeclared_typedef(name, self.name_offset(outer.get("declarator")))
        if name == "main" and not via_typedef:
            self.check_main(info, chain, outer.get("declarator"), decl if item is None else None)
        self.check_kind_redefinition(name, self.name_offset(outer.get("declarator")), True, linked=True)
        node = self.linkage.get(name)
        previous = node if node is not None and self.nodes[node]["kind"] == M.FUNC else None
        new_ft = self.declaration_ft(info, chain, definition=decl if item is None else None, marks=marks)
        if previous is None:
            self.check_implicit_redeclaration(name, self.name_offset(outer.get("declarator")), new_ft,
                                              "static" in info["storage"] and self.fn is None, True)
        self.note_library_format(name, new_ft, previous, "static" in info["storage"])
        self.check_function_redeclaration(name, new_ft, previous, self.name_offset(outer.get("declarator")),
                                          "static" in info["storage"] and self.fn is None, item is None,
                                          previous is not None and self.nodes[previous].get("is_definition"),
                                          "inline" in info["funcspecs"], decl)
        builtin_ft = new_ft
        if new_ft is None and self.check_on and self.builtin_name_class(name) == "typed" \
                and not (self.cur_decl is not None and self.attribute_in(self.cur_decl)) and self.info_ft(info) is None:
            # (a result of a type Orion does not model — a vector, an SVE type: the parameters still tell a conflict
            # with the builtin's type, ``("?", …)`` a type not known; audit9 Q)
            builtin_ft = self.derive_ft(("?", None, frozenset()), chain)
        self.check_builtin_function_declaration(
            name, self.name_offset(outer.get("declarator")), builtin_ft, "static" in info["storage"], item is None,
            any(i["name"] == "overloadable" for i in self.attributes_of(groups)),
            fresh=previous is None or bool(self.nodes[previous].get("implicit")))
        if item is None:
            if previous is None and "static" not in info["storage"] and self.check_on:
                self.knr_promotions(self.builtin_function_expected(name), new_ft, decl)
            self.check_definition_result(name, self.declaration_ft(info, chain[1:]), decl)
        self.acting, self.held_rejects = saved_acting, outer_held
        if node is None or self.nodes[node]["kind"] != M.FUNC:
            loc = self.placed(decl)
            base = info["base"]
            ct = (base[0], self.derivs(chain) + base[1])
            ret = self.render(info["words"], chain[1:])
            function = chain[0]
            node = self.add(M.FUNC, None, ("e",), loc=loc, name=name, ret_type=ret,
                            storage="static" if "static" in info["storage"] else
                            "extern" if "extern" in info["storage"] else "",
                            is_definition=False, variadic=any(p["type"] == "Ellipsis" for p in function["parameters"]),
                            inline="inline" in info["funcspecs"], doc="", complexity=None,
                            type=self.render(info["words"], chain))
            self.ctype[node] = ct
            self.flow_sig(node, chain, ct)
            self.type_edge(node, (base[0], self.derivs(chain[1:]) + base[1]), relation=M.RETURNS)
            self.unresolved_type_edge(node, (base[0], self.derivs(chain[1:]) + base[1]), M.RETURNS)
            self.linkage[name] = node
        else:
            data = self.nodes[node]
            if "static" in info["storage"]:
                data["storage"] = "static"
            if "inline" in info["funcspecs"]:
                data["inline"] = True
        if "_Noreturn" in info["funcspecs"]:
            self.nodes[node]["noreturn"] = True
        self.declared_parameters[node] = chain[0]["parameters"]
        self.declare_function_type(node, name, new_ft, chain, previous is None,
                                   "static" in info["storage"] and self.fn is None)
        if declared_noreturn is not None or fn_noreturn(self.var_ft[node]) or \
                (new_ft is None and any(m == "decl" or m == ("fn", 0) for m in marks)):
            # (Clang's FunctionDecl::isNoReturn: a noreturn attribute of a declaration so far, or the function's
            # noreturn type; calls written before this declaration are not changed)
            self.nodes[node]["noreturn"] = True
        self.linkage_static.setdefault(node, "static" in info["storage"] and self.fn is None)
        if self.fn is None:          # file-scope declarations decide an inline definition (C17 6.7.4p7)
            self.func_flags.setdefault(node, []).append((
                "inline" in info["funcspecs"], "extern" in info["storage"],
                "gnu_inline" in self.declarator_attributes(decl, item), item is None))
            outer = item if item is not None else decl
            self.record_decl(node, self.declarator_loc(outer, outer["declarator"]),
                             type=self.render(info["words"], chain, True),
                             storage=_written_storage(info["storage"]), is_definition=False,
                             inline="inline" in info["funcspecs"], offset=self.name_offset(outer["declarator"]))
        elif item is not None:
            # a block-scope declaration: the Func is the one of its linkage; the place of this declaration
            # (its name, as Clang's FunctionDecl loc) and of its parameters go on the decl edge (block())
            params = []
            for param in ([] if via_typedef else chain[0]["parameters"]):
                if param["type"] != "Parameter" or (param["declarator"] is None
                                                    and len(chain[0]["parameters"]) == 1 and self.is_void(param)):
                    continue
                params.append(self.place_dict(self.where(self.parameter_name_loc(param))))
            place = self.place_dict(self.where(self.declarator_loc(item, item["declarator"])))
            self.block_decls.setdefault(node, []).append((place, params))
        if item is not None and not via_typedef:   # (a definition's parameters are its own Vars: function())
            held, self.decl_held = self.decl_held, None
            made = self.prototype_bounds(node, name, chain[0]["parameters"])
            self.release_declarator(held)
            # (the bounds of the type it returns, `int (*f(void))[N]`: the FunctionDecl's TypeLoc)
            before = len(self.edges)
            if _declarator_has_sizes(chain[1:]):
                saved = self.owner
                if self.owner is None:
                    self.owner = (self.nodes[node]["file"], f"{name}#prototype")
                self.unevaluated += 1
                try:
                    self.bounds(node, chain[1:], start=-200, evaluated=False)
                finally:
                    self.unevaluated -= 1
                    self.owner = saved
            own = [i for i in range(before, len(self.edges)) if self.edges[i][0] == node]
            if self.fn is not None and self.block_decls.get(node):
                # (a block-scope declaration: the expressions written in it are the function's, on the decl edge)
                made = made + [self.edges[i][1] for i in own]
                for i in reversed(own):
                    del self.edges[i]
                if made:
                    self.block_decls[node][-1] = self.block_decls[node][-1] + (made,)
        self.scopes[-1][name] = node
        return node

    def prototype_bounds(self, func, name, parameters):
        """The array bounds in the parameters of a prototype (`void f(int n, int a[n])`, `void g(char b[16])`,
        `void h(int (*cb)(int a[N]))`): their expressions become nodes and are checked as Clang's Sema checks
        them (DeclRefExprs, compound literals, `sizeof(void)` … in the ParmVarDecls' TypeLocs), and the
        parameters Var nodes with ``prototype=True`` (role ``param``, not in the Func's ast: those are the
        definition's), children of their Var.  They are read in the prototype's scope: each parameter is in
        scope from its declarator on (`void f(int a[n], int n)` names an outer `n`), a tag declared in it is the
        prototype's.  Prototypes without a bound get no nodes.  Returns the expressions made (for the decl edge
        of a block-scope declaration)."""
        if not _parameters_have_sizes(parameters):
            return []
        saved = self.owner
        if self.owner is None:
            self.owner = (self.nodes[func]["file"], f"{name}#prototype")
        before = len(self.edges)
        made = []
        self.push()
        saved_scope, self.prototype_scope = self.prototype_scope, len(self.scopes) - 1
        self.unevaluated += 1                   # (a prototype's bounds are never evaluated: no reads in the dfg)
        try:
            for position, param in enumerate(parameters):
                if param["type"] != "Parameter":
                    continue
                self.forget_types(param["specifiers"], parameters)
                pinfo = self.specs(param["specifiers"], hold_type=True)
                pname, pchain = self.chain(param["declarator"]) if param["declarator"] is not None else (None, [])
                self.forget_types(pchain, parameters)
                var = self.prototype_param(param, pinfo, pname, pchain, name)
                made.append(var)
                self.attach_typeof(var, param["specifiers"])
                own = self.name_offset(param.get("declarator"))
                self.acting_on(own if own is not None else self.start_of(param), self.bounds, var, pchain)
                if pname is not None:
                    self.scopes[-1][pname] = var
        finally:
            self.unevaluated -= 1
            self.prototype_scope = saved_scope
            self.pop()
            self.owner = saved
        own = set(made)
        return [self.edges[i][1] for i in range(before, len(self.edges))
                if self.edges[i][0] in own and self.edges[i][2].get("role") == "size"]

    def label_declared_at(self, key):
        """[line, col] of the `__label__` declaration of a local label (its AST ``key`` is ``name@offset``): the
        statement Label and the declaration Label of one local label carry the same value."""
        name, offset = key.rsplit("@", 1)
        offset = int(offset)
        loc = self.where(self.loc_at(offset, offset + len(name)))
        return [loc[1], loc[2]]

    def record_decl(self, node, loc, **attrs):
        """One file-scope declaration of a Func / global Var (spec §12.16): where its name is, the type as
        written there, its storage class, whether it defines.  ``list`` reads these (every redeclaration
        has its own record; the node itself is the merged entity)."""
        loc = self.where(loc)
        self.record_offsets.setdefault(node, []).append(attrs.pop("offset", None))   # (-Wunused-function, not in the graph)
        record = {"file": loc[0], "in_system_header": loc[4], **self.place_dict(loc), **attrs}
        previous = self.nodes[node].get("decls")
        if previous:
            record["type"] = self.merged_type(previous[-1]["type"], record["type"])
        self.nodes[node].setdefault("decls", []).append(record)

    def merged_type(self, old, new):
        """The type a redeclaration has (C17 6.2.7 composite type, as Clang spells it): the previous declaration's
        spelling (``uLong`` for a later ``unsigned long``; the parameters' qualifiers of the first), except the
        one with the array length or with the prototype when only one of them has it."""
        old_key, new_key = self.type_key(old), self.type_key(new)
        if old_key == new_key:
            return old
        sizeless = re.compile(r"\[\d*\]")
        if sizeless.sub("[]", old_key) == sizeless.sub("[]", new_key):
            return old if re.search(r"\[\d+\]", old_key) else new
        if old_key.endswith("()") and not new_key.endswith("()"):
            return new                                   # `int f();` then `int f(int);`: the prototype
        return old                                       # Clang keeps the earlier declaration's type

    def type_key(self, text):
        """A spelling-independent form of a type string: typedef names replaced by what they stand for,
        qualifier and builtin specifier words in one order, no spaces."""
        for _ in range(6):
            changed = False
            tokens = re.findall(r"[A-Za-z_]\w*|\d+|\S", text)
            for index, word in enumerate(tokens):
                if index and tokens[index - 1] in ("struct", "union", "enum"):
                    continue                            # a tag name is no typedef name
                found = self.scopes[0].get(word) if self.scopes else None
                if found is not None and self.nodes[found]["kind"] == M.TYPE and \
                        self.nodes[found]["category"] == "typedef":
                    tokens[index] = " " + (self.nodes[found].get("type_value") or self.nodes[found]["type"]) + " "
                    changed = True
            text = " ".join(tokens)
            if not changed:
                break
        out, run = [], []

        def flush():
            words = [{"__restrict": "restrict", "__restrict__": "restrict"}.get(w, w) for w in run]
            if words and all(w in _TYPE_WORDS for w in words):
                words = [w for w in words if w != "signed" or "char" in words]
                if len(words) > 1:
                    words = [w for w in words if w != "int"]
                words.sort()
            else:
                words = sorted(w for w in words if w in _TYPE_QUALS) + [w for w in words if w not in _TYPE_QUALS]
            out.append(" ".join(words))
            run.clear()
        for token in re.findall(r"[A-Za-z_]\w*|\d+|\S", text):
            if token[0].isalpha() or token[0] == "_":
                run.append(token)
            else:
                flush()
                out.append(token)
        flush()
        return re.sub(r"\s+", "", "".join(f" {x} " if x[:1].isalpha() or x[:1] == "_" else x for x in out if x))

    @staticmethod
    def place_dict(loc):
        """Line, column and macro origin of a location, as an edge attribute."""
        out = {"line": loc[1], "col": loc[2]}
        extra = getattr(loc, "extra", None) or {}
        out.update({k: v for k, v in extra.items() if k in ("spelling_file", "spelling_line", "spelling_col",
                                                            "from_arg", "macro_stack")})
        return out

    def is_void(self, param):
        return [s for s in param["specifiers"] if isinstance(s, str)] == ["void"]

    def parameter_name_loc(self, param):
        """Where a parameter's name is, or would be in an abstract declarator (Clang's ParmVarDecl loc: the
        token where the identifier would start — after the pointers, before ``[`` or ``(``)."""
        declarator = param["declarator"]
        name, _ = self.chain(declarator) if declarator is not None else (None, [])
        if name is not None:
            return self.declarator_loc(param, declarator)
        inner, last = declarator, param
        while inner is not None:
            last, inner = inner, inner.get("declarator")
        span = self.positions.get(id(last))
        if span is None:
            return None
        if last is param or last["type"] == "PointerDeclarator":
            at = span[1]
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            return self.loc_at(at, at + 1)
        if last["type"] == "FunctionDeclarator":
            # `int (int)`: Clang's ParmVarDecl is at the token after the `(` (measured)
            at = span[0] + 1
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            return self.loc_at(at, at + 1)
        return self.loc_at(span[0], span[0] + 1)

    def declare_var(self, name, info, chain, item):
        with self.declarator_held():
            return self.declare_var_held(name, info, chain, item)

    decl_held = None

    @contextmanager
    def declarator_held(self):
        """While a declarator is acted on: the errors of its type (``decl_held[0]``) and of what Sema checks after it
        — its storage class, attributes, redeclaration (``decl_held[1]``) — are kept until the expressions of its
        array bounds are built (``bounds``: Clang's parser reads them first, then GetTypeForDeclarator makes the
        type, then ActOnVariableDeclarator goes on), and reported before its initializer is; audit9 Zg."""
        saved = self.held_rejects, self.decl_held
        self.decl_held = ([], [], self.held_rejects)
        try:
            yield
            self.release_declarator()
        finally:
            self.held_rejects, self.decl_held = saved

    def release_declarator(self, held=None, bounds=()):
        """Report what declarator_held keeps, with the errors ``bounds`` of the array bounds after the type's."""
        if held is None:
            held, self.decl_held = self.decl_held, None
            if held is None:
                return
        shape, later, self.held_rejects = held
        # (the type of a size is the array's, whichever check asked for it first; spec 12.22.22)
        sizes = [kept for kept in later if kept[1].startswith((
            "size of array has non-integer type", "C99 forbids conditional expressions", "arithmetic on a pointer to"))]
        self.release(shape)
        self.release([(*kept[:3], kept[3][1] if isinstance(kept[3], tuple) else kept[3], *kept[4:]) for kept in sizes])
        self.release(bounds)
        self.release([kept for kept in later if kept not in sizes] if sizes else later)

    def item_after(self, item):
        """The declarator after ``item`` in the declaration being read, or None."""
        declarators = (self.cur_decl or {}).get("declarators") or []
        position = next((i for i, d in enumerate(declarators) if d is item), None)
        return declarators[position + 1] if position is not None and position + 1 < len(declarators) else None

    abstract_end = None

    def type_attributes(self, name_at, check, *args, **kwargs):
        """Run ``check``, which reports the errors of the attributes of the member or parameter whose name is at
        ``name_at`` (a vector's size, `mode` …): Sema makes those written after the name with the declarator
        (``("later", name_at)``), those among the specifiers before it; spec 12.22.22."""
        for held in self.hold(check, *args, **kwargs):
            if name_at is None:
                # (a parameter without a name: those after its declarator, once its type is made)
                acting = ("later", self.acting) if isinstance(self.acting, int) and ("vector" not in held[1] or (
                    self.abstract_end is not None and held[0] >= self.abstract_end)) else self.acting
            elif held[0] > name_at or "mode" in held[1]:
                acting = ("later", name_at)
            else:
                acting = ("specifiers", name_at) if "vector" in held[1] else ("later", name_at)
            self.acting_on(acting, self.release, [held[:3]])

    def specified_ft(self, info):
        """The type the declarator's chunks are made from; one that an attribute changes in a way not known here (`mode`;
        a vector of a wrong size) as it is written: complete all the same (spec 12.22.23 K4)."""
        t = self.declaration_ft(info, [])
        return t if t is not None else self.info_ft(info)

    def unlabelled(self, groups):
        """``groups`` of the declaration being read without those of a label before it (`L: __attribute__((…)) int x;`)."""
        after = self.after_label(self.cur_decl) if groups and isinstance(self.cur_decl, dict) and self.fn is not None else 0
        return [g for g in groups if g >= after] if after else groups

    def with_chunks(self, first, last, chain, name_at):
        """The held errors of made_type_errors, those of the attributes after a `*` moved from the specified type's to the
        ones made with the declarator's chunks (`int (* __attribute__((regparm(), vector_size(3))) k)[2]`)."""
        moved = [kept for kept in first if name_at is not None and kept[0] is not None and kept[0] < name_at
                 and self.chunk_attribute(kept[0], chain)]
        return ([kept for kept in first if kept not in moved], self.in_place(moved, last)) if moved else (first, last)

    @staticmethod
    def in_place(counts, made):
        """Two lists of held errors of type attributes (type_attribute_errors, made_type_errors), as written."""
        return sorted(counts + made, key=lambda kept: kept[0]) if counts else made

    def release_specified(self, info):
        """The errors of the specified type (specs, ``hold_type``), with the first declarator."""
        held, info["held"] = info.get("held") or (), ()
        self.release(held)

    def attributes_beside(self, groups, declarator):
        """(the attribute groups before ``declarator``, those from it on)."""
        begin = self.start_of(declarator) if isinstance(declarator, dict) else None
        if begin is None:
            return groups, []
        return [g for g in groups if g < begin], [g for g in groups if g >= begin]

    def declare_var_held(self, name, info, chain, item):
        self.declaring_offset = self.name_offset(item["declarator"])
        self.declarator_of_var = item["declarator"]
        groups = self.item_attribute_groups(item)
        self.note_unused_attribute(groups, name)
        # (the declarator's type is built first — GetTypeForDeclarator: its arrays' element checks and bounds
        # chunk by chunk, from the specifiers outwards — before ActOnVariableDeclarator's own checks)
        leading, trailing = self.attributes_beside(groups, item["declarator"])
        self.acting_on(None, self.check_attribute_parse, leading)
        trailing = self.acting_on(None, self.attributes_before_parameters, chain, trailing)
        self.acting_on(None, self.check_parameter_shapes, chain)
        saved_acting, self.acting = self.acting, self.declaring_offset
        shape, self.held_rejects = self.decl_held[:2]
        # (the attributes are parsed with the declarator, after its bounds: audit8 R17, audit9 Zg)
        shape += self.hold(self.acting_on, None, self.check_attribute_parse, trailing)
        shape += self.hold(self.release_specified, info)
        first, last, modes = self.made_type_errors(self.cur_decl, item, self.item_after(item), info, chain,
                                                   self.declaring_offset)
        first, last = self.with_chunks(first, last, chain, self.declaring_offset)
        counts = self.type_attribute_errors(self.unlabelled(groups), chain, self.declaring_offset,
                                                 self.specified_ft(info))
        shape += self.in_place(counts[0], first)
        near, last = self.near_attributes(self.in_place(counts[1], last), self.declaring_offset)
        shape += self.hold(self.check_declarator_shape, self.specified_ft(info), chain, name,
                           info.get("specifiers"), near)
        self.held_rejects.extend(last)                  # (after the bounds of its arrays)
        # (then ProcessDeclAttributes, before the redeclaration checks: audit8 R16 / R17)
        self.acting = ("later", self.acting)            # (an error the parser finds may come between: audit9 Zc)
        if "register" in info["storage"]:
            self.check_alignas_subject(info.get("specifiers"), info["storage"])
        attributes = self.hold(self.check_attribute_sema, groups, "var", self.declaration_ft(info, chain), name,
                               info["storage"], init=item.get("initializer"), local=self.fn is not None,
                               declarator=item["declarator"], spec_start=self.start_of(self.cur_decl))
        attributes = self.by_place(attributes, modes)
        # (with an initializer a VLA is folded to a constant array before: tryToFixVariablyModifiedVarType)
        early_align = self.plain_alignments(info) and (item.get("initializer") is None or all(
            d is None or isinstance(d, int) for d in self.array_dims(chain)))
        self.align_checked = item if early_align else None
        if early_align:
            attributes = self.attributes_as_written(attributes, self.hold(
                self.check_alignas, info, (info["base"][0], self.derivs(chain) + info["base"][1]), self.array_dims(chain),
                self.declaration_ft(info, chain), groups))
        self.release(attributes)
        self.check_ordinary_redefinition(name, self.declaring_offset)
        self.check_predeclared_typedef(name, self.declaring_offset)
        storage_words = info["storage"]
        self.acting = self.declaring_offset
        self.fix_variably_modified(chain, "file" if self.fn is None else "extern" if "extern" in storage_words
                                   else "static" if "static" in storage_words else "init",
                                   self.name_offset(item["declarator"]), item["initializer"] is not None, info=info)
        self.acting = saved_acting
        base = info["base"]
        derivs = self.derivs(chain)
        ct = (base[0], derivs + base[1])
        storage = next((s for s in info["storage"] if s in ("static", "extern", "register", "auto", "_Thread_local")), "")
        init = item["initializer"]
        if init is not None:
            self.plain_initializer(init)
        attrs = dict(name=name, type=self.render(info["words"], chain), storage=storage, qualifiers=info["quals"],
                     pointer_depth=derivs.count(PTR), array_dims=self.dims(chain), bit_width=None)
        local = self.fn is not None and "extern" not in info["storage"]
        self.check_kind_redefinition(name, self.declaring_offset, False,
                                     linked=self.fn is None or "extern" in info["storage"])
        if self.fn is None or "extern" in storage_words:
            self.check_builtin_object_declaration(name, self.declaring_offset, "static" in storage_words)
        marks, declared_at = self.item_noreturn(item)
        self.check_noreturn_appertains(declared_at)
        new_ft = self.declaration_ft(info, chain, marks=marks)
        self.acting_on(self.declaring_offset, self.check_void_variable, new_ft, self.declaring_offset, storage_words, init)
        if new_ft is None and not chain and "__auto_type" in (info.get("words") or "").split() \
                and isinstance(init, dict) and init.get("type") != "InitializerList":
            # (GNU `__auto_type x = e;`: the type of `e` after its lvalue conversion and decay — GCC's stdatomic.h
            # passes such a pointer to the atomic builtins, audit8 R10)
            new_ft = unqual(self.value_ft(init))
        if self.fn is not None:
            self.check_local_redeclaration(name, self.declaring_offset, not local, storage == "static")
        if not local:
            if self.fn is None:
                node = self.scopes[0].get(name)
            else:
                node = self.linkage.get(name)
            previous = node if node is not None and self.nodes[node]["kind"] == M.VAR \
                and self.nodes[node]["role"] == "global" else None
            if previous is None and self.fn is None:
                linked = self.linkage.get(name)
                previous = linked if linked is not None and self.nodes[linked]["kind"] == M.VAR \
                    and self.nodes[linked]["role"] == "global" else None
            if node is None:
                self.check_implicit_redeclaration(name, self.declaring_offset, new_ft, False, False)
            self.check_variable_redeclaration(name, new_ft, previous, self.declaring_offset, storage,
                                              init is not None or "extern" not in info["storage"])
            if node is not None and self.nodes[node]["kind"] == M.VAR and self.nodes[node]["role"] == "global":
                data = self.nodes[node]
                definition = init is not None or "extern" not in info["storage"]
                if init is not None and data.get("tentative"):
                    data["is_definition"] = False     # the initialized definition replaces the tentative one
                if init is not None:
                    data["tentative"] = False
                if definition and not data["is_definition"]:
                    loc = self.declarator_loc(item, item["declarator"])
                    if loc is not None:
                        _set_loc(data, loc)
                    data["is_definition"] = True
                    data["type"] = attrs["type"]
                    data["array_dims"] = attrs["array_dims"]
                    self.ctype[node] = ct
            else:
                node = self.add(M.VAR, None, ("e",), loc=self.where(self.declarator_loc(item, item["declarator"])),
                                role="global", scope="file",
                                is_definition=init is not None or "extern" not in info["storage"],
                                tentative=init is None and "extern" not in info["storage"], **attrs)
                self.ctype[node] = ct
                self.type_edge(node, ct)
                self.unresolved_type_edge(node, ct)
                self.linkage[name] = node
            old_ft = self.var_ft.get(node)
            if self.fn is not None:
                self.restore_on_pop(node)       # (a block-scope `extern`: its composite type is the block's)
            self.var_ft[node] = new_ft if old_ft is None or new_ft is None or \
                self.compatible(old_ft, new_ft) is False else self.composite(old_ft, new_ft)
            self.linkage_static.setdefault(node, storage == "static" and self.fn is None)
            redefined = init is not None and node in self.initialized
            if init is not None:
                self.initialized.add(node)
            if self.fn is not None:
                self.extern_locals.add((id(self.scopes[-1]), name))
            self.scopes[-1][name] = node
            if self.fn is not None:
                # a block-scope `extern` declaration: the Var is the one of its linkage (no node of its own, no
                # copy of the file-scope initializer); the place of this declaration (its name, as Clang's
                # block-scope VarDecl loc) goes on the decl edge (block()), as for a block-scope function
                self.block_decls.setdefault(node, []).append(
                    (self.place_dict(self.where(self.declarator_loc(item, item["declarator"]))), []))
            if self.fn is None:
                written = self.render(info["words"], chain, True)
                done = self.nodes[node].get("_completed")
                if done is not None and re.sub(r"\[\d+\]", "[]", done, count=1) == written:
                    written = done      # a redeclaration after the definition has the completed type (C17 6.2.7)
                self.record_decl(node, self.declarator_loc(item, item["declarator"]), type=written,
                                 storage=_written_storage(info["storage"]),
                                 is_definition=init is not None or "extern" not in info["storage"],
                                 offset=self.name_offset(item["declarator"]))
                if init is None and "extern" not in info["storage"]:
                    self.last_tentative[node] = len(self.nodes[node]["decls"]) - 1
            # C17 6.2.7: the composite type - a length known from an earlier declaration stays (`int c[2];
            # extern int c[];` is `int[2]` there), one given now completes it (`int a[]; int a[4];`)
            self.var_dims[node] = _composite_dims(self.var_dims.get(node), self.array_dims(chain, info))
            self.extra_dims[node] = self.full_dims(chain, info)[len(chain):]
            self.nodes[node]["array_lengths"] = self.var_dims[node]
            self.note_const_object(node, info, chain, init, ct)
            if init is not None or info["align"] or _declarator_has_sizes(chain):
                saved = self.owner
                if self.fn is None:
                    self.owner = (self.nodes[node]["file"], name)
                before = len(self.edges)
                self.var_children(node, chain, init, ct, info["align"])
                self.owner = saved
                if self.fn is not None and self.block_decls.get(node):
                    # a block-scope `extern`: the bounds written in this declaration are the function's (Clang's
                    # block-scope VarDecl), not children of the file-scope Var — on the decl edge (block())
                    own = [i for i in range(before, len(self.edges))
                           if self.edges[i][0] == node and self.edges[i][2].get("layer") == M.AST]
                    self.block_decls[node][-1] = self.block_decls[node][-1] + (
                        [self.edges[i][1] for i in own],)
                    for i in reversed(own):
                        del self.edges[i]
                dims, written_dims = self.var_dims.get(node), self.array_dims(chain)
                if self.fn is None and dims and written_dims and written_dims[0] is None and isinstance(dims[0], int):
                    record = self.nodes[node]["decls"][-1]       # `int a[] = {1, 2}` is `int[2]`
                    record["type"] = re.sub(r"\[\]", f"[{dims[0]}]", record["type"], count=1)
                    self.nodes[node]["_completed"] = record["type"]
            if self.fn is None and self.nodes[node].get("decls"):
                # the array lengths of the type at this declaration (the composite so far; spec 12.16)
                self.nodes[node]["decls"][-1]["array_lengths"] = list(self.var_dims.get(node) or [])
            if redefined:           # (Clang's AddInitializerToDecl: after the initializer)
                self.about(None)
                self.type_reject(self.name_offset(item["declarator"]), f"redefinition of '{name}'")
            self.declared_var_checks(node, name, info, chain, init, storage, new_ft, ct, groups)
            self.note_object_format(node, groups, init)
            return node
        node = self.add(M.VAR, None, self.num(), loc=self.where(self.declarator_loc(item, item["declarator"])),
                        role="local", scope=self.fn.name, **attrs)
        self.ctype[node] = ct
        self.var_ft[node] = new_ft
        if storage != "static":         # (a static local is a "non-local variable with sizeless type" first)
            self.check_sizeless_specifiers(info, ct)
            self.check_sve_local(ct, self.declaring_offset)
        self.type_edge(node, ct)
        self.unresolved_type_edge(node, ct)
        self.fn.locals.add(node)
        if self.diag_pragmas and storage != "extern":
            self.local_decls[node] = (self.name_offset(item["declarator"]), self.unused_attribute(item))
        self.scopes[-1][name] = node   # in scope from its own initializer on
        if init is not None and storage != "static":
            # (a static local's initializer runs once, before the program starts: at a call, the value comes
            # from the previous calls, not from the initializer — no definition in the dfg)
            self.fn.var_init.add(node)
        self.var_dims[node] = self.array_dims(chain, info)
        self.extra_dims[node] = self.full_dims(chain, info)[len(chain):]
        if ("?" in self.var_dims[node] or self.variably_modified(info, chain))                 and not set(info["storage"]) & {"static", "extern"}:
            # (Clang's JumpScopeChecker: a VLA, or any variable of a variably modified type — a pointer to a VLA, a
            # typedef of one — protects the rest of its scope)
            self.fn.protected.append(("variable length array", node))
        self.nodes[node]["array_lengths"] = self.var_dims[node]
        self.note_const_object(node, info, chain, init, ct)
        self.push_ctx()
        self.var_children(node, chain, init, ct, info["align"])
        self.pop_ctx(node)
        if "?" in self.var_dims[node] and any(d["type"] == "ArrayDeclarator" and has_statement_expression(d.get("size"))
                                              for d in chain):
            new_ft = self.refold_lengths(node, item, info, chain, new_ft)
        self.declared_var_checks(node, name, info, chain, init, storage, new_ft, ct, groups)
        self.note_object_format(node, groups, init)
        return node

    def refold_lengths(self, node, item, info, chain, new_ft):
        """(audit9 N) A local array whose bound has a GNU statement expression (`int a[sizeof ({ char k; k; })]`):
        its lengths once the bounds are built (the names the statement expressions declare are known then) - an
        integer constant expression gives a constant array (Clang), not a VLA."""
        dims = self.array_dims(chain, info)
        if dims == self.var_dims[node]:
            return new_ft
        self.var_dims[node] = dims
        self.nodes[node]["array_lengths"] = dims
        marks, _ = self.item_noreturn(item)
        new_ft = self.declaration_ft(info, chain, marks=marks)
        self.var_ft[node] = new_ft
        if "?" not in dims and not self.variably_modified(info, chain):
            self.fn.protected[:] = [p for p in self.fn.protected if p != ("variable length array", node)]
        return new_ft

    def plain_alignments(self, info):
        """The errors of the operands of the declaration's `_Alignas` have been reported (operand_errors, with the
        specifiers): check_alignas may run before the operands are built (audit9 Zg; spec 12.22.22)."""
        for operand in info["align"]:
            if has_statement_expression(operand) or self.names_unresolved(operand) or self.defines_tag(operand) \
                    or _calls_builtin(operand) or self.unknown_tag(operand):
                return False
        return True

    def declared_var_checks(self, node, name, info, chain, init, storage, new_ft, ct, groups=()):
        """The checks of a variable declaration once its initializer is read (c_decls.py)."""
        offset = self.name_offset(self.declarator_of_var)
        if new_ft is not None and new_ft[0] in ("b", "e") and "const" in new_ft[2] and init is not None \
                and init.get("type") != "InitializerList":
            self.const_init[node] = init
        if not self.check_on:
            return
        if self.align_checked is not self.cur_item or self.cur_item is None:         # (else with the attributes)
            self.check_alignas(info, ct, self.array_dims(chain), new_ft, groups)
        if init is not None and self.fn is not None and storage == "extern":
            self.acting_on(offset, self.check_initializer_allowed, name, offset, "extern", init)
        if init is not None and self.fn is not None and storage not in ("static", "extern"):
            self.check_vla_initializer(chain, init, offset)
        if init is not None and (self.fn is None or storage in ("static", "extern")):
            self.check_constant_initializer(init, new_ft)
        self.check_object_type(node, name, offset, new_ft, storage, init, chain)

    def var_children(self, node, chain, init, ct, aligns=()):
        index = self.bounds(node, chain, declared=True)
        if init is not None:
            self.completed = None
            # (the lengths of a `typeof(int[3])` base type follow those of the declarator: ``extra_dims``)
            dims = self.var_dims.get(node)
            full = None if dims is None else list(dims) + list(self.extra_dims.get(node, ()))
            if init.get("type") == "InitializerList":
                self.init_ft[id(init)] = self.var_ft.get(node)
            value = self.initializer(init, ct, [node], full)
            self.ast(node, value, "init", index)
            declared = self.var_ft.get(node)
            if self.check_on and declared is not None and (
                    self.void_t(declared) or declared[0] == "s" and self.incomplete(declared)):
                # (AddInitializerToDecl: a complete type, before the conversion, once the initializer is read;
                # audit9 Zc, Zg)
                self.about(init, written=True)
                self.reject_before_typos(self.name_offset_of_var(node),
                                         f"variable has incomplete type {self.show(declared)}")
            if init.get("type") != "InitializerList" and not self.void_type(ct):
                self.about(init, written=True)
                self.check_void_value(self.name_offset_of_var(node), value,
                                      f"initializing {self.show(unqual(self.var_ft[node]))} with"
                                      " an expression of incompatible type 'void'"
                                      if self.var_ft.get(node) is not None else
                                      "initializing with an expression of incompatible type 'void'")
                self.check_scalar_init(node, init, self.name_offset_of_var(node))
                self.check_array_init(node, init, self.name_offset_of_var(node))
            dims = self.var_dims.get(node)
            extra = not dims and dims is not None and list(self.extra_dims.get(node, ()))
            if extra:                   # (`__typeof__(int[]) x = { [3] = 1 };`: of the type its specifiers name)
                dims = extra
            if dims and dims[0] is None:
                # C17 6.7.9p22: an array of unknown size gets its length from the initializer
                length = self.completed if init["type"] == "InitializerList" else (
                    _string_length(init["parts"]) if init["type"] == "StringLiteral" else
                    self.literal_length(self.without_parens(init)))
                if length is not None:
                    dims = [length] + list(dims[1:])
                    if extra:
                        self.extra_dims[node], dims = dims, []
                    self.var_dims[node] = dims
                    completed = self.var_ft.get(node)
                    if completed is not None and completed[0] == "a" and completed[2] is None:
                        self.var_ft[node] = ("a", completed[1], length)
                    self.nodes[node]["array_lengths"] = dims
            elif not dims and not extra:
                self.complete_named_array(node, init)
        self.acting_on(None, self.alignments, node, aligns)

    def complete_named_array(self, node, init):
        """The array of unknown length a typedef names (`typedef int A[]; A x = { 1, 2 };`) gets its length from the
        initializer: the type of the variable is its own from then on; spec 12.22.25 M6."""
        t, (base, derivs) = self.var_ft.get(node), self.ctype.get(node) or (None, ())
        if t is None or t[0] != "a" or t[2] is not None or derivs:
            return
        dims = []
        while isinstance(base, int) and base in self.typedef_ct and not derivs:
            dims = list(self.typedef_dims.get(base) or ())
            base, derivs = self.typedef_ct[base]
        length = self.completed if init["type"] == "InitializerList" else _string_length(init["parts"]) \
            if init["type"] == "StringLiteral" else self.literal_length(self.without_parens(init))
        if length is None or derivs[:1] != (ARR,) or not dims or dims[0] is not None:
            return
        self.ctype[node] = (base, derivs)
        self.extra_dims[node] = [length, *dims[1:]]
        self.var_ft[node] = ("a", t[1], length)

    def alignments(self, node, aligns):
        """``_Alignas(expr)`` → ``ast(align)``; ``_Alignas(type)`` → its array bounds (``size``)."""
        for operand in aligns:
            if operand.get("type") == "TypeName":
                _, chain = self.chain(operand["declarator"])
                self.bounds(node, chain, start=980, evaluated=False)
            else:
                self.ast(node, self.expr(operand), "align", 990)

    def full_dims(self, chain, info):
        """``array_dims`` of a declarator, followed by the lengths of a `typeof` base type when the declarator
        has only arrays (`typeof(int[3]) a;` has length 3)."""
        dims = self.array_dims(chain, info)
        if len(dims) == len(chain) and info.get("typeof_dims"):
            dims = dims + list(info["typeof_dims"])
        return dims

    def vla_base(self, info):
        """The base type of the specifiers ``info`` is a variable length array (a typedef of one: `typedef char
        row[n]; row r[3];` — then the arrays of it are too)."""
        base = (info or {}).get("base")
        node = base[0] if base else None
        if not isinstance(node, int) or base[1] or node not in self.typedef_ct:
            return False
        derivs = self.typedef_ct[node][1]
        return derivs[:1] == (ARR,) and "?" in (self.typedef_dims.get(node) or [])

    def array_dims(self, chain, info=None):
        """Lengths of the leading array derivations: int, "?" (not a constant) or None (``[]``).  With ``info``
        (the specifiers): an array whose elements are of a variable length array typedef is one too."""
        dims = []
        for d in chain:
            if d["type"] != "ArrayDeclarator":
                break
            size = d.get("size")
            if size is None:
                dims.append(None)
            else:
                value = self.bound_value(size)
                dims.append(value if isinstance(value, int) else "?")
        if dims and len(dims) == len(chain) and info is not None and self.vla_base(info):
            dims.append("?")                # (the element: a VLA typedef)
            return _vla_outward(dims)[:-1]
        return _vla_outward(dims)

    def bounds(self, node, chain, innermost_first=False, start=0, evaluated="leading", prefix="", named=None,
               declared=False):
        """Array bound expressions of a declarator → ``ast(size)`` children.

        The edge attribute ``derivation`` spells the type constructors from the outside down to
        this bound (``[]``, ``[][]``, ``*[]``, ``()[]``), so a reader can tell a bound of the
        object's own array type from one nested behind a pointer or function.  The bounds written in the
        parameters of a function type of the declarator (`int (*cb)(int a[N])`: Clang's ParmVarDecls in the
        TypeLoc, checked like any bound) are children too, their derivation ``…(i)`` + the parameter's own
        (``*(0)[]``: parameter 0 of the function the pointer points to); they are read in a scope of their own,
        the prototype's, with Var nodes for the parameters (``prototype=True``, not in the ast) that a later
        bound may name.  ``innermost_first``
        orders them as a type tree is walked (element type before the array), as for typedefs.
        ``evaluated``: which bounds are evaluated at run time (their reads are in the dfg): "leading" — the
        leading array derivations of an object, a typedef or a `sizeof` type name, as in Clang's CFG (FindVA:
        `int a[n]`, `sizeof(int[n])`; not `int (*p)[n]`), or False (`_Alignof`, casts, members …).
        """
        found = []
        path = prefix
        for d in chain:
            kind = d["type"]
            path += "*" if kind == "PointerDeclarator" else "[]" if kind == "ArrayDeclarator" else "()"
            if kind == "ArrayDeclarator" and d.get("size") is not None:
                found.append(("size", d["size"], path))
            elif kind == "FunctionDeclarator" and _parameters_have_sizes(d.get("parameters")):
                found.append(("params", d, path[:-2]))
        if innermost_first:
            found.reverse()
        index = start
        known = []                  # (the bounds whose value must be known)
        checks = []                 # (the bounds' own checks: once the expressions of all of them are built)
        held = None
        if declared and self.decl_held is not None:         # (of the declarator that is acted on: declarator_held)
            held, self.decl_held = self.decl_held, None
            self.held_rejects = held[2]
        if named is None:
            named = self.nodes[node].get("name") if self.nodes[node]["kind"] in (M.VAR, M.TYPE) else None
        read = []                   # (the errors of the expressions: in the order they are written, not that of the nodes)
        inner = []                  # (those found as a value was asked for: with the expressions they are about)
        made = []
        for what, size, path in found:
            if what == "params":
                read.append((self.end_of(size) or 0, self.hold(lambda: made.append(
                    self.parameter_bounds(node, size["parameters"], path, index)))))
                index = made.pop()
                continue
            late = has_statement_expression(size)
            own = self.acting if prefix else self.bound_owner(node) or self.acting
            if self.check_on and not late:
                inner += self.hold(self.acting_on, None, lambda: made.append(self.constant(size)))
                checks += self.hold(self.acting_on, own, self.check_bound, size, made.pop(), named)
            evaluate = evaluated == "leading" and path == "[]" * (len(path) // 2)
            saved_constant, self.constant_evaluated = self.constant_evaluated, declared      # (of a type name: built again)
            if not evaluate:
                self.unevaluated += 1
            # (its own errors: while the bound is read)
            read.append((self.end_of(size) or 0, self.hold(self.acting_on, None, lambda: made.append(self.expr(size)))))
            child = made.pop()
            self.constant_evaluated = saved_constant
            if not evaluate:
                self.unevaluated -= 1
            if self.check_on and late:
                # (audit9 N: once built - the names its statement expressions declare are known then)
                checks += self.hold(self.acting_on, own, self.check_bound, size, self.constant(size), named)
            if self.check_on:
                known.append(size)
            self.edges.append((node, child, {"layer": M.AST, "role": "size", "index": index,
                                             "derivation": path}))
            index += 1
        read = [kept for _, own in sorted(read, key=lambda own: own[0]) for kept in own]
        if held is not None:
            inner += self.inner_errors(held, [d["size"] for d in chain if isinstance(d.get("size"), dict)])
        self.release(self.with_inner(read, inner) if inner else read)
        if held is not None:
            self.release_declarator(held, checks)
        else:
            self.release(checks)
        for size in known:          # (after the errors kept: an attribute of a member of `sizeof(struct { … })`)
            self.check_value_known(size, self.constant(size), "array bound")
        return index

    def inner_errors(self, held, sizes):
        """Take from ``held``, what declarator_held keeps, the errors about a part of one of the bounds ``sizes``, found as
        its value was asked for: they are made as the bound is read (`int x[_Generic(g, int[1.5]: 1, default: 2)]`)."""
        spans = [(self.start_of(size), self.end_of(size)) for size in sizes]
        out = []
        for group in held[:2]:
            for kept in list(group):
                span = (self.start_of(kept[2]), self.end_of(kept[2])) if kept[2] is not None else (kept[0], kept[0])
                if None not in span and any(None not in whole and whole[0] <= span[0] and span[1] <= whole[1]
                                            and span != whole for whole in spans):
                    group.remove(kept)
                    out.append((*kept[:3], None, *kept[4:]))
        return out

    def bound_owner(self, node):
        """The name's offset of the variable being declared when ``node`` is its Var (acting_on), else None."""
        item = self.cur_item
        if not isinstance(item, dict) or self.nodes[node]["kind"] not in (M.VAR, M.TYPE) \
                or self.nodes[node].get("role") == "param" \
                or self.nodes[node].get("name") != self.chain(item["declarator"])[0]:
            return None
        return self.name_offset(item["declarator"])

    def parameter_bounds(self, owner, parameters, path, index):
        """The bounds in the parameters of a function type written in a declarator (see bounds): children of
        ``owner``, read in the prototype's scope."""
        self.push()
        self.unevaluated += 1
        try:
            for position, param in enumerate(parameters or ()):
                if param.get("type") != "Parameter":
                    continue
                pinfo = self.specs(param["specifiers"], hold_type=True)
                pname, pchain = self.chain(param["declarator"]) if param.get("declarator") is not None else (None, [])
                var = self.prototype_param(param, pinfo, pname, pchain, self.nodes[owner].get("name") or "")
                index = self.attach_typeof_at(owner, param["specifiers"], index)
                at = self.name_offset(param.get("declarator"))
                index = self.acting_on(at if at is not None else self.start_of(param), self.bounds, owner, pchain,
                                       start=index, evaluated=False, prefix=f"{path}({position})", named=pname)
                if pname is not None:
                    self.scopes[-1][pname] = var
        finally:
            self.unevaluated -= 1
            self.pop()
        return index

    def prototype_param(self, param, pinfo, pname, pchain, scope):
        """A Var node of a parameter of a prototype (``prototype=True``, role ``param``, not in the ast)."""
        ploc = self.where(self.parameter_name_loc(param)) if pname is None else \
            self.where(self.declarator_loc(param, param["declarator"]))
        var = self.add(M.VAR, None, self.num(), loc=ploc, name=pname, type=self.render(pinfo["words"], pchain),
                       role="param", storage="register" if "register" in pinfo["storage"] else "",
                       qualifiers=pinfo["quals"], pointer_depth=self.derivs(pchain).count(PTR),
                       array_dims=self.dims(pchain), bit_width=None, scope=scope, prototype=True)
        # (its type, adjusted: a later bound may ask for it, `int f(char a[7], int b[sizeof(a)]);`; audit9 Zc)
        derivs = self.derivs(pchain)
        derivs = ((PTR,) + derivs[1:]) if derivs[:1] == (ARR,) else ((PTR,) + derivs) if derivs[:1] == (FUN,) else derivs
        self.ctype[var] = (pinfo["base"][0], derivs + pinfo["base"][1])
        saved, self.cur_param = self.cur_param, param
        try:
            self.var_ft[var] = self.adjust_parameter(self.declaration_ft(pinfo, pchain), keep_quals=True)
        finally:
            self.cur_param = saved
        return var

    # -- statement contexts (uses per cfg node) ------------------------------
    def push_ctx(self):
        self.ctx.append(([], []))
        self.ctx_depths.append(len(self.cond_path))
        self.noreturn_ctx.append(False)
        self.maybe_noreturn_ctx.append(False)

    def pop_ctx(self, node):
        uses, gnu = self.ctx.pop()
        self.ctx_depths.pop()
        if uses:
            self.fn.uses[node] = uses
        if gnu:
            self.fn.gnu[node] = gnu
        if self.noreturn_ctx.pop() and self.fn is not None:
            self.fn.noreturn.add(node)
        if self.maybe_noreturn_ctx.pop() and self.fn is not None:
            self.fn.maybe_noreturn.add(node)

    def note_condition_value(self, node, expression):
        """An operand of ?: / && / || whose truth Clang's CFG builder knows (tryEvaluateBool) keeps a value
        (``value``: the integer constant, else 1 / 0): clang's CFG prunes the branch it never takes inside the
        expression (the statement-level cfg cannot show it)."""
        if self.nodes[node].get("value") is None and self.nodes[node]["kind"] != M.NUM:
            value = self.constant(expression)
            if not isinstance(value, int) and not _has_side_effects(expression):
                # (an operand with a call in it keeps no value: it is still evaluated, `(f(), 1)`)
                truth = self.known_condition(expression, own=0)
                value = None if truth is None else int(truth)
            if isinstance(value, int):
                self.nodes[node]["value"] = value

    def noreturn_call(self, e):
        """Clang's CFGBuilder::VisitCallExpr ends the block at the call (audit7 R4): the callee's type is a pointer
        to a noreturn function type (getFunctionExtInfo: a GNU `noreturn` on the function, the function pointer,
        the typedef, the member, the cast's type …), or its direct callee (Expr::getReferencedDeclOfCallee) is a
        function that is noreturn so far (FunctionDecl::isNoReturn) or a noreturn builtin, or it is
        `__builtin_assume(0)`."""
        reference = self.callee_reference(e["callee"])
        if reference is not None and reference.get("type") == "Identifier":
            target = self.lookup(reference["name"])
            if (target is None or self.nodes[target]["kind"] == M.FUNC) and \
                    self.noreturn_callee(reference["name"], target, e["arguments"]):
                return True
        t = self.value_ft(e["callee"])
        return self.is_pointer(t) and fn_noreturn(t[1])

    def callee_reference(self, e):
        """Clang's Expr::getReferencedDeclOfCallee: the callee through parentheses, `__extension__`, the selected
        `_Generic` association and `__builtin_choose_expr` arm (IgnoreParens), implicit conversions, `*` and `&`;
        None when a selection is not known."""
        for _ in range(200):
            if not isinstance(e, dict):
                return None
            kind = e.get("type")
            if kind == "UnaryExpression" and e.get("operator") in ("__extension__", "*", "&"):
                e = e["operand"]
            elif kind == "GenericSelection":
                selected = self.generic_selected(e)
                if selected is None:
                    return None
                e = e["associations"][selected]["expression"]
            elif kind == "CallExpression" and isinstance(e.get("callee"), dict) and \
                    e["callee"].get("type") == "Identifier" and e["callee"].get("name") == "__builtin_choose_expr" \
                    and len(e.get("arguments") or ()) == 3:
                chosen = self.constant(e["arguments"][0])
                if not isinstance(chosen, int):
                    return None
                e = e["arguments"][1 if chosen else 2]
            else:
                return e
        return None

    def noreturn_callee(self, name, target, arguments):
        """The call never returns (Clang's CFG ends the block): a function declared `_Noreturn` or with
        `__attribute__((noreturn))`, a noreturn library builtin (`exit`, `abort`, `_Exit`, `longjmp`), a noreturn
        builtin (`__builtin_trap`, `__builtin_unreachable`, `__builtin_abort`, `__builtin_longjmp`) or
        `__builtin_assume(0)`."""
        if target is not None and self.nodes[target].get("noreturn"):
            return True
        if name in _NORETURN_NAMES and (name.startswith("__builtin_") or not getattr(self.unit, "lenient", False)):
            # (the lenient tier is -ffreestanding: `exit` & co. are no library builtins there, declared or not -
            # only an attribute makes them noreturn; audit6 R30)
            return True
        if name == "__builtin_assume" and len(arguments) == 1:
            return self.constant(arguments[0]) == 0
        return False

    def note_noreturn(self):
        """A noreturn call evaluated whenever its statement is (not under ?:, &&, ||, sizeof …)."""
        if self.noreturn_ctx and not self.unevaluated:
            if not self.conditional_depth:
                self.noreturn_ctx[-1] = True
            else:
                self.maybe_noreturn_ctx[-1] = True

    def stmt_expr(self, expression):
        self.push_ctx()
        root = self.expr(expression)
        self.pop_ctx(root)
        return root

    # -- expressions ----------------------------------------------------------
    def expr(self, e, access="read", partial=False):
        if self.written_inits:
            e = self.written_inits.get(id(e), e)
        kind = e["type"]
        method = getattr(self, "e_" + kind, None)
        if method is None:
            self.fail(e, f"unknown expression node {kind}")
        if self.held_rejects is None:
            return method(e, access, partial)
        count = len(self.held_rejects)
        node = method(e, access, partial)
        if len(self.held_rejects or ()) > count:
            self.note_places(e, count)
        return node

    def e_Identifier(self, e, access, partial):
        name = e["name"]
        target = self.lookup(name)
        if target is None and name in _IMPLICIT_LOCALS and self.fn is not None:
            target = self.implicit_local(name, e)
        attrs = {"partial": True} if partial else {}
        if target is not None and self.nodes[target].get("implicit"):
            attrs["predefined"] = True        # __func__ & co. (Clang: PredefinedExpr, no declaration)
        node = self.add(M.USE, e, self.num(), name=name, access=access, **attrs)
        if target is None:
            self.check_builtin_use(name, e)
            target = self.unresolved_named(M.WHAT_SYMBOL, name, e, M.REASON_UNDECLARED)
        else:
            data = self.nodes[target]
            self.referenced.add(target)
            if not self.unevaluated and not (self.fn is not None and target == self.fn.node):
                self.used.add(target)
            self.flow_identifier(node, target)
            if data["kind"] == M.VAR:
                ct = self.ctype.get(target)
                if ct is not None:
                    self.ctype[node] = ct
                if access == "addr":
                    data["address_taken"] = True
                if self.fn is not None and target in self.fn.locals and self.ctx and not self.unevaluated:
                    self.ctx[-1][0].append((node, target))
            elif data["kind"] == M.FUNC:
                self.ctype[node] = self.ctype.get(target)
            self.check_internal_in_inline(e, target)
            self.check_register_array(e, target)
        self.edge(node, target, M.REF, access=access)
        return node

    def implicit_local(self, name, e):
        found = self.fn.implicit.get(name)
        if found is None:
            found = self.add(M.VAR, e, self.num(), name=name, type="const char []", role="local", storage="static",
                             qualifiers=["const"], pointer_depth=0, array_dims=[""], bit_width=None,
                             scope=self.fn.name, implicit=True)
            self.ast(self.fn.node, found, "decl", -1)
            self.fn.implicit[name] = found
        return found

    def unresolved_named(self, what, name, src, reason):
        key = (what, name)
        found = self.unresolved.get(key)
        if found is None:
            found = self.add(M.UNRESOLVED, src, ("s", self.main, f"?{what}:{name}"), name=name, what=what,
                             reason=reason)
            self.unresolved[key] = found
        return found

    def e_GNULabelAddress(self, e, access, partial):
        node = self.ope(e, "Unary", "&&", True)
        use = self.add(M.USE, None, self.num(), loc=self.where(self.member_loc(e, e["label"])), name=e["label"],
                       access="addr")
        self.nodes[use]["text"] = e["label"]
        self.ast(node, use, "operand", 0)
        if self.fn is not None:
            self.fn.label_refs.append((use, e.get("key", e["label"])))
        self.ctype[node] = ("void", (PTR,))
        return node

    def e_NumericLiteral(self, e, access, partial):
        value = _number(e["raw"])
        attrs = {"value": value} if value is not None else {}
        node = self.add(M.NUM, e, self.num(), raw=e["raw"], **attrs)
        return node

    def e_CharacterLiteral(self, e, access, partial):
        value = _character(e["raw"])
        attrs = {"value": value} if value is not None else {}
        return self.add(M.NUM, e, self.num(), raw=e["raw"], **attrs)

    def e_StringLiteral(self, e, access, partial):
        node = self.add(M.STR, e, self.num(), raw=" ".join(e["parts"]))
        raw = self.nodes[node]["raw"]   # the spelling as written: spaces inside the literal are kept
        self.nodes[node]["text"] = raw if len(raw) <= TEXT_LIMIT else raw[:TEXT_LIMIT - 1] + "…"
        self.ctype[node] = ("char", (ARR,))
        return node

    def ope(self, e, kind, name, prefix=False):
        return self.add(M.OPE, e, self.num(), type=kind, name=name, prefix=prefix)

    def e_BinaryExpression(self, e, access, partial):
        op = e["operator"]
        node = self.ope(e, "Binary", op)
        if op in ("&&", "||") and self.fn is not None:
            self.fn.complexity += 1
        left = self.expr(e["left"])
        if op in ("&&", "||"):
            self.conditional_depth += 1
            if self.known_condition(e["left"], own=_ALL_PARENS) is None:
                self.cond_path.append((id(e), 0, 1))        # (the right operand: a path that skips it)
                right = self.expr(e["right"])
                self.cond_path.pop()
            else:
                right = self.expr(e["right"])
        else:
            right = self.expr(e["right"])
        if op in ("&&", "||"):
            self.conditional_depth -= 1
            self.note_condition_value(left, e["left"])
            self.note_condition_value(right, e["right"])
            if self.fn is not None:
                # (VisitLogicalOperator: the left operand's block by tryEvaluateBool(LHS->IgnoreParens()), the
                # right one's by tryEvaluateBool(RHS->IgnoreParens()), else by that of the whole operator)
                found = self.known_condition(e["right"], own=_ALL_PARENS)
                if found is None:
                    found = self.known_condition(e, own=_ALL_PARENS)
                self.fn.truth[node] = (self.known_condition(e["left"], own=_ALL_PARENS), found)
        self.ast(node, left, "lhs", 0)
        self.ast(node, right, "rhs", 1)
        self.check_binary_types(e)
        self.check_pointer_arithmetic(e, op, left, right)
        if op in ("+", "-"):
            for side in (left, right):
                ct = self.resolve(self.ctype.get(side))
                if ct is not None and ct[1][:1] in ((PTR,), (ARR,)):
                    self.ctype[node] = (ct[0], (PTR,) + ct[1][1:])
                    break
        self.flow_binary(node, op, left, right)
        return node

    def e_AssignmentExpression(self, e, access, partial):
        op = e["operator"]
        node = self.add(M.OPE, e, self.num(), type="Assign", name=op, prefix=False)
        left = self.expr(e["left"], "write" if op == "=" else "readwrite")
        right = self.expr(e["right"])
        self.ast(node, left, "lhs", 0)
        self.ast(node, right, "rhs", 1)
        if self.ctype.get(left) is not None:
            self.ctype[node] = self.ctype[left]
        self.check_assignment_types(e)
        self.check_compound_assignment(e, op, left)
        self.check_void_assignment(e, op, right)
        self.flow_assign(node, op, left, right)
        return node

    def e_ConditionalExpression(self, e, access, partial):
        node = self.ope(e, "Ternary", "?:")
        if self.fn is not None:
            self.fn.complexity += 1
        if e["consequent"] is None:      # GNU `a ?: b`: `a` is both the condition and the value
            self.nodes[node]["omitted_operand"] = True
            parts = [self.expr(e["test"]), None, None]
            self.conditional_depth += 1
            self.cond_path.append((id(e), 0, 1))
            parts[2] = self.expr(e["alternate"])
            self.cond_path.pop()
            self.conditional_depth -= 1
            parts[1] = parts[0]
            self.ast(node, parts[0], "cond", 0)
            self.ast(node, parts[2], "else", 2)
            if self.fn is not None:
                # (the BinaryConditionalOperator's condition is the opaque common value: tryEvaluateBool goes
                # straight to EvaluateAsBooleanCondition of `a`)
                self.fn.truth[node] = self.evaluator.fold_truth(e["test"], opaque=True)
        else:
            parts = [self.expr(e["test"])]
            self.conditional_depth += 1
            known = self.known_condition(e["test"], own=0)        # (CFGBuilder::VisitConditionalOperator)
            if self.fn is not None:
                self.fn.truth[node] = known
            for number, (arm, dead) in enumerate(((e["consequent"], known is False), (e["alternate"], known is True))):
                self.dead_depth += dead
                if known is None:
                    self.cond_path.append((id(e), number, 2))
                parts.append(self.expr(arm))
                if known is None:
                    self.cond_path.pop()
                self.dead_depth -= dead
            self.conditional_depth -= 1
            for index, (role, child) in enumerate(zip(("cond", "then", "else"), parts)):
                self.ast(node, child, role, index)
        self.flow_value(node, parts[1], parts[2])
        self.note_condition_value(parts[0], e["test"])
        self.check_conditional_types(e)                 # (the condition first: CheckConditionalOperands)
        self.check_conditional(e, parts[1], parts[2])
        ct = self.ctype.get(parts[1]) or self.ctype.get(parts[2])
        if ct is not None and e["consequent"] is not None and (self.void_type(self.ctype.get(parts[1]))
                                                               or self.void_type(self.ctype.get(parts[2]))):
            ct = ("void", ())               # one void side: the result is void (C17 6.5.15p5)
        if ct is not None:
            self.ctype[node] = ct
        return node

    def e_CommaExpression(self, e, access, partial):
        node = self.ope(e, "Comma", ",")
        if id(e) in self.comma_places and e["left"].get("type") == "CommaExpression":
            self.comma_places[id(e["left"])] = self.comma_places[id(e)]
        left = self.expr(e["left"])
        right = self.expr(e["right"], access, partial)
        self.ast(node, left, "lhs", 0)
        self.ast(node, right, "rhs", 1)
        self.check_comma_operands(e)
        self.flow_value(node, right)
        if right in self.lv:
            self.lv[node] = self.lv[right]
        if self.ctype.get(right) is not None:
            self.ctype[node] = self.ctype[right]
        return node

    def e_UnaryExpression(self, e, access, partial):
        op = e["operator"]
        operand = e["operand"]
        if op in ("sizeof", "_Alignof", "__alignof__"):
            node = self.ope(e, "Sizeof" if op == "sizeof" else "Alignof", op, True)
            if operand["type"] == "TypeName":
                # (`sizeof(int[n])` evaluates `n`, Clang's CFG; `_Alignof(int[n])` does not)
                operand_ct = self.type_name_of(node, operand, evaluated="leading" if op == "sizeof" else False)
                self.check_sizeof(e, op, operand_ct, True)
                self.check_sizeof_complete(e, op, operand, operand_ct)
            else:
                self.unevaluated += 1
                self.unevaluated_operand += 1
                self.no_decay.add(id(operand))          # (the operand of sizeof: an array stays an array)
                child = self.expr(operand)
                self.ast(node, child, "operand", 0)
                self.unevaluated -= 1
                self.unevaluated_operand -= 1
                self.check_sizeof(e, op, self.ctype.get(child), False)
                self.check_sizeof_complete(e, op, operand)
            self.ctype[node] = (self.evaluator.size_type(), ())
            return node
        node = self.ope(e, "Unary", op, e.get("prefix", True))
        if op in ("++", "--"):
            child = self.expr(operand, "readwrite")
        elif op == "&":
            if operand.get("type") == "UnaryExpression" and operand.get("operator") == "*":
                self.after_amp.add(id(operand))
            self.no_decay.add(id(operand))
            child = self.expr(operand, "addr", partial)
        elif op in ("__real__", "__imag__") and access in ("write", "readwrite"):
            child = self.expr(operand, access, True)     # one part of the complex object is written
        elif op == "__extension__":
            self.extension_depth += 1                    # (silences the pedantic checks of its operand)
            if access in ("write", "readwrite"):
                child = self.expr(operand, access, partial)  # `__extension__ x` is the lvalue x
            else:
                child = self.expr(operand)
            self.extension_depth -= 1
        else:
            child = self.expr(operand)
        self.ast(node, child, "operand", 0)
        self.check_unary_types(e)
        if op in ("++", "--"):
            self.check_increment(e, op, child)
        ct = self.ctype.get(child)
        if op == "&":
            if ct is not None:
                self.ctype[node] = (ct[0], (PTR,) + ct[1])
        elif op == "*":
            ct = self.resolve(ct)
            if ct is not None and ct[1][:1] == (FUN,):
                self.ctype[node] = ct
            else:
                derived = self.deref(ct)
                if derived is not None:
                    self.ctype[node] = derived
        elif op == "__extension__":     # GNU: the operand's value, unchanged (Clang's UnaryOperator)
            if ct is not None:
                self.ctype[node] = ct
        elif ct is not None and op in ("++", "--", "+", "-", "~"):
            self.ctype[node] = ct
        self.flow_unary(node, op, child)
        return node

    def e_CastExpression(self, e, access, partial):
        node = self.ope(e, "Cast", f"({self.type_text(e['target'])})")
        self.cast_types[id(e["target"])] = e
        # (before the operand; its type is made after it)
        read = self.hold(self.type_name_read, e["target"])
        if not self.defines_tag(e["target"]["specifiers"]):
            self.release(read)
            read = []
        if e["operand"].get("type") == "CommaExpression":
            self.comma_places[id(e["operand"])] = self.written_start(e["operand"])
        made, kept = [], None
        if self.defines_tag(e["target"]):       # (the body is read before the operand: `(struct { int a[-1]; } *)y.m`)
            kept = self.hold(lambda: made.append(self.expr(e["operand"])))
        child = made[0] if made else self.expr(e["operand"])
        self.ast(node, child, "operand", 0)
        # the array bounds of the type name come first, as written (and as libclang's TypeLoc walk)
        typed = self.hold(lambda: made.append(self.type_name_of(node, e["target"], start=-50, record=False)))
        ct = made[-1]
        if kept is not None:
            self.release(self.by_place([error for error in typed if error[2] is not e], read))
            self.release(kept)
            typed = [error for error in typed if error[2] is e]
        else:
            typed = self.made_after(e, e["target"], typed)
        self.release(typed)
        self.ctype[node] = ct
        self.check_cast_types(e)
        self.flow_cast(node, child, ct)
        return node

    def made_after(self, e, target, typed):
        """The held errors ``typed`` of the type of ``target``, made once the operand of ``e`` is read (made_with)."""
        if self.made_with(target) is not e:
            return typed
        sizes = [d.get("size") for d in self.chain(target["declarator"])[1] if d["type"] == "ArrayDeclarator"]
        return [(*error[:2], e, *error[3:]) if any(error[2] is size and size is not None for size in sizes) else error
                for error in typed]         # (what is wrong in its parameters is found as they are read)

    def is_array(self, e):
        if e["type"] == "Identifier":
            target = self.lookup(e["name"])
            ct = self.resolve(self.ctype.get(target)) if target is not None else None
            return ct is not None and ct[1][:1] == (ARR,)
        return e["type"] == "MemberExpression" and e["operator"] == "."

    def e_SubscriptExpression(self, e, access, partial):
        node = self.ope(e, "Index", "[]")
        whole = access in ("write", "readwrite", "addr") and self.is_array(e["base"])
        base = self.expr(e["base"], access if whole else "read", whole and access != "addr")
        index = self.expr(e["index"])
        self.ast(node, base, "base", 0)
        self.ast(node, index, "index", 1)
        self.check_subscript_types(e)
        ct = self.deref(self.ctype.get(base)) or self.deref(self.ctype.get(index))
        if ct is not None:
            self.ctype[node] = ct
        self.flow_subscript(node, base, index)
        return node

    def e_MemberExpression(self, e, access, partial):
        op = e["operator"]
        node = self.ope(e, "Member", op)
        if op == ".":
            base = self.expr(e["base"], access, access in ("write", "readwrite"))
        else:
            base = self.expr(e["base"])
        self.ast(node, base, "base", 0)
        self.check_member_types(e)
        ct = self.ctype.get(base)
        if op == "->":
            ct = self.deref(ct)
        struct = self.struct_of(ct)
        field = self.find_field(struct, e["member"]) if struct is not None else None
        attrs = {"partial": True} if partial else {}
        member = self.add(M.USE, None, self.num(), loc=self.where(self.member_loc(e)), name=e["member"],
                          access=access, **attrs)
        self.nodes[member]["text"] = e["member"]
        if struct is not None and not self.nodes[struct]["is_complete"]:
            self.needs_complete.add(struct)
        self.ast(node, member, "member", 1)
        if field is None:
            target = self.unresolved_named(M.WHAT_SYMBOL, "." + e["member"], e, M.REASON_UNKNOWN_MEMBER)
        else:
            target = field
            if self.ctype.get(field) is not None:
                self.ctype[node] = self.ctype[field]
        self.flow_member(node, field, e["member"])
        self.edge(member, target, M.REF, access=access)
        return node

    def e_CallExpression(self, e, access, partial):
        callee = e["callee"]
        if callee["type"] == "Identifier" and self.lookup(callee["name"]) is None and _NOT_CALL.fullmatch(
                callee["name"]):
            node = self.ope(e, "Builtin", callee["name"])
            for index, argument in enumerate(e["arguments"]):
                self.ast(node, self.expr(argument), "arg", index)
            if callee["name"] == "__builtin_choose_expr":       # (once its arguments are built: ActOnChooseExpr)
                self.about(e)
                self.check_choose_conditions(e)
            if callee["name"].startswith(("__atomic_", "__c11_atomic_")):
                self.check_builtin_arguments(e)         # (Clang's BuildAtomicExpr, audit8 R10)
            elif callee["name"] == "__builtin_shufflevector":
                self.check_shufflevector(e)
            return node
        node = self.add(M.CALL, e, self.num(), callee_name="", resolved=M.UNKNOWN, reason="")
        data = self.nodes[node]
        sync_use = None
        if callee["type"] == "Identifier":
            name = callee["name"]
            target = self.lookup(name)
            data["callee_name"] = name
            use = self.add(M.USE, callee, self.num(), name=name, access="call")
            if target is None:
                if _BUILTIN.fullmatch(name) and sync_fixed(name) is not None:
                    # an overloaded __sync builtin: the callee is the sized form, known once the arguments are
                    # typed (below; audit9 D7)
                    data["resolved"] = M.BUILTIN
                    sync_use = use
                elif _BUILTIN.fullmatch(name):
                    target = self.builtin_func(name, callee)
                    data["resolved"] = M.BUILTIN
                    self.edge(node, target, M.CALL_LAYER, certainty=M.CERTAIN)
                else:
                    # C89 implicit declaration `int name()`: Clang makes an implicit FunctionDecl.
                    # Whether a declaration comes later in the unit is known only at its end.
                    data["resolved"] = M.IMPLICIT
                    data["reason"] = M.REASON_IMPLICIT
                    self.implicit_calls.append((node, use, name, callee))
                    self.implicit_names.add(name)
                    # Clang declares it implicitly (Sema::ImplicitlyDefineFunction, at this call's name) when no
                    # earlier implicit declaration is in scope, in the innermost compound statement (a block, a
                    # statement expression; not the scope of an `if` / `while` body without braces, a `for` header
                    # or a `switch` condition: isCompoundStmtScope), where the blocks inside it see it too
                    visible = any((id(scope), name) in self.implicit_marks for scope in self.scopes)
                    home = next((scope for scope, compound in zip(reversed(self.scopes),
                                                                  reversed(self.compound_scopes)) if compound),
                                self.scopes[-1])
                    mark = (id(home), name)
                    if not visible:
                        self.implicit_marks.add(mark)
                        self.alive_scopes.append(home)
                        place = self.placed(callee)
                        self.implicit_places.setdefault(name, []).append({"file": place[0], "line": place[1],
                                                                          "col": place[2]})
                    target = None
            elif self.nodes[target]["kind"] == M.FUNC:
                if self.nodes[target].get("builtin"):
                    data["resolved"] = M.BUILTIN
                else:
                    self.direct_calls.append((node, target))
                    self.referenced.add(target)
                    if not self.unevaluated and not (self.fn is not None and target == self.fn.node):
                        self.used.add(target)
                self.edge(node, target, M.CALL_LAYER, certainty=M.CERTAIN)
                self.ctype[use] = self.ctype.get(target)
            else:
                data["resolved"] = M.FUNCPTR
                if self.nodes[target]["kind"] == M.VAR:
                    self.flow_identifier(use, target)
                    self.ctype[use] = self.ctype.get(target)
                    if self.fn is not None and target in self.fn.locals and self.ctx:
                        self.ctx[-1][0].append((use, target))
            if target is not None:
                self.edge(use, target, M.REF, access="call")
                self.check_internal_in_inline(callee, target)
            callee_node = use
        else:
            callee_node = self.expr(callee)
            data["callee_name"] = self.raw(callee)
            data["resolved"] = M.FUNCPTR
        self.ast(node, callee_node, "callee", 0)
        direct = callee["type"] == "Identifier" and data["resolved"] != M.FUNCPTR
        target_func = self.lookup(callee["name"]) if direct else None
        if target_func is not None and self.nodes[target_func]["kind"] != M.FUNC:
            target_func = None
        arguments = []
        if len(e["arguments"]) == 1:
            self.paren_owned[id(e["arguments"][0])] = 1     # (the call's parentheses are not a ParenExpr)
        for index, argument in enumerate(e["arguments"]):
            child = self.expr(argument)
            self.ast(node, child, "arg", index + 1)
            arguments.append(child)
        if sync_use is not None:
            sized = self.sync_sized_name(callee["name"], e["arguments"])
            if sized != callee["name"]:
                data["callee_name"] = sized
                data["callee_written"] = callee["name"]
                self.nodes[sync_use]["name"] = sized
            target = self.builtin_func(sized, callee)
            self.edge(node, target, M.CALL_LAYER, certainty=M.CERTAIN)
            self.edge(sync_use, target, M.REF, access="call")
        self.check_call_types(e)
        self.check_builtin_arguments(e)
        self.check_format_pointers(e)
        ct = self.returned(self.ctype.get(callee_node))
        if ct is not None:
            self.ctype[node] = ct
        if self.noreturn_call(e):
            data["noreturn"] = True
            self.note_noreturn()
        self.flow_call(node, callee_node, callee["name"] if direct else "", target_func, arguments)
        return node

    def builtin_func(self, name, src):
        found = self.builtins.get(name)
        if found is None:
            found = self.add(M.FUNC, src, ("s", self.main, name), name=name, ret_type="", storage="",
                             is_definition=False, variadic=True, inline=False, doc="", complexity=None, type="",
                             builtin=True)
            self.builtins[name] = found
        return found

    def e_CompoundLiteral(self, e, access, partial):
        self.plain_initializer(e)
        node = self.ope(e, "CompoundLiteral", f"({self.type_text(e['target'])})")
        ct = self.type_name_of(node, e["target"], start=-50, record=False)
        dims = self.array_dims(self.chain(e["target"]["declarator"])[1])
        slot = self.flow_object(node, ct)
        self.init_ft[id(e)] = self.type_name_ft(e["target"])
        queued_from = len(self.pending_init)
        self.init_depth += 1
        try:
            self.ast(node, self.init_list(e, e["elements"], ct, [slot], dims, loc=self.brace_loc(e)), "init", 0)
        finally:
            self.init_depth -= 1
        self.check_vla_compound_literal(e)
        made = self.type_name_ft(e["target"])
        if self.check_on and made is not None and (self.void_t(made) or made[0] in ("s", "e") and self.incomplete(made)):
            # (BuildCompoundLiteralExpr: RequireCompleteType, before its initializers are converted; spec 12.22.22)
            self.about(e)
            self.type_reject(self.start_of(e), f"variable has incomplete type {self.show(made)}")
        sizeless = self.init_ft.get(id(e))
        if self.check_on and self.sizeless_t(sizeless) and e["elements"]:
            # (an SVE type: the first element, through the braces around it, is converted to the type)
            item = e["elements"][0]
            while item.get("type") == "InitializerList" and item.get("elements"):
                item = item["elements"][0]
            if item.get("type") not in ("InitializerList", "DesignatedInitializer"):
                self.pending_init.append((item, sizeless))
        saved, self.flex_entity = getattr(self, "flex_entity", None), None
        # (its own object, also inside another initializer: Clang builds it, and reports its errors, before the
        # list around it is checked)
        self.run_init_checks(e, ct, dims, queued_from)
        self.flex_entity = saved
        self.ctype[node] = ct
        if self.fn is None or self.nonfn_ctx:
            # (ActOnCompoundLiteral: a literal outside a function body (the file scope, an enumerator value, a
            # bit-field width) has static storage: CheckForConstantInitializer — audit9 W 1)
            self.check_constant_initializer(e, target=self.type_name_ft(e["target"]))
        self.ctype[node] = ct
        return node

    def e_GNUStatementExpression(self, e, access, partial):
        if self.ctx and not self.unevaluated:
            self.ctx[-1][1].append(e)
            if self.dead_depth and self.fn is not None:
                self.fn.dead_gnu.add(id(e))     # (in the arm a constant condition never takes: unreachable)
            elif len(self.cond_path) > self.ctx_depths[-1] and self.fn is not None:
                # (in an operand of ?: / && / || the statement may skip: spec 12.22.10)
                self.fn.cond_gnu[id(e)] = tuple(self.cond_path[self.ctx_depths[-1]:])
        node = self.block(e["body"], depth=self.depth + 1, src=e)
        if self.fn is not None:
            self.fn.gnu_block[node] = id(e)
        items = e["body"]["items"]
        if items and items[-1]["type"] == "ExpressionStatement" and items[-1]["expression"] is not None:
            root = self.fn.stmt_map.get(id(items[-1])) if self.fn is not None else None
            if root is not None and self.ctype.get(root) is not None:
                self.ctype[node] = self.ctype[root]
            if root is not None:
                self.flow_value(node, root)
        return node

    def e_BuiltinExpression(self, e, access, partial):
        name = e["name"]
        node = self.ope(e, "Builtin", name)
        if name == "__builtin_va_arg":
            self.ast(node, self.expr(e["arguments"][0], "readwrite"), "arg", 0)
            self.ctype[node] = self.type_name_of(node, e["arguments"][1])
            self.flow_va_arg(node)
            self.check_va_arg(e)
        elif name == "__builtin_convertvector":
            # (Clang's ConvertVectorExpr: the operand, then the vector type it is converted to — audit8 R11)
            self.ast(node, self.expr(e["arguments"][0]), "arg", 0)
            self.ctype[node] = self.type_name_of(node, e["arguments"][1])
            self.check_convertvector(e)
        elif name == "__builtin_bit_cast":
            # (Clang's BuiltinBitCastExpr: the type name is read, then the operand; the type is made after it, and
            # their sizes must be equal — audit9 U; spec 12.22.25 M2)
            target, made = e["arguments"][0], []
            self.cast_types[id(target)] = e
            bodied = self.defines_tag(target["specifiers"])
            if not bodied:
                self.type_name_read(target)
            typed = self.hold(lambda: made.append(self.type_name_of(node, target)))
            self.ctype[node] = made[0]
            if bodied:
                self.release(typed)
            self.ast(node, self.expr(e["arguments"][1]), "arg", 0)
            if not bodied:
                self.release(self.made_after(e, target, typed))
            self.check_bit_cast(e)
        elif name == "__builtin_vectorelements":
            operand = e["arguments"][0]
            if operand["type"] == "TypeName":
                self.type_name_of(node, operand, evaluated=False)
            else:
                self.unevaluated += 1                   # (like sizeof: the operand is not evaluated)
                self.no_decay.add(id(operand))
                self.ast(node, self.expr(operand), "operand", 0)
                self.unevaluated -= 1
            self.ctype[node] = (self.evaluator.size_type(), ())
            self.check_vectorelements_operand(e)
        elif name == "__builtin_types_compatible_p":   # GNU, takes two type names; a constant int
            self.nodes[node]["operand_type"] = ", ".join(self.type_text(t) for t in e["arguments"])
            for position, target in enumerate(e["arguments"]):
                self.type_name_of(node, target, start=50 + 10 * position)
            self.ctype[node] = ("int", ())
        else:
            of = self.type_name_of(node, e["arguments"][0])
            for index, part in enumerate(self.designation(e["arguments"][1])):
                self.ast(node, part, "item", index)
            self.ctype[node] = (self.evaluator.size_type(), ())
            self.check_offsetof(e, self.struct_of(of))
        return node

    @staticmethod
    def known_vla(t):
        """The type ``t`` is an array of variable length, or of elements that are."""
        while t is not None and t[0] == "a":
            if t[2] == "?":
                return True
            t = t[1]
        return False

    def check_bit_cast(self, e):
        """Sema::BuildBuiltinBitCastExpr: the sizes of the operand's type and of the type differ - at the builtin."""
        self.about(e)
        if not self.check_on or self.names_unresolved(e):
            return
        # (no array or function decays: CheckBuiltinBitCast compares the types as they are written)
        t, s = self.type_name_ft(e["arguments"][0]), self.expr_ft(e["arguments"][1])
        if t is not None and self.incomplete(t) and (t[0] in ("s", "e") or self.void_t(t)):
            self.about(e)                       # (the types were asked for)
            self.type_reject(self.start_of(e), f"cast to incomplete type {self.show(t)}")
            return
        if s is not None and s[0] in ("s", "e", "a") and self.incomplete(s):
            self.about(e)                       # (the types were asked for)
            self.type_reject(self.start_of(e), f"incomplete type {self.show(s)} where a complete type is required")
            return
        target = self.evaluator.type_name_typed(e["arguments"][0])
        source = self.evaluator.type_of(e["arguments"][1])
        if target is None or source is None or target[0] is None or source[0] is None:
            return
        to, of = self.evaluator.size_align(*target), self.evaluator.size_align(*source)
        sizes = [d["size"] for d in self.chain(e["arguments"][0]["declarator"])[1] if d["type"] == "ArrayDeclarator"
                 and isinstance(d.get("size"), dict)]
        if not all(self.is_integer(self.value_ft(size)) for size in sizes):
            return                  # (no type: reported as that)
        if self.known_vla(t):
            to = (0, 1)             # (ASTContext::getTypeInfo: a variable length array has the size 0)
        if self.known_vla(s):
            of = (0, 1)
        elif s is not None and s[0] == "p":
            of = tuple(self.evaluator.layout["pointer"][:2])        # (`f + 1`: a pointer to a function)
        if s is not None and s[0] == "f":
            of = (0, 1)
        if to is not None and of is not None and to[0] != of[0]:
            self.about(e)                       # (the types were asked for)
            self.type_reject(self.start_of(e), f"__builtin_bit_cast source size does not equal destination size "
                                               f"({of[0]} vs {to[0]})")

    def check_shufflevector(self, e):
        """Sema::SemaBuiltinShuffleVector: at least two arguments (at the `)`), the first two vectors of one type
        (with two arguments: the second an integer vector of as many elements), every index an integer constant
        expression, -1 or below twice the number of elements (at the builtin's name; audit8 R11)."""
        self.about(e)
        if not self.check_on or self.names_unresolved(e):
            return
        arguments = e["arguments"]
        at = self.start_of(e)
        if len(arguments) < 2:
            end = self.end_of(e)
            self.type_reject(end - 1 if end is not None and self.source[end - 1] == ")" else None,
                             f"too few arguments to function call, expected at least 2, have {len(arguments)}")
            return
        shapes = []
        for argument in arguments[:2]:
            typed = self.evaluator.type_of(argument)
            shapes.append(self.shape(typed[0], list(typed[1])) if typed is not None and typed[0] is not None
                          else None)
            if shapes[-1] is None and self.unvectored(argument):
                shapes[-1] = ("other",)
        if None in shapes:
            return
        if shapes[0][0] != "vector" or shapes[1][0] != "vector":
            self.type_reject(at, "first two arguments to '__builtin_shufflevector' must be vectors")
            return
        count = shapes[0][1]
        if len(arguments) == 2:
            element = shapes[1][2][0]
            if self.evaluator.int_type(element) is None or shapes[1][1] != count:
                self.type_reject(at, "first two arguments to '__builtin_shufflevector' must have the same type")
                return
        else:
            types = [self.resolve(self.evaluator.type_of(a)[0]) for a in arguments[:2]]
            if types[0] is None or types[1] is None:
                return
            if types[0] != types[1]:
                self.type_reject(at, "first two arguments to '__builtin_shufflevector' must have the same type")
                return
        for argument in arguments[2:]:
            if self.ice_problem(argument) is not None:
                self.type_reject(at, "index for __builtin_shufflevector must be a constant integer")
                return
            value = self.constant(argument)
            if isinstance(value, int) and value != -1 and not 0 <= value < 2 * count:
                self.type_reject(at, "index for __builtin_shufflevector must be less than the total number of "
                                     "vector elements")
                return

    def unvectored(self, e):
        """The type of the expression ``e`` is known and no vector (a struct, one that is not complete too, `void` …)."""
        t = self.expr_ft(e)
        return t is not None and t[0] in ("s", "e", "p", "a", "f")

    def check_convertvector(self, e):
        """Sema::SemaConvertVectorExpr: the operand and the type both vectors of the same number of elements (at
        the builtin's name)."""
        self.about(e)
        if not self.check_on or self.names_unresolved(e):
            return
        source = self.evaluator.type_of(e["arguments"][0])
        target = self.type_name(e["arguments"][1])
        source_shape = self.shape(source[0], list(source[1])) if source is not None and source[0] is not None \
            else None
        if source_shape is not None and source_shape[0] != "vector" and self.vecish(self.expr_ft(e["arguments"][0])):
            source_shape = None             # (`y ? 1 : v`: the evaluator's type is that of one side)
        if source_shape is None and self.unvectored(e["arguments"][0]):
            source_shape = ("other",)
        target_shape = self.shape(target, self.array_dims(self.chain(e["arguments"][1]["declarator"])[1]))
        if target_shape is None:
            resolved = self.resolve(target)
            if resolved is not None and (resolved[1] or (isinstance(resolved[0], int) and self.nodes[resolved[0]].get(
                    "category") in ("struct", "union", "enum"))):
                target_shape = ("other",)        # (an incomplete struct is no vector either)
        at = self.start_of(e)
        if source_shape is not None and source_shape[0] != "vector":
            self.type_reject(at, "first argument to __builtin_convertvector must be a vector")
        elif target_shape is not None and target_shape[0] != "vector":
            self.type_reject(at, "second argument to __builtin_convertvector must be of vector type")
        elif source_shape is not None and target_shape is not None and source_shape[1] != target_shape[1]:
            self.type_reject(at, "first two arguments to __builtin_convertvector must have the same number of "
                                 "elements")

    def designation(self, member):
        """offsetof member designator → Init nodes (field / index) in order: the first field at its name, a later
        field at its ".", an index at its "[" (Clang's OffsetOfNode ranges)."""
        kind = member["type"]
        if kind == "Identifier":
            return [self.add(M.INIT, member, self.num(), type="field", name=member["name"])]
        parts = self.designation(member["base"])
        base = self.positions.get(id(member["base"]))
        span = self.positions.get(id(member))
        punct = self.token_after(base[1], "." if kind == "MemberExpression" else "[") if base else None
        loc = self.loc_at(punct, span[1]) if punct is not None and span is not None else None
        if kind == "MemberExpression":
            parts.append(self.add(M.INIT, member, self.num(), loc=loc, type="field", name=member["member"]))
        else:
            index = self.add(M.INIT, member, self.num(), loc=loc, type="index", name="")
            self.ast(index, self.expr(member["index"]), "index", 0)
            parts.append(index)
        return parts

    def token_after(self, offset, wanted):
        """The offset of ``wanted`` as the next character after ``offset`` (whitespace skipped), or None."""
        at = offset
        while at < len(self.source) and self.source[at].isspace():
            at += 1
        return at if self.source.startswith(wanted, at) else None

    def e_GenericSelection(self, e, access, partial):
        node = self.ope(e, "Generic", "_Generic")
        self.unevaluated += 1
        self.unevaluated_operand += 1
        self.ast(node, self.expr(e["expression"]), "operand", 0)
        self.unevaluated -= 1
        self.unevaluated_operand -= 1
        for association in e["associations"] if not self.defines_tag(e["associations"]) else ():       # (a tag of another kind, before the types are compared)
            if association["target"] is not None:
                self.type_name_tags(association["target"])
        if self.defines_tag(e["associations"]):
            selected = self.generic_selected(e)
        else:
            made = []                       # (what is wrong with the types is found as each is built, below)
            self.in_evaluator = getattr(self, "in_evaluator", 0) + 1
            try:
                self.hold(lambda: made.append(self.generic_selected(e)))
            finally:
                self.in_evaluator -= 1
            selected = made[0]
        for index, association in enumerate(e["associations"], 1):
            target = association["target"]
            made = []                       # (its errors after those of the type name before it; spec 12.22.25 M5)
            kept = self.hold(lambda: made.append(self.expr(association["expression"])))
            child = made[0]
            self.flow_value(node, child, *([node] if node in self.val else []))
            attrs = {"layer": M.AST, "role": "value", "index": index,
                     "association": "default" if target is None else self.type_text(target)}
            if selected is not None:
                attrs["selected"] = index - 1 == selected
            self.edges.append((node, child, attrs))
            if target is not None:
                self.type_name_of(node, target, start=900 + 10 * index, record=False)
            self.release(kept)
        self.check_generic(e)
        return node

    def generic_selected(self, e):
        """The index of the association `_Generic` selects (C17 6.5.1.1: the type of the controlling expression
        after lvalue conversion — no qualifier, arrays and functions as pointers), or None when the types are not
        known well enough (only the selected one is evaluated: clang's CFG has it alone)."""
        found = self.generic_selected_ft(e)
        if found is not False:
            return found
        try:
            typed = self.evaluator.type_of(e["expression"])
        except (KeyError, TypeError, AttributeError, ValueError):
            typed = None
        if typed is None or typed[0] is None:
            return None
        base, derivs = typed[0]
        if derivs[:1] in (("array",), ("func",)):
            derivs = ("ptr",) + (derivs[1:] if derivs[0] == "array" else derivs)
        wanted = self.canonical_type((base, derivs))
        if wanted is None:
            return None
        default = None
        for index, association in enumerate(e["associations"]):
            target = association["target"]
            if target is None:
                default = index
                continue
            _, chain = self.chain(target["declarator"])
            qualified = not chain and any(s in ("const", "volatile", "restrict", "_Atomic")
                                          for s in target["specifiers"] if isinstance(s, str))
            self.in_evaluator = getattr(self, "in_evaluator", 0) + 1        # (its errors are the association's, built later)
            try:
                ct = self.canonical_type(self.type_name(target))
            finally:
                self.in_evaluator -= 1
            if ct is None:
                return None
            if ct == wanted and not qualified:
                return index
        return default

    def generic_selected_ft(self, e):
        """generic_selected by the full types (c_types): the index, None (no association matches and no
        default), or False when a type is not known."""
        controlling = self.value_ft(e["expression"])
        if not self.known_kind(controlling) and self.vector_of(controlling) is None:
            return False
        default = None
        for index, association in enumerate(e["associations"]):
            target = association["target"]
            if target is None:
                default = index
                continue
            t = self.type_name_ft(target)
            if t is None:
                return False
            same = self.compatible(controlling, t)
            if same is None:
                return False
            if same:
                return index
        return default

    # -- initializers ---------------------------------------------------------
    def capacity(self, ct, dims):
        """Number of scalars an object of this type takes in a brace-elided initializer, or None."""
        resolved = self.resolve(ct)
        if resolved is None:
            return None
        if resolved[1][:1] == (ARR,):
            if not dims or not isinstance(dims[0], int):
                return None
            inner = self.capacity((resolved[0], resolved[1][1:]), dims[1:])
            return None if inner is None else dims[0] * inner
        struct = self.struct_of(resolved)
        if struct is None:
            return 1
        fields = self.fields.get(struct, ())
        if not fields:
            return None
        sizes = [self.capacity(self.ctype.get(var), self.var_dims.get(var, [])) for _, var in fields]
        if any(size is None for size in sizes):
            return None
        return sizes[0] if self.nodes[struct]["category"] == "union" else sum(sizes)

    def initializer(self, init, ct, slots, dims=None):
        if init["type"] == "InitializerList":
            self.init_depth += 1
            try:
                node = self.init_list(init, init["elements"], ct, slots, dims)
            finally:
                self.init_depth -= 1
            if self.init_depth == 0:
                owner = self.nodes[slots[0]] if slots and isinstance(slots[0], int) else {}
                self.flex_entity = "static" if owner.get("kind") == M.VAR and (
                    owner.get("role") == "global" or owner.get("storage") in ("static", "extern")) else "local"
                try:
                    self.run_init_checks(init, ct, dims)
                finally:
                    self.flex_entity = None
            return node
        node = self.expr(init)
        terms = self.terms(node)
        if terms:
            site = self.site(node)
            for slot in slots:
                self.flow_slot(slot, terms, site)
        return node

    def brace_loc(self, e):
        """The ``{`` … ``}`` of a compound literal ``(T){…}`` (Clang's InitListExpr begins at the brace)."""
        span = self.positions.get(id(e))
        target = self.positions.get(id(e["target"]))
        if span is None or target is None:
            return None
        at = target[1]
        for wanted in ")", "{":
            while at < span[1] and self.source[at].isspace():
                at += 1
            if at >= span[1] or self.source[at] != wanted:
                return None
            at += 1
        return self.loc_at(at - 1, span[1])

    def init_list(self, src, elements, ct, slots, dims=None, loc=None):
        node = self.add(M.INIT, src, self.num(), loc=loc, type="list", name="")
        dims = list(dims or [])
        resolved = self.resolve(ct)
        if resolved is not None and not resolved[1] and not isinstance(resolved[0], tuple) \
                and resolved[0] in self.vector_types:       # (a typeof Orion has no type for: not a key)
            self.vector_lists.add(id(src))      # (a vector's braces: evaluated whole - audit9 U QO)
        struct = self.struct_of(resolved)
        element = (resolved[0], resolved[1][1:]) if resolved is not None and resolved[1][:1] == (ARR,) else None
        fields = [f for f in self.fields.get(struct, ())] if struct is not None else []
        self.check_nonaggregate_designation(src, elements, ct, dims)
        self.check_init_list(src, elements, fields, ct, dims)
        cursor = 0
        paths = []          # the subobject each item initializes (indices), None if not known
        top = 0             # next top-level position for an item without designator
        for index, item in enumerate(elements):
            if item["type"] == "DesignatedInitializer":
                child, cursor, path = self.designated(item, resolved, slots, fields, cursor)
                paths.append(path)
                top = path[0] + 1 if path is not None and len(path) == 1 else None
            else:
                paths.append([top] if top is not None else None)
                top = top + 1 if top is not None else None
                if element is not None:
                    child = self.initializer(item, element, slots, dims[1:])
                elif struct is not None:
                    field = fields[cursor][1] if cursor < len(fields) else None
                    child = self.initializer(item, self.ctype.get(field) if field is not None else None,
                                             [field] if field is not None else [],
                                             self.var_dims.get(field) if field is not None else None)
                    cursor += 1
                else:
                    child = self.initializer(item, resolved, slots)
            self.ast(node, child, "item", index)
            self.list_items.setdefault(node, []).append(child)
        ranged = any(d.get("last") is not None for e in elements if e["type"] == "DesignatedInitializer"
                     for d in e["designators"])
        if any(e["type"] == "DesignatedInitializer" for e in elements) and (ranged or _reordered(paths)):
            # (a GNU range `[a ... b] = x` is copied once per element in the semantic list)
            # The semantic initializer list (what Clang dumps) orders, merges or drops these items.
            self.nodes[node]["reordered"] = True
        self.list_node_of[id(src)] = node
        return node

    def designated(self, item, ct, slots, fields, cursor):
        first = None
        previous = None
        current, targets = ct, slots
        path = []
        for designator in item["designators"]:
            if designator["type"] == "FieldDesignator":
                name = designator["name"]
                part = self.add(M.INIT, designator, self.num(), type="field", name=name)
                struct = self.struct_of(current)
                field = self.find_field(struct, name) if struct is not None else None
                position = next((i for i, f in enumerate(self.fields.get(struct, ()))
                                 if f[0] == name), None) if struct is not None else None
                if path is not None:
                    path = path + [position] if position is not None else None
                if previous is None and struct is not None:
                    position = next((i for i, f in enumerate(fields) if f[0] == name), None)
                    if position is not None:
                        cursor = position + 1
                current = self.ctype.get(field) if field is not None else None
                targets = [field] if field is not None else []
            else:
                part = self.add(M.INIT, designator, self.num(), type="index", name="")
                self.ast(part, self.expr(designator["index"]), "index", 0)
                if designator.get("last") is not None:   # GNU [first ... last]
                    self.ast(part, self.expr(designator["last"]), "index", 0)
                    path = None
                elif path is not None:
                    value = self.constant(designator["index"])
                    path = path + [value] if isinstance(value, int) else None
                resolved = self.resolve(current)
                current = (resolved[0], resolved[1][1:]) if resolved is not None and resolved[1][:1] == (ARR,) else None
            if previous is not None:
                self.ast(previous, part, "item", 1)
            else:
                first = part
            previous = part
        value = self.initializer(item["value"], current, targets)
        self.check_designation(item)        # (Clang's ActOnDesignatedInitializer, after the value: audit8 R18)
        self.designated_value[first] = value
        self.ast(previous, value, "value", 2)
        return first, cursor, path

    # -- which initializers Clang keeps (C17 6.7.9) ---------------------------------
    def shape(self, ct, dims, depth=0):
        """("scalar",) / ("array", length, element ct, element dims) / ("struct"|"union", [(ct, dims)…], names),
        or None when the type is not known (unresolved, incomplete).  ``length`` is an int, None (no
        length: ``[]`` or a flexible array member) or "?" (not a constant)."""
        if ct is None or depth > 40:
            return None
        base, derivs = ct
        if isinstance(base, tuple):
            return None
        if derivs:
            if derivs[0] == ARR:
                return ("array", dims[0] if dims else "?", (base, derivs[1:]), list(dims[1:]))
            return ("scalar",)
        if isinstance(base, int):
            if base in self.typedef_ct:
                return self.shape(self.typedef_ct[base], self.typedef_dims.get(base, []), depth + 1)
            category = self.nodes[base].get("category")
            if category in _STRUCTS:
                if not self.nodes[base]["is_complete"]:
                    return None
                fields = self.fields.get(base, ())
                return (category, [(self.ctype.get(var), self.var_dims.get(var, [])) for _, var in fields],
                        [name for name, _ in fields], [var for _, var in fields])
        if isinstance(base, str) and base in self.vector_types:
            # (a GNU vector: Clang's CheckVectorType in C — its elements like an array's, a vector expression
            # initializes it whole; audit8 R11)
            words, size = self.vector_types[base]
            element = self.evaluator.scalar_layout(words)
            if element is None or not element[0]:
                return None
            return ("vector", size // element[0], (words, ()), [])
        return ("scalar",)

    def is_char_array(self, shape, string=None):
        """``shape`` is an array a string literal initializes as a whole (Clang's IsStringInit, SIF_None): of a
        character type for a narrow / u8 literal, of a type compatible with wchar_t / char16_t / char32_t for an
        L / u / U one (`int w[] = { L"ab" }` has 3 elements).  Without ``string``: an array of a character type."""
        if shape is None or shape[0] != "array":
            return False
        element = self.resolve(shape[2])
        if element is None or element[1] or not isinstance(element[0], str):
            return False
        if string is None:
            return "char" in element[0]
        from .c_checks import _canonical_words
        name = _canonical_words(element[0])
        prefixes = [part[:part.index('"')] for part in string.get("parts") or () if '"' in part]
        prefix = next((x for x in prefixes if x not in ("", "u8")), "")
        if prefix == "":
            return name in ("char", "signed char", "unsigned char")
        wide = self.wide_types().get(prefix)
        return wide is not None and name == wide[1]

    def check_initializer(self, ast, ct, dims):
        """The semantic form Clang builds of a brace-enclosed initializer (C17 6.7.9), from the syntactic one.

        Every item is placed in the subobject it initializes — a path of member / element indices, brace
        elision and designators followed.  ``excess=True`` marks an item that initializes nothing,
        ``overridden=True`` one whose subobject a later item initializes again (both are dropped from the
        semantic form); every kept value gets ``semantic_index``, its position(s) in the semantic order
        (subobject order; a GNU range ``[a ... b] = v`` places one value at several indices), and the list
        ``semantic_count``.  ``length_unknown`` if a type is not known (then none of this is set)."""
        node = self.list_node_of.get(id(ast))
        self.placements = []
        shape = self.shape(ct, list(dims or []))
        try:
            self.walk_list(ast, shape, ())
        except _UnknownShape:
            if node is not None:
                self.nodes[node]["length_unknown"] = True
            self.placements = None
            return
        alive = {}                      # index path -> item, of the placements not overridden (yet)
        # index path -> the brace list whose structured (semantic) list stands there (audit9 D8): a later item for
        # the same subobject or one that contains it replaces that list as a whole — Clang's InitListChecker
        # updateInit drops the earlier InitListExpr with everything in it — while a designator into it
        # (`.p[0].y = 5` after `.p[0] = {1, 2}`) updates the list in place
        alive_lists = {}
        lists_placed = []
        designated = any(kind == "designated" for kind, _, _ in self.placements)
        for kind, path, item in self.placements:
            if kind == "designated":
                continue
            indices = tuple(index for index, _ in path)
            if kind == "list":          # (after the list's reset; after its value in braces around a scalar)
                if indices and item is not None:
                    alive_lists.setdefault(indices, []).append(item)
                    lists_placed.append(item)
                continue
            alive.pop(indices, None)
            alive_lists.pop(indices, None)
            if designated and (kind != "value" or any(union for _, union in path)):
                unions = [depth for depth, (_, union) in enumerate(path) if union]
                for found in (alive, alive_lists):
                    for other in [p for p in found
                                  if p[:len(indices)] == indices
                                  or any(p[:d] == indices[:d] and len(p) > d and p[d] != indices[d] for d in unions)]:
                        del found[other]
            if kind != "reset":
                alive[indices] = item
        kept = set()
        for position, indices in enumerate(sorted(alive)):
            item = alive[indices]
            self.nodes[self.value_node(item)].setdefault("semantic_index", []).append(position)
            kept.add(item)
        for kind, _, item in self.placements:
            if kind in ("value", "whole") and item not in kept and not self.nodes[item].get("excess"):
                self.nodes[item]["overridden"] = True
        if node is not None:
            self.mark_replaced_lists(node, {item for found in alive_lists.values() for item in found}, lists_placed)
            self.mark_dropped_inside(node)
            self.nodes[node]["semantic_count"] = len(alive)
        # the length an array of unknown size gets (C17 6.7.9p22): one past the largest index initialized
        if shape is not None and shape[0] == "array":
            elements = ast["elements"]
            if elements and elements[0]["type"] == "StringLiteral" and self.is_char_array(shape, elements[0]):
                self.completed = _string_length(elements[0]["parts"])
            else:
                indices = [path[0][0] for kind, path, _ in self.placements if kind != "designated" and path]
                self.completed = max(indices) + 1 if indices else 0
        self.placements = None

    def mark_replaced_lists(self, node, standing, lists_placed):
        """(audit9 D8) The item holding a brace list that a later item replaced is dropped as a whole
        (``overridden``): Clang's InitListChecker replaces the earlier InitListExpr of that subobject
        (updateInit), so nothing of it is in the semantic form."""
        holder = {}
        pending = [node]
        while pending:
            for item in self.list_items.get(pending.pop(), ()):
                holder[self.value_node(item)] = item
                pending.append(self.value_node(item))
        for found in lists_placed:
            if found not in standing and found in holder and not self.nodes[holder[found]].get("excess"):
                self.nodes[holder[found]]["overridden"] = True

    def mark_dropped_inside(self, node):
        """(audit9 D8) Every item inside a dropped item (an excess one: ``excess``; an overridden one:
        ``overridden``) is dropped too: none of it is in Clang's semantic form."""
        pending = [(node, None)]
        while pending:
            current, dropped = pending.pop()
            for item in self.list_items.get(current, ()):
                if dropped is not None and not self.nodes[item].get("excess"):
                    self.nodes[item][dropped] = True
                inner = dropped or next((k for k in ("excess", "overridden") if self.nodes[item].get(k)), None)
                pending.append((self.value_node(item), inner))

    def member(self, frame):
        shape, index = frame
        if shape[0] in ("array", "vector"):
            return self.shape(shape[2], shape[3])
        member_ct, member_dims = shape[1][index]
        return self.shape(member_ct, member_dims)

    @staticmethod
    def frame_length(shape):
        if shape[0] == "vector":
            return shape[1]
        if shape[0] == "array":
            if shape[1] == "?":
                raise _UnknownShape()
            return float("inf") if shape[1] is None else shape[1]
        return len(shape[1])

    def consumed(self, stack):
        """The current subobject is done: next one (a union holds one member)."""
        frame = stack[-1]
        frame[1] = len(frame[0][1]) if frame[0][0] == "union" else frame[1] + 1

    def advance(self, stack):
        """Pop finished subaggregates; False when the whole object is full."""
        while True:
            shape, index = stack[-1]
            if index < self.frame_length(shape):
                return True
            if len(stack) == 1:
                return False
            stack.pop()
            self.consumed(stack)

    def walk_list(self, ast, shape, base):
        """One brace-enclosed list initializing an object of ``shape`` at the path ``base``."""
        node = self.list_node_of.get(id(ast))
        items = self.list_items.get(node, [])
        elements = ast["elements"]
        if shape is None:
            raise _UnknownShape()
        self.placements.append(("reset", base, node))
        if shape[0] == "scalar":
            self.scalar_lists.add(id(ast))
        if shape[0] == "scalar" or (elements and elements[0]["type"] == "StringLiteral"
                                    and self.is_char_array(shape, elements[0])):
            self.walk_braced_value(elements, items, shape, base)
            self.placements.append(("list", base, node))
            return
        self.placements.append(("list", base, node))
        self.walk_aggregate_list(ast, shape, base, node, items, elements)

    def walk_braced_value(self, elements, items, shape, base):
        """The braces around a scalar's value or a char array's string: the first item initializes, the rest is
        excess."""
        # `int x = {f(), g()}` / `char s[4] = {"abc", …}`: the first one initializes, the rest is dropped
        for position, (element, item) in enumerate(zip(elements, items)):
            if position == 0:
                if element["type"] == "InitializerList":
                    if shape[0] == "scalar":
                        self.init_extension(element, "too many braces around scalar initializer")
                    self.walk_list(element, shape, base)
                else:
                    if shape[0] != "scalar":
                        self.check_string_length(element, shape)
                    self.placements.append(("value" if shape[0] == "scalar" else "whole", base, item))
            else:
                if position == 1:
                    self.init_extension(element, "excess elements in " + (
                        "scalar" if shape[0] == "scalar" else "char array") + " initializer")
                self.mark_excess(element, item)

    def mark_excess(self, element, item):
        """An element that initializes nothing: Clang's InitListChecker stops at it and never examines it or what
        follows in the list, nor what is inside it (audit9 D11): the checks queued for them are dropped."""
        self.nodes[item]["excess"] = True
        stack = [element]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                self.excess_ids.add(id(x))
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                stack.extend(v for v in x if isinstance(v, (dict, list)))

    def run_init_checks(self, init, ct, dims, start=0):
        """The checks of one brace-enclosed initializer, in the order InitListChecker makes them: the queued ones
        (designators, conversions: flush_init_checks) and those of the walk (check_initializer: excess elements,
        too many braces — errors with -pedantic-errors) follow the elements of the list, i.e. their places."""
        walked = self.hold(self.check_initializer, init, ct, dims)
        queued = self.hold(self.flush_init_checks, start)
        self.excess_ids.clear()
        # (InitListChecker runs once the whole initializer is parsed: its errors are about the whole list — an
        # undeclared identifier after an excess element comes first; audit9 Q)
        self.release(sorted(((at, message, init) for at, message, *_ in queued + walked), key=lambda held: held[0]))

    def walk_aggregate_list(self, ast, shape, base, node, items, elements):
        """The items of a brace list initializing an aggregate (or a vector), placed in order."""
        if shape[0] == "vector" and elements and elements[0]["type"] not in ("InitializerList",
                                                                              "DesignatedInitializer"):
            whole = self.ctype.get(self.value_node(items[0])) if items else None
            if whole is not None and self.same_aggregate(whole, shape):
                # (CheckVectorType: a vector expression first initializes the whole vector; the rest is excess)
                self.placements.append(("whole", base, items[0]))
                for position, (element, item) in enumerate(zip(elements[1:], items[1:])):
                    if position == 0:
                        self.init_extension(element, "excess elements in vector initializer")
                    self.mark_excess(element, item)
                return
        stack = [[shape, 0]]
        full = False
        absorbs = False
        for element, item in zip(elements, items):
            if full:
                self.mark_excess(element, item)     # (the list was full at an element: Clang looks at no more)
                continue
            if element["type"] == "DesignatedInitializer":
                self.placements.append(("designated", base, item))
                stacks = self.designate(shape, element["designators"])
                if not stacks:
                    raise _UnknownShape()
                for designated in stacks:        # a GNU range: one subobject per index, in order
                    self.place(designated, self.member(designated[-1]), element["value"], item, base)
                stack = stacks[-1]               # the next item follows the last subobject designated
                # (a designator list that ends in an index and is not the first designator: "the remaining
                # elements within this array subobject" are checked, and a string literal that follows is the
                # string initializer of that array — audit9 O)
                absorbs = len(element["designators"]) > 1 and element["designators"][-1]["type"] != "FieldDesignator"
                continue
            if absorbs and element["type"] == "StringLiteral":
                absorbs = False
                if self.absorb_string(stack, element, item, base):
                    continue
            absorbs = False
            if not self.advance(stack):
                if not any(self.nodes[i].get("excess") for i in items):
                    self.init_extension(element, f"excess elements in {shape[0]} initializer")
                self.mark_excess(element, item)
                full = True
                continue
            self.place(stack, self.member(stack[-1]), element, item, base)

    def absorb_string(self, stack, element, item, base):
        """A string literal right after an array designator (CheckArrayType's string check on "the remaining
        elements within this array subobject"): the string initializes the array — the slot after the one
        designated, when there is one — and the array is complete.  False: not a string for that array."""
        shape, index = stack[-1]
        if shape[0] != "array" or not self.is_char_array(shape, element):
            return False
        self.check_string_length(element, shape)
        if isinstance(shape[1], int):
            if index < shape[1]:
                self.placements.append(("whole", self.path_of(base, stack), item))
            stack[-1][1] = shape[1]
        else:
            self.consumed(stack)
        return True

    @staticmethod
    def path_of(base, stack):
        return base + tuple((frame[1], frame[0][0] == "union") for frame in stack)

    def place(self, stack, target, element, item, base):
        """``element`` initializes the subobject ``target`` (the current member of ``stack[-1]``)."""
        if target is None:
            raise _UnknownShape()
        if stack[-1][0][0] == "struct" and target[0] == "array" and target[1] is None:
            self.check_flexible_init(element, base == () and len(stack) == 1)
        kind = element["type"]
        path = self.path_of(base, stack)
        if kind == "InitializerList":
            self.walk_list(element, target, path)
            self.consumed(stack)
            return
        if kind == "StringLiteral" and self.is_char_array(target, element):
            self.check_string_length(element, target)
            self.placements.append(("whole", path, item))
            self.consumed(stack)
            return
        if target[0] != "scalar":
            whole = self.ctype.get(self.value_node(item))
            if whole is not None and self.same_aggregate(whole, target):
                self.placements.append(("whole", path, item))     # an expression of the subaggregate's type
                self.consumed(stack)
                return
            # brace elision: the expression initializes the first scalar inside, the rest follows
            while target[0] != "scalar" and not (kind == "StringLiteral" and self.is_char_array(target, element)):
                if self.frame_length(target) <= 0:
                    # (InitListChecker::CheckImplicitInitList.  Without it the elements of an array without length are
                    # skipped for ever: `int x[][0] = { 1 };`)
                    if self.frame_length(target) == 0:
                        self.about(element)
                        self.type_reject(self.written_start(element), "initializer for aggregate with no elements "
                                                                      "requires explicit braces")
                    raise _UnknownShape()
                stack.append([target, 0])
                if not self.advance(stack):
                    raise _UnknownShape()        # an empty aggregate (`struct {}`) in an elided list
                target = self.member(stack[-1])
                if target is None:
                    raise _UnknownShape()
            path = self.path_of(base, stack)
        self.placements.append(("value" if target[0] == "scalar" else "whole", path, item))
        frame = stack[-1]
        if target[0] == "scalar" and frame[0][0] in _STRUCTS and len(frame[0]) > 3 and self.diag_pragmas \
                and frame[1] < len(frame[0][3]) and frame[0][3][frame[1]] in self.bitfield_vars:
            # (InitListChecker's CheckBitFieldInitialization: -Wbitfield-constant-conversion; audit9 X VW)
            self.pending_init.append(("bitfield", element, frame[0][3][frame[1]]))
        self.consumed(stack)

    def value_node(self, item):
        """The expression node an initializer item stands for (a designated item: its value)."""
        return self.designated_value.get(item, item)

    def same_aggregate(self, ct, target):
        resolved = self.resolve(ct)
        if resolved is not None and not resolved[1] and target[0] == "vector":
            return self.shape(resolved, []) == target     # (CheckVectorType: a vector expression, whole)
        if resolved is None or resolved[1] or target[0] not in _STRUCTS:
            return False
        return self.shape(resolved, []) == target

    def designate(self, shape, designators):
        """The frame stacks of a designation (``.a.b[2]``) from the list's object — one per subobject (a GNU
        range ``[a ... b]`` designates several) — or None if it cannot be followed."""
        stacks = [([], shape)]
        for designator in designators:
            following = []
            for stack, current in stacks:
                if current is None:
                    return None
                if designator["type"] == "FieldDesignator":
                    if current[0] not in _STRUCTS:
                        return None
                    found = self.member_path(current, designator["name"])
                    if found is None:
                        return None
                    frames, current = [list(f) for f in stack], current
                    for index in found:         # through anonymous members down to the named one
                        frames.append([current, index])
                        current = self.member(frames[-1])
                    following.append((frames, current))
                    continue
                if current[0] != "array":
                    return None
                first = self.constant(designator["index"])
                last = self.constant(designator["last"]) if designator.get("last") is not None else first
                if not isinstance(first, int) or not isinstance(last, int) or last < first:
                    return None
                for index in range(first, last + 1):
                    frames = [list(f) for f in stack] + [[current, index]]
                    following.append((frames, self.member(frames[-1]) if index < self.frame_length(current)
                                      else None))
            stacks = following
        return [stack for stack, _ in stacks]

    def member_path(self, shape, name, depth=0):
        """Member indices from a struct / union shape to the member ``name`` (through anonymous members)."""
        names = self.member_names(shape)
        if name in names:
            return [names.index(name)]
        if depth > 20:
            return None
        for index, member in enumerate(names):
            if member is None:
                inner = self.member([shape, index])
                if inner is not None and inner[0] in _STRUCTS:
                    rest = self.member_path(inner, name, depth + 1)
                    if rest is not None:
                        return [index] + rest
        return None

    @staticmethod
    def member_names(shape):
        return shape[2]

    # -- statements (pass 1: nodes) --------------------------------------------
    def block(self, compound, depth, src=None):
        node = self.add(M.BLOCK, src if src is not None else compound, self.num(), depth=depth)
        saved = self.depth
        self.depth = depth
        protected = len(self.fn.protected) if self.fn is not None else 0
        if src is not None and self.fn is not None:
            self.fn.protected.append(("statement expression", id(src)))
        self.push(compound=True)
        index = 0
        for item in compound["items"]:
            for child, role in self.statement(item):
                self.item_edge(node, child, role, index)
                index += 1
        # (kept for the evaluator: a statement expression's statements are evaluated with their names, §12.18-1)
        self.saved_scopes[id(compound)] = (self.scopes[-1], self.tags[-1])
        if self.diag_pragmas and self.check_on:
            self.scope_exit_warnings(self.scopes[-1], compound, labels=self.fn if depth == 1 and src is None
                                     and self.fn is not None else None)
        self.pop()
        self.depth = saved
        if self.fn is not None:
            del self.fn.protected[protected:]
        return node

    def cond(self, node, expression, role="cond", index=0):
        self.push_ctx()
        child = self.expr(expression)
        self.pop_ctx(node)
        self.ast(node, child, role, index)
        return child

    def item_edge(self, node, child, role, index, kind=None):
        """The ast edge to a statement of ``node``; a block-scope declaration (``kind``, by default the edge's
        role, is "decl") of a function or a tag declared elsewhere has its own place on the edge."""
        self.ast(node, child, role, index)
        pending = self.block_decls.get(child) if (kind or role) == "decl" else None
        if pending:
            place, params, *children = pending.pop(0)
            self.edges[-1][2]["decl_place"] = place
            self.edges[-1][2]["param_places"] = params
            if children and children[0]:
                self.edges[-1][2]["decl_children"] = children[0]

    def sub(self, node, statement, role, index):
        for child, kind in self.statement(statement):
            self.item_edge(node, child, role, index, kind)

    def controlled(self, node, statement, role, index):
        """The body of a selection or iteration statement: a block of its own (C17 6.8.4p3, 6.8.5p5; Clang's
        ParseScope InnerScope), whose names and tags — `if (1) int x;`, `if (1) p = sizeof(struct s { int a; });` —
        end with it.  No node stands for the scope (Clang's AST has none): spec 12.22.17 D2."""
        if statement["type"] in _CONTROL_STATEMENTS:        # (statement() opens its scope)
            self.sub(node, statement, role, index)
            return
        with self.statement_scope(statement):
            self.sub(node, statement, role, index)

    @contextmanager
    def statement_scope(self, s):
        """A block without braces: ``s`` is a selection or iteration statement, or the body of one.  (The scope is
        made only where something is declared in it: an `else if` chain of thousands of links stays flat.)"""
        if not self.declares_itself(s):
            yield
            return
        protected = len(self.fn.protected)
        self.push()
        yield
        # (kept for the evaluator, as a block's: a statement expression's `if (1) int x = 1;`)
        self.saved_scopes[id(s)] = (self.scopes[-1], self.tags[-1])
        if self.diag_pragmas and self.check_on:
            self.scope_exit_warnings(self.scopes[-1], s)
        self.pop()
        del self.fn.protected[protected:]

    @staticmethod
    def declares_itself(s):
        """A name or a tag may be declared in ``s`` outside the blocks (and the bodies of the control statements)
        it contains, which have their own scopes."""
        while s["type"] in ("LabeledStatement", "CaseStatement"):
            if s.get("test") is not None and names_a_tag([s["test"], s.get("last")]):
                return True
            s = s["body"]
        kind = s["type"]
        if kind in ("Declaration", "ForStatement"):
            return True
        if kind == "CompoundStatement":
            return False
        return names_a_tag([value for key, value in s.items() if key not in ("body", "consequent", "alternate")]
                           if kind in _CONTROL_STATEMENTS else s)

    def static_assert(self, s):
        """``_Static_assert(cond, "message")`` → Ope(StaticAssert) with the condition and the message."""
        saved = self.owner
        if self.owner is None:
            self.owner = (self.placed(s)[0], "_Static_assert")
        node = self.ope(s, "StaticAssert", "_Static_assert")
        self.ast(node, self.expr(s["test"]), "cond", 0)
        # (after the condition is built: a statement expression in it is folded with its own names, audit9 N)
        self.nodes[node]["value"] = self.evaluator.fold_condition(s["test"])
        self.check_static_assert(s, self.nodes[node]["value"])
        if s["message"] is not None:            # (`_Static_assert(cond)`: C23, a GNU-mode extension)
            self.ast(node, self.expr(s["message"]), "message", 1)
        self.owner = saved
        return node

    def statement(self, s):
        if s["type"] in _CONTROL_STATEMENTS:
            # (a block of its own: a tag or an enumerator its condition declares ends with it, spec 12.22.17 D2)
            with self.statement_scope(s):
                return self.one_statement(s)
        return self.one_statement(s)

    def one_statement(self, s):
        kind = s["type"]
        fn = self.fn
        if kind == "CompoundStatement":
            return [(self.block(s, self.depth + 1), "item")]
        if kind == "Declaration":
            nodes = self.declaration(s)
            fn.stmt_map[id(s)] = [n for n in nodes if n in fn.locals]
            return [(n, "decl") for n in nodes]
        if kind == "StaticAssertion":
            return [(self.static_assert(s), "decl")]
        if kind == "LocalLabelDeclaration":
            # GNU `__label__ a, b;`: a Label per name (Clang's LabelDecl, at the name), no cfg node
            fn.stmt_map[id(s)] = []
            nodes = []
            for item in s["labels"]:
                offset = int(item["key"].rsplit("@", 1)[1])
                nodes.append(self.add(M.LABEL, None, self.num(), loc=self.where(
                    self.loc_at(offset, offset + len(item["name"]))), name=item["name"], local=True,
                    declaration=True, declared_at=self.label_declared_at(item["key"])))
            return [(n, "decl") for n in nodes]
        if kind == "ExpressionStatement":
            if s.get("error") is not None:
                node = self.error_node(self.unit.errors[s["error"]], s)
                fn.stmt_map[id(s)] = node
                return [(node, "item")]
            if s["expression"] is None:
                fn.stmt_map[id(s)] = None
                return []
            root = self.stmt_expr(s["expression"])
            fn.stmt_map[id(s)] = root
            self.about(s["expression"])
            self.check_value_complete(s["expression"])
            return [(root, "item")]
        if kind == "IfStatement":
            node = self.add(M.SEL, s, self.num(), type="if")
            fn.complexity += 1
            self.cond(node, s["test"])
            # (after the condition is built: a statement expression in it is evaluated with its own names)
            fn.known[node] = self.known_condition(s["test"])
            self.check_condition_types(s, s["test"])
            self.controlled(node, s["consequent"], "then", 1)
            if s["alternate"] is not None:
                self.controlled(node, s["alternate"], "else", 2)
        elif kind == "SwitchStatement":
            node = self.add(M.SEL, s, self.num(), type="switch")
            found, _ = self.evaluator.fold(s["test"])
            if isinstance(found, Int):
                fn.switch_value[node] = found.value
            self.cond(node, s["test"])
            self.check_condition_types(s, s["test"], switch=True)
            self.switch_cases.append([])
            self.switch_protected.append(tuple(fn.protected))
            self.controlled(node, s["body"], "body", 1)
            self.switch_protected.pop()
            self.check_switch(self.switch_cases.pop(), s)
        elif kind == "CaseStatement":
            node = self.add(M.SEL, s, self.num(), type="case" if s["test"] is not None else "default")
            if self.switch_protected:
                # (Clang's JumpScopeChecker: a case label inside the scope of a variably modified declaration)
                fn.label_context[("case", id(s))] = tuple(fn.protected)
                fn.jumps.append((s, ("case", id(s)), self.switch_protected[-1],
                                 "cannot jump from switch statement to this case label"))
            if s["test"] is not None:
                fn.complexity += 1
                self.cond(node, s["test"], "value", 0)
                self.release(self.hold(self.check_ice, s["test"], "case"), s["test"])     # (after its own checks)
                self.nodes[node]["value"] = self.folded(s["test"])
                self.check_value_known(s["test"], self.nodes[node]["value"], "case label")
            if s.get("last") is not None:     # GNU `case a ... b:` is one case (one CaseStmt in Clang)
                self.cond(node, s["last"], "value", 0)
                self.release(self.hold(self.check_ice, s["last"], "case"), s["last"])
                self.nodes[node]["range"] = True
                self.nodes[node]["last_value"] = self.folded(s["last"])
                self.check_value_known(s["last"], self.nodes[node]["last_value"], "case label")
            if s["test"] is not None and self.switch_cases:
                self.switch_cases[-1].append((self.folded_case_value(s["test"], self.nodes[node]["value"]),
                                              self.nodes[node].get("last_value")
                                              if s.get("last") is not None else None, self.start_of(s["test"]),
                                              s["test"]))
            self.sub(node, s["body"], "body", 1)
        elif kind == "WhileStatement":
            node = self.add(M.LOOP, s, self.num(), type="while")
            fn.complexity += 1
            self.cond(node, s["test"])
            fn.known[node] = self.known_condition(s["test"])
            self.check_condition_types(s, s["test"])
            self.controlled(node, s["body"], "body", 1)
        elif kind == "DoWhileStatement":
            node = self.add(M.LOOP, s, self.num(), type="do")
            fn.complexity += 1
            self.controlled(node, s["body"], "body", 0)
            self.cond(node, s["test"], "cond", 1)
            fn.known[node] = self.known_condition(s["test"])
            self.check_condition_types(s, s["test"])
        elif kind == "ForStatement":
            node = self.add(M.LOOP, s, self.num(), type="for")
            fn.complexity += 1
            init = s["init"]
            if init is not None:
                if init["type"] == "Declaration":
                    nodes = self.declaration(init)
                    fn.stmt_map[id(init)] = [n for n in nodes if n in fn.locals]
                    for child in nodes:
                        self.ast(node, child, "init", 0)
                elif init["type"] == "StaticAssertion":     # `for (_Static_assert(…); …)`: no cfg node
                    fn.stmt_map[id(init)] = []
                    self.ast(node, self.static_assert(init), "init", 0)
                else:
                    root = self.stmt_expr(init)
                    fn.stmt_map[id(init)] = root
                    self.ast(node, root, "init", 0)
            if s["test"] is not None:
                self.cond(node, s["test"], "cond", 1)
                fn.known[node] = self.known_condition(s["test"], own=0)
                self.check_condition_types(s, s["test"])
            if s["update"] is not None:
                root = self.stmt_expr(s["update"])
                fn.stmt_map[id(s["update"])] = root
                self.ast(node, root, "update", 2)
            self.controlled(node, s["body"], "body", 3)
        elif kind == "ReturnStatement":
            node = self.add(M.JUMP, s, self.num(), type="return", label="")
            value = None
            if s["expression"] is not None:
                value = self.cond(node, s["expression"], "value", 0)
                self.flow_return(value, self.site(node))
            self.check_return(s, value)
            function_ft = self.var_ft.get(fn.node)
            if function_ft is not None and function_ft[0] == "f":
                self.check_return_types(s, function_ft[1])
        elif kind in ("BreakStatement", "ContinueStatement"):
            node = self.add(M.JUMP, s, self.num(), type="break" if kind == "BreakStatement" else "continue",
                            label="")
        elif kind == "GotoStatement":
            node = self.add(M.JUMP, s, self.num(), type="goto", label=s["label"])
            fn.jumps.append((s, s.get("key", s["label"]), tuple(fn.protected),
                             "cannot jump from this goto statement to its label"))
        elif kind == "GNUComputedGoto":
            node = self.add(M.JUMP, s, self.num(), type="goto", label="*")
            self.cond(node, s["target"], "value", 0)
            if self.check_on and not self.names_unresolved(s["target"]):       # (Sema::ActOnIndirectGotoStmt, at the `*`; audit9 Zc)
                self.about(s["target"], written=True)
                self.check_conversion(("p", ("b", "void", frozenset({"const"})), frozenset()), s["target"],
                                      self.token_after(self.start_of(s) + len("goto"), "*"), "pass")
            fn.computed.append(node)
            fn.indirect.append((s, tuple(fn.protected)))
        elif kind == "GNUAsmStatement":
            node = self.asm_statement(s)
            fn.label_uses.update(s.get("label_keys") or s.get("labels") or ())
        elif kind == "LabeledStatement":
            key = s.get("key", s["label"])
            fn.label_stmts[key] = s
            # a local label's statement and its `__label__` declaration are one label (Clang: the LabelStmt's
            # LabelDecl is the one the declaration made): both nodes carry the same ``key``
            node = self.add(M.LABEL, s, self.num(), name=s["label"],
                            **({"local": True, "declared_at": self.label_declared_at(s["key"])} if "key" in s else {}))
            fn.labels[key] = node
            fn.label_context[key] = tuple(fn.protected)
            body, groups = s["body"], []
            begin = self.start_of(body) if self.attribute_offsets and not (
                body["type"] == "Declaration" and body.get("declarators")) else None      # (else with its declarators)
            if begin is not None:
                groups = self.group_offsets(self.leading_attributes(begin), begin)
            self.check_attribute_parse(groups)
            self.sub(node, body, "body", 0)
            if groups:                      # (ParseLabeledStatement: the label's, once the statement is read)
                whole = self.keep({"type": "LabelAttributes"}, begin, (self.end_of(body) or begin) + 1)
                self.check_attribute_sema(groups, "label", None, declarator=whole)
        else:
            self.fail(s, f"unknown statement node {kind}")
        fn.stmt_map[id(s)] = node
        return [(node, "item")]

    @staticmethod
    def asm_attributes(s):
        """The attributes of an Asm node: what is written, as strings (the template, the operand heads
        ``[name] "constraint"``, the clobbers); the operand expressions are its ast children."""
        def literal(node):
            return " ".join(node["parts"])

        def head(operand):
            return (f"[{operand['name']}] " if operand.get("name") else "") + literal(operand["constraint"])
        return {"keyword": s["keyword"], "qualifiers": list(s.get("qualifiers", ())), "basic": s.get("basic", True),
                "template": literal(s["template"]), "outputs": [head(o) for o in s.get("outputs", ())],
                "inputs": [head(o) for o in s.get("inputs", ())],
                "clobbers": [literal(c) for c in s.get("clobbers", ())], "labels": list(s.get("labels") or ())}

    def asm_statement(self, s):
        """GNU ``asm`` statement → Asm(type=statement) -output/input-> operand expressions (Clang's GCCAsmStmt:
        its children are the output then the input expressions).  An output is written (``+`` in its constraint:
        read and written), an input is read; a goto label is a cfg edge (spec §12.1)."""
        fn = self.fn
        node = self.add(M.ASM, s, self.num(), type="statement", **self.asm_attributes(s))
        self.push_ctx()
        index = 0
        for operand in s["outputs"]:
            from orionparser.languages.c.pipeline import _constraint_text
            constraint = _constraint_text(operand["constraint"])      # escapes decoded: `"+r"` is `+r`
            # GCC: `=` (written) or `+` (read and written) is the first character of an output constraint and holds
            # for every alternative (`"+r,m"`); `&` (early clobber) and the letters do not change the access
            child = self.expr(operand["expression"], "readwrite" if constraint.startswith("+") else "write")
            # what the asm stores is not known: an output that is a pointer container gets an unknown value
            self.flow_write(child, frozenset({("x", M.WHY_ASM_OUTPUT)}), self.site(node))
            self.ast(node, child, "output", index)
            index += 1
        for operand in s["inputs"]:
            self.ast(node, self.expr(operand["expression"]), "input", index)
            index += 1
        self.check_asm(s)
        self.pop_ctx(node)
        if s.get("labels"):
            # (no branch point of `complexity`: §6.2 counts if / case / for / while / do / ?: / && / ||, the
            # statements Clang's AST has for them; an asm goto, like a goto, only has its cfg edges)
            for key in s.get("label_keys") or s["labels"]:
                fn.jumps.append((s, key, tuple(fn.protected),
                                 "cannot jump from this asm goto statement to one of its possible targets"))
        return node

    def file_scope_asm(self, s):
        """File-scope ``asm("…");`` (Clang's FileScopeAsmDecl) → Asm(type=file)."""
        saved = self.owner
        self.owner = (self.placed(s)[0], "asm")
        node = self.add(M.ASM, s, self.num(), type="file", **self.asm_attributes(s))
        self.owner = saved
        return node

    # -- functions ------------------------------------------------------------
    def error_node(self, error, src=None):
        """The Error node of one ``unit.errors`` entry (spec §13): ``src`` is the placeholder statement."""
        unit = self.unit
        self.error_done.add(error.index)
        if error.stage == "preprocess":
            original = unit.original(error.file)
            text = original.line(error.line) if original is not None else None
            text = text if text is not None else ""
            loc = (error.file, error.line, error.col, error.end_line, False, [],
                   self.variants(error.file, error.line), self.clip(text.strip()), self.clip(text.strip()), True)
            lines = [(original.line(n) if original is not None else None) or ""
                     for n in range(error.line, error.end_line + 1)]
            end_col = len(lines[-1].rstrip()) + 1
            spelling = "\n".join(lines) if len(lines) > 1 else text
        else:
            if src is None:
                src = {"type": "Error"}
                self.positions[id(src)] = (error.start, max(error.end, error.start + 1))
                self.error_keep.append(src)
            loc = self.loc(src) or self.here        # (not counted in location_fallbacks: an Error is no node of the program)
            # the last token of the range: its column and its length give the end column
            index = bisect_right(self.tok_offsets, max(error.start, error.end - 1)) - 1
            offset = self.tok_offsets[index] if index >= 0 else error.start
            width = len(self.unit._tokens.get(offset) or " ")
            last = self.loc_at(offset, offset + width)
            if offset >= error.start and last is not None and last[0] == loc[0] and last[1] == loc[3]:
                end_col = last[2] + width
            else:               # no token of the range was kept (a dropped lexical error): the range's own length
                end_col = loc[2] + max(error.end - error.start, 1)
            original = unit.original(loc[0])
            if error.stage == "lex" and error.message.startswith("unexpected character") and not loc[5]:
                end_col = loc[2] + 1         # one character of the file's own text, whatever tokens stand next to it
            elif loc[5] or (last is not None and last[5]):
                # tokens of a macro expansion carry the place of the invocation: the range ends at the line's end
                tail = original.line(loc[3]) if original is not None else None
                end_col = max(end_col, len(tail.rstrip()) + 1) if tail is not None else end_col
            spelling = "\n".join(original.line(n) or "" for n in range(loc[1], loc[3] + 1)) \
                if original is not None else loc[7]
        owner = self.owner
        # an Error has an ID of its own (``path::function@error#k``) so that it takes no number of the function's
        # ordinary nodes: without the Error nodes the IDs are those of the strict analysis (spec §13.2)
        idspec = ("x", owner[0], f"{owner[1]}@error") if owner is not None else ("x", loc[0], "@error")
        node = self.add(M.ERROR, None, idspec, loc=loc, stage=error.stage, granularity=error.granularity,
                        message=error.message, end_col=end_col, spelling=spelling,
                        function=owner[1] if owner is not None else None,
                        assumed_type=bool(error.assumed_type))
        self.error_nodes.append(node)
        return node

    def function(self, definition, index):
        body_span = self.positions.get(id(definition["body"]))
        span = self.positions.get(id(definition))
        saved_decl = self.cur_decl
        self.cur_decl = (span[0], body_span[0]) if span and body_span else definition
        saved_definition, self.cur_definition = self.cur_definition, definition
        try:
            return self.function_body(definition, index)
        finally:
            self.cur_decl = saved_decl
            self.cur_definition = saved_definition
            self.param_scope = None

    def function_body(self, definition, index):
        if definition.get("parameterDeclarations"):     # (the attributes after its identifier list are read first)
            self.acting_on(None, self.check_attribute_parse, self.definition_attribute_groups(definition))
        self.check_knr_declarations(definition)          # (old-style: acted on before the function's declarator)
        info = self.specs(definition["specifiers"], declarator=definition["declarator"], hold_type=True)
        name, chain = self.chain(definition["declarator"])
        node = self.declare_func(name, info, chain, definition, None)
        func_held, self.func_held = self.func_held, None
        data = self.nodes[node]
        if definition.get("errors"):
            data["partial"] = True
        loc = self.placed(definition)
        _set_loc(data, loc)
        data["is_definition"] = True
        data["decls"][-1]["is_definition"] = True
        if any(p["type"] == "Identifier" for p in chain[0]["parameters"]):
            # an old-style definition after a prototype has the prototype's type (the composite type, C17 6.2.7)
            earlier = [d["type"] for d in data["decls"][:-1] if not d["type"].endswith("()")]
            if earlier:
                data["decls"][-1]["type"] = earlier[-1]
        if "static" in info["storage"]:
            data["storage"] = "static"
        elif data["storage"] != "static":
            data["storage"] = "extern" if "extern" in info["storage"] else ""
        data["inline"] = data["inline"] or "inline" in info["funcspecs"]
        data["doc"] = self.unit.doc_before(loc[0], loc[1])
        base = info["base"]
        self.ctype[node] = (base[0], self.derivs(chain) + base[1])
        self.flow_sig(node, chain, self.ctype[node])
        data["type"] = self.render(info["words"], chain)
        data["ret_type"] = self.render(info["words"], chain[1:])
        for created in info["created"]:
            self.ast(self.file_node(self.main), created, "decl", index)
        fn = _Fn(node, name, loc[0])
        fn.edge_start = len(self.edges)     # (the function's ast / ref edges come after: the dataflow reads them)
        self.fn = fn
        self.owner = (loc[0], name)
        self.depth = 0
        entry_loc = (loc[0], loc[1], loc[2], loc[1], loc[4], loc[5], loc[6], "entry", None, False)
        exit_loc = (loc[0], loc[3], 0, loc[3], loc[4], [], self.variants(loc[0], loc[3]), "exit", None, False)
        fn.entry = self.add(M.ENTRY, None, ("s", loc[0], f"{name}#entry"), loc=entry_loc)
        fn.exit = self.add(M.EXIT, None, ("s", loc[0], f"{name}#exit"), loc=exit_loc)
        function = chain[0]
        parameters = function["parameters"]
        self.push()
        self.param_scope = len(self.scopes) - 1
        declared = {}
        knr_marks = {}
        knr_place = {}
        for declaration in definition.get("parameterDeclarations") or ():
            pinfo = self.specs(declaration["specifiers"], declarator=next(
                (item["declarator"] for item in declaration["declarators"][:1]), None))
            for item_index, item in enumerate(declaration["declarators"]):
                pname, pchain = self.chain(item["declarator"])
                declared[pname] = (pinfo, pchain, item)
                knr_place[pname] = (declaration, item_index)
                knr_marks[pname] = self.knr_parameter_noreturn(definition, declaration, item_index)[0]
        position = 0
        for param in parameters:
            if param["type"] == "Ellipsis":
                data["variadic"] = True
                continue
            if param["type"] == "Identifier":
                pinfo, pchain, src = declared.get(param["name"], (None, [], param))
                if pinfo is None:
                    pinfo = {"storage": [], "quals": [], "funcspecs": [], "base": ("int", ()), "words": "int",
                             "created": []}
                pname = param["name"]
            else:
                if param["declarator"] is None and len(parameters) == 1 and self.is_void(param):
                    continue                    # `f(void)`
                pinfo = self.specs(param["specifiers"], hold_type=True)
                pname, pchain = self.chain(param["declarator"]) if param["declarator"] is not None else (None, [])
                self.forget_types(pchain, parameters)
                src = param
            pderivs = self.derivs(pchain)
            # A parameter of array / function type is adjusted to a pointer.
            adjusted = ((PTR,) + pderivs[1:]) if pderivs[:1] == (ARR,) else ((PTR,) + pderivs) if pderivs[:1] == (
                FUN,) else pderivs
            ct = (pinfo["base"][0], adjusted + pinfo["base"][1])
            if pname is None:
                # an unnamed parameter (C23; Clang 18 accepts it in a C17 definition): a Var without a name where
                # the name would stand (Clang's ParmVarDecl loc), not in scope
                ploc = self.where(self.parameter_name_loc(param))
            else:
                ploc = self.where(self.declarator_loc(src, src if src["type"] == "Identifier" else src["declarator"]))
            var = self.add(M.VAR, None, self.num(), loc=ploc, name=pname, type=self.render(pinfo["words"], pchain),
                           role="param", storage="register" if "register" in pinfo["storage"] else "",
                           qualifiers=pinfo["quals"], pointer_depth=pderivs.count(PTR), array_dims=self.dims(pchain),
                           bit_width=None, scope=name)
            self.ctype[var] = ct
            pmarks = knr_marks.get(pname) if param["type"] == "Identifier" else self.parameter_noreturn(param)[0]
            saved_param, self.cur_param = self.cur_param, param if param.get("type") == "Parameter" else None
            saved_place = self.cur_decl, self.cur_item, self.cur_following
            if pname in knr_place and param["type"] == "Identifier":
                # (the attributes that apply are those of its old-style declaration, not the function's)
                self.cur_decl, at = knr_place[pname]
                items = self.cur_decl["declarators"]
                self.cur_item = items[at]
                self.cur_following = items[at + 1] if at + 1 < len(items) else None
            try:
                self.var_ft[var] = self.adjust_parameter(self.declaration_ft(pinfo, pchain, marks=pmarks),
                                                         keep_quals=True)
                if self.cur_decl is not saved_place[0] and not pchain and any(
                        f[1] in _VECTOR_KINDS for f in self.attributes_around(self.cur_decl)):
                    self.hold(self.var_layout_attrs, var, pinfo, src, self.cur_following)   # (its errors: check_knr_parameter)
            finally:
                self.cur_param = saved_param
                self.cur_decl, self.cur_item, self.cur_following = saved_place
            func_held[1].extend(self.hold(self.acting_on, self.name_offset(definition["declarator"]),
                                          self.check_definition_parameter, var, param, src, pname))
            if self.diag_pragmas and pname is not None:
                self.param_offsets[var] = self.start_of(src) if src["type"] == "Identifier" else \
                    self.name_offset(src["declarator"])
                try:
                    following = parameters[position + 1] if position + 1 < len(parameters) else None
                    limit = self.start_of(following) if following is not None else self.start_of(definition["body"])
                    from_text = self.attributes_of(self.group_offsets(self.leading_attributes(self.start_of(src)),
                                                                      limit))
                except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                    from_text = []
                self.param_unused[var] = any(isinstance(a, dict) and str(a.get("name", "")).strip("_") in (
                    "unused", "maybe_unused") for a in from_text)
            self.param_layout_attrs(var, param)
            if self.strict or self.diag_pragmas:
                self.note_object_format(var, self.group_offsets(
                    self.leading_attributes(self.start_of(src)), self.declarator_begin(parameters[position + 1])
                    if position + 1 < len(parameters) else self.start_of(definition["body"])))
            self.type_edge(var, ct)
            self.unresolved_type_edge(var, ct)
            if _typeof_expression(pinfo.get("specifiers")):
                self.attach_typeof(var, pinfo["specifiers"])      # (audit8 R21)
            own = self.name_offset(src.get("declarator"))       # (None: a name of the identifier list)
            self.acting_on(own if own is not None else self.start_of(param), self.bounds, var, pchain)
            self.ast(node, var, "param", position)
            self.flow_param(node, position, var, ct)
            position += 1
            fn.locals.add(var)
            fn.params.append(var)
            if pname is not None:
                self.scopes[-1][pname] = var
        if definition.get("parameterDeclarations"):
            # (the tags and enumerators of old-style declarations end with them: Clang closes the prototype scope of
            # ParseKNRParamDeclarations before the body; audit9 Z)
            self.tags[-1] = type(self.tags[-1])()
            self.scopes[-1] = {name_: var for name_, var in self.scopes[-1].items() if var in fn.locals}
        # array bounds in the declarator of the returned type (`int (*row(int i))[4]`): nodes of the function, as
        # in Clang's TypeLoc of the FunctionDecl
        self.decl_held = func_held
        self.bounds(node, chain[1:], declared=True)
        fn.missing_prototype = self.missing_prototype_message(node, name, definition)
        body = self.block(definition["body"], 1)
        self.ast(node, body, "body", position)
        self.pop()
        for statement, key, context, message in fn.jumps:
            target = fn.label_context.get(key)
            if target is not None and context[:len(target)] != target:
                self.jump_fail(statement, message, definition)
        # (Clang's JumpScopeChecker::VerifyIndirectJumps, after the direct jumps: an indirect goto may reach every
        # label whose address is taken; one in a scope it cannot enter is an error at the goto)
        taken = [key for _, key in fn.label_refs]
        if fn.indirect and not taken:
            self.jump_fail(fn.indirect[0][0], "indirect goto in function with no address-of-label expressions",
                           definition)
        for statement, context in fn.indirect:
            for key in taken:
                target = fn.label_context.get(key)
                if target is not None and context[:len(target)] != target:
                    self.jump_fail(statement, "cannot jump from this indirect goto statement to one of its possible "
                                              "targets", definition)
        self.check_sve_function(node, [self.ctype.get(v) for v in fn.params], self.name_offset(definition["declarator"]),
                                definition)
        for use, label in fn.label_refs:
            target = fn.labels.get(label)
            if target is None:
                target = self.unresolved_named(M.WHAT_SYMBOL, label + ":", None, M.REASON_UNDECLARED)
            self.edge(use, target, M.REF, access="addr")
        _Flow(self, fn).run(definition["body"])
        data["complexity"] = fn.complexity
        self.fn = None
        self.owner = None
        return node

    def file_node(self, key):
        return self.file_nodes[key]

    # -- translation unit -----------------------------------------------------
    def build(self):
        unit = self.unit
        system_files = {key for key, info in unit.files.items() if getattr(info, "system", False)}
        for key, info in unit.files.items():
            loc = (key, 1, 1, 1, key in system_files, [], [], key, None, False)
            self.file_nodes[key] = self.add(M.FILE, None, ("f", key), loc=loc, path=info.path,
                                            inactive_regions=info.inactive_regions)
        if self.main not in self.file_nodes:
            self.file_nodes[self.main] = self.add(M.FILE, None, ("f", self.main),
                                                  loc=(self.main, 1, 1, 1, False, [], [], self.main),
                                                  path=str(unit.path), inactive_regions=[])
        seen = set()
        for key, info in unit.files.items():
            for line, target in info.includes:
                if (key, target, line) in seen or target not in self.file_nodes:
                    continue
                seen.add((key, target, line))
                self.edge(self.file_nodes[key], self.file_nodes[target], M.INCLUDE, line=line,
                          **info.include_info.get((line, target), {}))
        macro_index = defaultdict(int)
        self.header_macros = []
        for macro in unit.macros:
            if macro.file in self.file_nodes and macro.file in system_files:
                # system-header macros are no nodes (they would change every count); ``list --include-system``
                # reads them from the graph attribute header_macros (spec §12.16)
                self.header_macros.append(_macro_record(macro, getattr(macro, "col", None) or self.macro_col(macro)))
                continue
            if macro.file not in self.file_nodes:
                continue
            body = f"#define {macro.name}" + (f"({', '.join(macro.params)})" if macro.params is not None else "") + \
                (f" {macro.body}" if macro.body else "")
            text = body if len(body) <= TEXT_LIMIT else body[:TEXT_LIMIT - 1] + "…"
            original = self.unit.original(macro.file)
            line_text = original.code[macro.line - 1] if original is not None and \
                1 <= macro.line <= len(original.code) else None
            loc = (macro.file, macro.line, self.macro_col(macro), macro.line, False, [],
                   self.variants(macro.file, macro.line), text,
                   self.clip(line_text) if line_text is not None else None, line_text is not None)
            node = self.add(M.MACRO, None, ("s", macro.file, f"#define {macro.name}"), loc=loc, name=macro.name,
                            params=macro.params, body=macro.body, function_like=macro.function_like,
                            undef_at=getattr(macro, "undef_at", None), variadic=bool(getattr(macro, "variadic", False)))
            self.ast(self.file_nodes[macro.file], node, "decl", macro_index[macro.file])
            macro_index[macro.file] += 1
        root = self.file_nodes[self.main]
        self.depth = 0
        if unit.ast is not None:
            attributes = _attribute_names(unit.ast.get("systemHeaderExtensions") or ())
            effective = _attribute_names(unit.ast.get("systemHeaderExtensions") or (), effective=True)
            modes = _attribute_modes(unit.ast.get("systemHeaderExtensions") or ())
            cuts = [(e.start, e.end) for e in unit.errors
                    if e.stage == "parse" and (e.token is not None or e.granularity in ("declaration", "body"))]
            if cuts:      # what was written in a range that was cut is no attribute of the declaration after it
                attributes = [(o, n) for o, n in attributes if not any(x <= o < y for x, y in cuts)]
                effective = [(o, n) for o, n in effective if not any(x <= o < y for x, y in cuts)]
                modes = [(o, m) for o, m in modes if not any(x <= o < y for x, y in cuts)]
            previous_end = 0
            for index, declaration in enumerate(unit.ast["declarations"]):
                span = self.positions.get(id(declaration)) or (previous_end, previous_end)
                stop = span[1]
                if declaration["type"] == "FunctionDefinition":
                    body = self.positions.get(id(declaration["body"]))
                    stop = body[0] if body else stop
                # GNU attributes are dropped by the lexer; those written in this declaration (from the end of
                # the previous one up to the body) are kept on what it declares
                names = sorted({name for offset, name in attributes if previous_end <= offset < stop})
                # (what they do - weak, gnu_inline - is that of the attributes Clang applies: ``effective``)
                self.decl_attributes = [(offset, name) for offset, name in effective if previous_end <= offset < stop]
                previous_end_before = previous_end
                previous_end = span[1]
                if declaration["type"] == "FunctionDefinition":
                    node = self.function(declaration, index)
                    self.edges.append((root, node, {"layer": M.AST, "role": "decl", "index": index,
                                                    "definition": True}))
                    self.attach_attributes([node], names)
                elif declaration["type"] == "Declaration":
                    declared = self.declaration(declaration)
                    for node in declared:
                        self.ast(root, node, "decl", index)
                    self.attach_attributes(declared, names)
                    for mode in [m for offset, m in modes if previous_end_before <= offset < stop]:
                        for node in declared:      # `typedef int register_t __attribute__((__mode__(__word__)))`
                            data = self.nodes[node]
                            if data["kind"] == M.TYPE and data["category"] == "typedef":
                                data["type_value"] = _mode_type(data["type"], mode) or data["type_value"]
                elif declaration["type"] == "StaticAssertion":
                    self.ast(root, self.static_assert(declaration), "decl", index)
                elif declaration["type"] == "GNUFileScopeAsm":
                    self.ast(root, self.file_scope_asm(declaration), "decl", index)
            count = len(unit.ast["declarations"])
            for error in unit.errors:
                if error.index not in self.error_done:
                    self.owner = None
                    self.ast(root, self.error_node(error), "decl", count)
                    count += 1
        self.finish()
        return self.graph()

    def macro_col(self, macro):
        """Column (1-based) of the macro's name on its #define line; 0 if the original is not readable."""
        original = self.unit.original(macro.file)
        text = original.line(macro.line) if original is not None else None
        if text is None:
            return 0
        found = re.search(r"#\s*define\s+(" + re.escape(macro.name) + r")(?!\w)", text)
        return found.start(1) + 1 if found else 0

    def attach_attributes(self, nodes, names):
        for node in nodes:
            data = self.nodes[node]
            if names and data["kind"] in (M.FUNC, M.VAR):
                data["attributes"] = sorted(set(data.get("attributes", [])) | set(names))
                if any(name == "weak" for _, name in self.decl_attributes):
                    data["weak"] = True
                # (`noreturn` is the declarator's own: declare_func, from where the attribute is written)

    def declarator_attributes(self, decl, item):
        """The GNU attribute names that apply to one declarator of the declaration being read: those before its first
        declarator (the declaration's) and those written in this declarator or after it before the next one; for
        a function definition all of them."""
        attributes = self.decl_attributes
        if item is None or not attributes:
            return {name for _, name in attributes}
        items = decl.get("declarators") or []
        spans = [self.positions.get(id(x)) for x in items]
        if not spans or any(span is None for span in spans):
            return {name for _, name in attributes}
        # (from the name when it stands before the span: `f [[gnu::gnu_inline]] (void)`)
        spans = [(self.declarator_begin(x), span[1]) for x, span in zip(items, spans)]
        mine = next((k for k, x in enumerate(items) if x is item), None)
        if mine is None:
            return {name for _, name in attributes}
        start = spans[mine][0]
        stop = spans[mine + 1][0] if mine + 1 < len(spans) else float("inf")
        return {name for offset, name in attributes if offset < spans[0][0] or start <= offset < stop}

    def finish(self):
        for node, flags in self.func_flags.items():
            data = self.nodes[node]
            if data["is_definition"] and data["storage"] != "static":
                data["inline_definition"] = not _inline_externally_visible(flags) and any(f[0] for f in flags)
        for call, use, name, callee in self.implicit_calls:
            places = self.implicit_places.pop(name, None)
            target = self.linkage.get(name)
            if target is not None and self.nodes[target]["kind"] == M.FUNC:
                # declared or defined later in the unit (or in a block): that function is the callee
                self.nodes[call]["declared_later"] = True
                self.edge(call, target, M.CALL_LAYER, certainty=M.CERTAIN)
            else:
                # C89 implicit declaration `int name()`: Clang makes an implicit FunctionDecl at the first call's
                # name, in the translation unit (spec §6.1); every later implicit call refers to it
                target = self.implicit_func(name, callee)
                self.edge(call, target, M.CALL_LAYER, certainty=M.CERTAIN)
            if places:
                # where Clang declared it implicitly (each block's first call; the Func may be declared later too)
                self.nodes[target]["implicit_at"] = places
            self.edge(use, target, M.REF, access="call")
        for call, target in self.direct_calls:
            self.nodes[call]["resolved"] = M.DIRECT if self.nodes[target]["is_definition"] else M.EXTERNAL
        self.flow_finish()
        self.incomplete_types()
        self.complete_tentative_arrays()
        self.finish_checks()

    def complete_tentative_arrays(self):
        """C17 6.9.2p2 (Clang's ActOnEndOfTranslationUnit): a file-scope array whose length no declaration gave
        and that no declaration initializes gets one element at the end of the unit — on its acting definition
        (the last tentative definition: `int t[];`, `static int u[];`), and as the variable's type."""
        for node, index in self.last_tentative.items():
            dims = self.var_dims.get(node)
            if node in self.initialized or not dims or dims[0] is not None:
                continue
            dims = [1] + list(dims[1:])
            self.var_dims[node] = dims
            data = self.nodes[node]
            data["array_lengths"] = dims
            record = data["decls"][index]
            record["array_lengths"] = list(dims)
            record["type"] = re.sub(r"\[\]", "[1]", record["type"], count=1)

    def implicit_func(self, name, callee):
        """The implicit Func of the calls of ``name`` no declaration names (Clang's implicit FunctionDecl `int
        name()`, at the first call's name: spec §6.1)."""
        target = self.implicit_funcs.get(name)
        if target is None:
            target = self.add(M.FUNC, callee, ("e",), name=name, ret_type="int", storage="", is_definition=False,
                              variadic=False, inline=False, doc="", complexity=None, type="int ()", implicit=True)
            self.ctype[target] = ("int", (FUN,))
            self.implicit_funcs[name] = target
            self.linkage[name] = target
        return target

    def incomplete_types(self):
        """A struct/union/enum used but never defined in the unit → Unresolved(what=type) (spec §5, §12.4)."""
        used = {v for _, v, d in self.edges if d["layer"] == M.TYPE_LAYER}
        objects = set()
        for node, ct in self.ctype.items():
            data = self.nodes[node]
            if data["kind"] == M.VAR and data.get("storage") != "extern" and data.get("role") != "enumerator":
                resolved = self.resolve(ct)
                if resolved is not None and isinstance(resolved[0], int) and not resolved[1]:
                    objects.add(resolved[0])
        for node, data in enumerate(self.nodes):
            if data["kind"] != M.TYPE or data["is_complete"] or data["category"] == "typedef":
                continue
            if node not in used and node not in self.needs_complete:
                continue
            needed = node in objects or node in self.needs_complete
            reason = M.REASON_INCOMPLETE_USED if needed else M.REASON_INCOMPLETE
            loc = _loc_of(data)
            label = f"{data['category']} {data['name']}" if data["name"] else self.type_label(node)
            target = self.add(M.UNRESOLVED, None, ("s", self.main, f"?type:{label}") if self.idspec[node][0] != "n"
                              else self.idspec[node], loc=loc, name=label, what=M.WHAT_TYPE, reason=reason)
            self.edge(node, target, M.TYPE_LAYER, relation=M.INCOMPLETE)

    def graph(self):
        allocator = M.IdAllocator()
        ids = [None] * len(self.nodes)
        root = self.root
        paths = {}

        def path(file):
            found = paths.get(file)
            if found is None:
                found = paths[file] = M.id_path(file, root)
            return found

        for index, spec in enumerate(self.idspec):
            if spec[0] == "f":
                ids[index] = allocator.scoped(path(spec[1]), "@file")
        for index, spec in enumerate(self.idspec):
            if spec[0] == "e":
                ids[index] = allocator.scoped(path(self.nodes[index]["file"]), self.nodes[index]["name"])
            elif spec[0] == "s":
                ids[index] = allocator.scoped(path(spec[1]), spec[2])
        for index, spec in enumerate(self.idspec):
            if spec[0] == "n":
                ids[index] = allocator.numbered(path(spec[1]), spec[2])
        for index, spec in enumerate(self.idspec):
            if spec[0] == "x":
                ids[index] = allocator.numbered(path(spec[1]), spec[2])
        g = nx.MultiDiGraph()
        spans = {}
        for node_id, data in zip(ids, self.nodes):
            found = data.pop("_tokens", None)
            if found is not None:
                spans[node_id] = found
        g.add_nodes_from(zip(ids, self.nodes))
        for u, v, attrs in self.edges:
            if "var" in attrs:
                attrs["var"] = ids[attrs["var"]]
            if "decl_children" in attrs:
                attrs["decl_children"] = [ids[child] for child in attrs["decl_children"]]
            g.add_edge(ids[u], ids[v], **attrs)
        unit = self.unit
        g.graph.update({
            "language": "c",
            "schema": M.GRAPH_SCHEMA_VERSION,
            "preprocessor": unit.preprocessor,
            "main_file": self.main,
            "tu": path(self.main),
            "root": str(root),
            "source": str(unit.path),
            "files": list(unit.files),
            "location_fallbacks": self.fallbacks,
            "header_macros": self.header_macros,
            "provenance": getattr(unit, "provenance", "inferred"),
            **({"token_spans": spans,
                "numbered_ids": [ids[i] for i, spec in enumerate(self.idspec) if spec[0] == "n"]}
               if getattr(self, "keep_token_spans", False) else {}),
        })
        g.graph["errors"] = [{"id": ids[n], **{key: self.nodes[n][key] for key in (
            "file", "line", "col", "end_line", "end_col", "stage", "granularity", "message", "spelling", "function",
            "assumed_type")}}
            for n in sorted(self.error_nodes, key=lambda n: (self.nodes[n]["file"], self.nodes[n]["line"],
                                                              self.nodes[n]["col"]))]
        assumed = []
        for item in getattr(unit, "assumed_types", None) or ():
            where = self.loc_at(item["offset"], item["offset"] + len(item["name"]))
            assumed.append({"name": item["name"], "file": where[0] if where else None,
                            "line": where[1] if where else None, "col": where[2] if where else None})
        g.graph["assumed_types"] = assumed
        g.graph[M.FP_IR_KEY] = self.flow_encode(ids)
        self.ids = ids
        self.nodes = self.edges = self.idspec = None
        return g


class _Flow:
    """Pass 2 of one function: cfg edges over the statement nodes, then reaching definitions."""

    def __init__(self, builder, fn):
        self.b = builder
        self.fn = fn
        self.breaks = []
        self.continues = []
        self.switches = []
        self.order = []
        self.seen = set()
        self.preds = defaultdict(list)
        self.branches = []              # (source, node, branch) of every cfg edge, in order
        self.captures = {}
        self.fallthroughs = []          # [capture key, offset of the `[[`, preds, followed by another one]
        # (audit9 N) where the GNU statement expressions were placed, for the dataflow: id(ast) -> (owner cfg node,
        # first, end index in ``order``), and the cfg nodes with statement expressions: (node, first index)
        self.gnu_spans = {}
        self.chains = []
        self.dead_nodes = set()         # the statements of the statement expressions never evaluated
        self.alt_edges = []             # (source, node): the paths that skip a statement expression (reachability only)
        self.alt_captured = []          # (capture mark, node): the same, from a flow not placed yet (a loop's entry)
        self.first_skip = {}            # node -> where the flow goes that skips its first statement expression

    def visit(self, node):
        if node not in self.seen:
            self.seen.add(node)
            self.order.append(node)

    def link(self, preds, node):
        self.visit(node)
        for source, branch in preds:
            if source < 0:
                self.captures[source].append(node)
                continue
            self.b.edges.append((source, node, {"layer": M.CFG, "branch": branch}))
            self.preds[node].append(source)
            self.branches.append((source, node, branch))

    def place(self, node, preds):
        """Link ``node`` (after the statements of the GNU statement expressions in it); returns the first node
        placed: where a loop's back edge enters to evaluate the condition again."""
        gnus = self.fn.gnu.get(node, ())
        for gnu in gnus:
            if id(gnu) in self.fn.dead_gnu:     # never evaluated (clang prunes the arm): no edge into it
                start = len(self.order)
                self.items(gnu["body"]["items"], [])
                self.dead_nodes.update(self.order[start:])
        before = len(self.order)
        pending = []                    # the entering flow of the statement expressions that may be skipped
        first_live = True
        first_cond = skipped = False
        for gnu in gnus:
            if id(gnu) not in self.fn.dead_gnu:
                start = len(self.order)
                entering = list(preds)
                preds = self.items(gnu["body"]["items"], preds)
                self.gnu_spans[id(gnu)] = (node, start, len(self.order), self.entered(start))
                if skipped:                     # (a skipped statement expression: the flow goes on to this one)
                    self.skip_to(pending, self.entered(start) or node)
                    if first_cond:
                        self.first_skip.setdefault(node, self.entered(start) or node)
                        first_cond = False
                    pending, skipped = [], False
                if id(gnu) in self.fn.cond_gnu:
                    pending, skipped = entering, True
                    first_cond = first_live
                first_live = False
        # (`p && ({ return 1; 0; })`, `p ? ({ return 1; 0; }) : 0`: the flow that skips the statement expression
        # reaches what follows it; only the reachability of the end of the function uses these edges, not the
        # dataflow, which keeps the statements of the statement expressions in a chain: spec 12.22.10)
        self.skip_to(pending, node)
        if first_cond:
            self.first_skip.setdefault(node, node)
        self.link(preds, node)
        if len(self.order) > before + 1 and self.order[-1] == node:
            self.chains.append((node, before, self.entered(before)))
        # (not a statement of a statement expression never evaluated, placed first: audit9 N)
        return (self.entered(before) or node) if len(self.order) > before else node

    def skip_to(self, sources, target):
        """The flow ``sources`` skips a statement expression and goes on to ``target`` (reachability only)."""
        for source, _ in sources:
            if source >= 0:
                self.alt_edges.append((source, target))
            else:
                self.alt_captured.append((source, target))

    def entered(self, start):
        """The first node placed from ``start`` on that is not in a statement expression never evaluated: where the
        flow enters what was placed."""
        for node in self.order[start:]:
            if node not in self.dead_nodes:
                return node
        return None

    def after(self, node, preds):
        """The successors of a placed node: none when it always calls a noreturn function (the flow goes to
        Exit, Clang's CFG), else ``preds``."""
        if node in self.fn.noreturn:
            self.link([(node, M.NORETURN)], self.fn.exit)
            return []
        if node in self.fn.maybe_noreturn:      # (`c() && (die(), 0);`: Clang's block of die() goes to Exit)
            self.link([(node, M.NORETURN)], self.fn.exit)
        return preds

    def items(self, items, preds):
        for item in items:
            preds = self.stmt(item, preds)
        return preds

    def run(self, body):
        fn = self.fn
        self.visit(fn.entry)
        out = self.stmt(body, [(fn.entry, M.FLOW)])
        self.link(out, fn.exit)
        self.b.analysis_warnings(self, body, out)       # (spec 12.22.5: warnings a diagnostic pragma made errors)
        for jump, label in fn.gotos:
            target = fn.labels.get(label)
            if target is not None:
                self.link([(jump, M.GOTO)], target)
        self.check_fallthroughs()
        self.dataflow()

    def check_fallthroughs(self):
        """Clang's DiagnoseSwitchLabelsFallthrough (AnalysisBasedWarnings, when the function body ends): a
        `[[fallthrough]];` must be the last statement of a block that a case label's block follows (through empty
        blocks: a label, an empty statement); one in a block not reached counts when that block goes into a case
        label's, wherever it stands in the block.  Else "fallthrough annotation does not directly precede switch
        label" at its `[[`, the first in the text."""
        if not self.fallthroughs:
            return
        nodes = self.b.nodes
        reachable = self.reachable()
        succ = defaultdict(list)
        for node, sources in self.preds.items():
            for source in sources:
                succ[source].append(node)

        def into_case(node, seen):
            # the block the flow enters is a case label's (an ordinary label between them is not: checked against
            # clang, `[[fallthrough]]; L: case 2:` is rejected)
            return nodes[node]["kind"] == M.SEL and nodes[node].get("type") in ("case", "default")
        bad = []
        for key, offset, preds, superseded in self.fallthroughs:
            entered = self.captures.get(key, [])
            reached = any(source == self.fn.entry or (source >= 0 and source in reachable) for source, _ in preds) \
                or any(source < 0 and source in self.captures for source, _ in preds)
            ok = not superseded and entered and all(into_case(n, set()) for n in entered)
            if not ok and not reached and entered and not superseded:
                # (an unreached block: the statements after the annotation in it do not matter)
                # the block runs on through straight-line statements to its terminator (an `if`, a loop), whose
                # successors are the blocks it goes into
                node, seen = entered[0], set()
                while len(entered) == 1 and node not in reachable and node not in seen \
                        and len(self.preds.get(node, ())) <= 1 and nodes[node]["kind"] not in (M.JUMP, M.LABEL):
                    seen.add(node)
                    following = succ.get(node, ())
                    if nodes[node]["kind"] in (M.SEL, M.LOOP):
                        ok = any(into_case(n, set()) for n in following)
                        break
                    if len(following) != 1:
                        break
                    node = following[0]
                    if into_case(node, set()):
                        ok = True
                        break
            if not ok:
                bad.append(offset)
        if bad:
            self.b.reject(min(bad), "fallthrough annotation does not directly precede switch label")

    def stmt(self, s, preds):
        kind = s["type"]
        fn = self.fn
        stmt_map = fn.stmt_map
        if kind == "CompoundStatement":
            return self.items(s["items"], preds)
        if kind == "Declaration":
            for node in stmt_map.get(id(s)) or ():
                self.place(node, preds)
                preds = self.after(node, [(node, M.FLOW)])
            return preds
        if kind in ("StaticAssertion", "LocalLabelDeclaration"):
            return preds
        node = stmt_map.get(id(s))
        if kind == "ExpressionStatement":
            if node is None and s.get("fallthrough") is not None:
                # `[[fallthrough]];`: no node; what the flow enters next is captured (the annotation stands at the
                # end of its CFG block, before that)
                keys = {item[0]: item for item in self.fallthroughs}
                for source, _ in preds:
                    if source in keys:
                        keys[source][3] = True      # (another annotation after it: it is not the block's last)
                key = -(10 ** 9 + len(self.fallthroughs))
                self.captures[key] = []
                self.fallthroughs.append([key, s["fallthrough"], list(preds), False])
                return preds + [(key, M.FLOW)]
            if node is None:
                return preds
            self.place(node, preds)
            return self.after(node, [(node, M.FLOW)])
        # A condition Clang's CFG builder knows (an integer constant): the branch it never takes gets no edge
        # (Clang marks that successor unreachable).  A condition that always calls a noreturn function ends the
        # flow there (both branches unreachable).
        if kind == "IfStatement":
            self.place(node, preds)
            value = None if node in self.fn.noreturn else self.fn.known.get(node)
            dead = node in self.fn.noreturn
            then_in = [] if dead or value is False else [(node, M.TRUE)]
            else_in = [] if dead or value is True else [(node, M.FALSE)]
            self.after(node, [])
            then = self.stmt(s["consequent"], then_in)
            otherwise = self.stmt(s["alternate"], else_in) if s["alternate"] is not None else else_in
            return then + otherwise
        if kind == "SwitchStatement":
            self.place(node, preds)
            dead = node in self.fn.noreturn
            self.after(node, [])
            value = None if dead else self.fn.switch_value.get(node)
            # (Clang: a constant condition reaches only its case, or the default when no case has the value)
            self.switches.append([node, False, value if isinstance(value, int) else None, dead,
                                  self.switch_matched(s["body"], value) if isinstance(value, int) else None])
            self.breaks.append([])
            out = self.stmt(s["body"], [])
            switch = self.switches.pop()
            out = out + self.breaks.pop()
            if not switch[1] and not dead and not (switch[2] is not None and switch[4]):
                out.append((node, M.DEFAULT))
            return out
        if kind == "CaseStatement":
            incoming = [(p, M.FALLTHROUGH if b == M.FLOW else b) for p, b in preds]
            if self.switches:
                switch = self.switches[-1]
                if s["test"] is None:
                    switch[1] = True
                reached = not switch[3]
                if reached and switch[2] is not None:
                    if s["test"] is None:
                        reached = not switch[4]
                    else:
                        low = self.b.nodes[node].get("value")
                        high = self.b.nodes[node].get("last_value", low) if s.get("last") is not None else low
                        reached = isinstance(low, int) and isinstance(high, int) and low <= switch[2] <= high
                if reached:
                    incoming.append((switch[0], M.CASE if s["test"] is not None else M.DEFAULT))
            self.place(node, incoming)
            return self.stmt(s["body"], [(node, M.FLOW)])
        if kind == "WhileStatement":
            entry = self.place(node, preds)
            dead = node in self.fn.noreturn
            value = None if dead else self.fn.known.get(node)
            self.after(node, [])
            self.breaks.append([])
            self.continues.append(entry)
            out = self.stmt(s["body"], [] if dead or value is False else [(node, M.TRUE)])
            self.link([(p, M.LOOP_BACK if b == M.FLOW else b) for p, b in out], entry)
            self.continues.pop()
            return ([] if dead or value is True else [(node, M.FALSE)]) + self.breaks.pop()
        if kind == "DoWhileStatement":
            mark = -(len(self.captures) + 1)
            self.captures[mark] = []
            self.breaks.append([])
            again = -(len(self.captures) + 1)        # `continue`: to where the condition is evaluated
            self.captures[again] = []
            self.continues.append(again)
            out = self.stmt(s["body"], [(mark, M.FLOW)])
            self.continues.pop()
            condition_entry = self.place(node, out)
            for source in self.captures.pop(again):
                self.link([(source, M.CONTINUE)], condition_entry)
                if node in self.first_skip and source >= 0:
                    self.alt_edges.append((source, self.first_skip[node]))
            dead = node in self.fn.noreturn
            value = None if dead else self.fn.known.get(node)
            self.after(node, [])
            entries = self.captures.pop(mark)
            for source, target in [a for a in self.alt_captured if a[0] == mark]:
                self.skip_to(preds, target)
            for entry in entries:
                self.link(preds, entry)
                if not dead and value is not False:
                    self.link([(node, M.TRUE)], entry)
            return ([] if dead or value is True else [(node, M.FALSE)]) + self.breaks.pop()
        if kind == "ForStatement":
            init = s["init"]
            if init is not None:
                found = stmt_map.get(id(init))
                for item in (found if isinstance(found, list) else [found]):
                    if item is None:
                        continue
                    self.place(item, preds)
                    preds = [(item, M.FLOW)]
            entry = self.place(node, preds)
            dead = node in self.fn.noreturn
            value = None if dead or s["test"] is None else self.fn.known.get(node)
            self.after(node, [])
            update = stmt_map.get(id(s["update"])) if s["update"] is not None else None
            self.breaks.append([])
            if update is not None and self.fn.gnu.get(update):
                # (`continue` enters the statements of a GNU statement expression of the update first)
                mark = -(len(self.captures) + 1)
                self.captures[mark] = []
                self.continues.append(mark)
            else:
                mark = None
                self.continues.append(update if update is not None else entry)
            out = self.stmt(s["body"], [] if dead or value is False else [(node, M.TRUE)])
            self.continues.pop()
            back = [(p, M.LOOP_BACK if b == M.FLOW else b) for p, b in out]
            if update is not None:
                update_entry = self.place(update, back)
                if mark is not None:
                    for source in self.captures.pop(mark):
                        self.link([(source, M.CONTINUE)], update_entry)
                if update in self.fn.noreturn:
                    self.after(update, [])
                else:
                    self.link([(update, M.FLOW)], entry)
            else:
                self.link(back, entry)
            out = self.breaks.pop()
            if s["test"] is not None and not dead and value is not True:
                out = [(node, M.FALSE)] + out
            return out
        if kind == "ReturnStatement":
            self.place(node, preds)
            self.link([(node, M.RETURN)], fn.exit)
            return []
        if kind == "BreakStatement":
            self.place(node, preds)
            if self.breaks:
                self.breaks[-1].append((node, M.BREAK))
            return []
        if kind == "ContinueStatement":
            self.place(node, preds)
            if self.continues:
                target = self.continues[-1]
                if target < 0:                  # (a capture: linked once the target is placed)
                    self.captures[target].append(node)
                else:
                    self.link([(node, M.CONTINUE)], target)
            return []
        if kind == "GotoStatement":
            self.place(node, preds)
            fn.gotos.append((node, s.get("key", s["label"])))
            return []
        if kind == "GNUComputedGoto":
            # Any label whose address is taken (GNU `&&label`) may be the target.
            self.place(node, preds)
            for label in dict.fromkeys(label for _, label in fn.label_refs):
                fn.gotos.append((node, label))
            return []
        if kind == "GNUAsmStatement":
            # asm goto: an edge to every label, and the fall-through
            self.place(node, preds)
            for label in s.get("label_keys") or s.get("labels") or ():
                fn.gotos.append((node, label))
            return [(node, M.FLOW)]
        if kind == "LabeledStatement":
            self.place(node, preds)
            return self.stmt(s["body"], [(node, M.FLOW)])
        self.b.fail(s, f"unknown statement node {kind}")

    def switch_matched(self, body, value):
        """A case of this switch (not of a nested one) has the constant ``value``."""
        stack = [body]
        while stack:
            x = stack.pop()
            if not isinstance(x, dict):
                if isinstance(x, list):
                    stack.extend(x)
                continue
            kind = x.get("type")
            if kind == "SwitchStatement":
                continue
            if kind == "CaseStatement" and x.get("test") is not None:
                node = self.fn.stmt_map.get(id(x))
                if node is not None:
                    low = self.b.nodes[node].get("value")
                    high = self.b.nodes[node].get("last_value", low) if x.get("last") is not None else low
                    if isinstance(low, int) and isinstance(high, int) and low <= value <= high:
                        return True
            if kind and kind.endswith("Expression"):
                continue
            stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
        return False

    # -- reaching definitions (spec §6.3) --------------------------------------
    def reachable(self, skips=False):
        """The cfg nodes Entry reaches (``skips``: also along the paths that skip a statement expression in a
        ?: / && / || operand)."""
        succ = defaultdict(list)
        for node, sources in self.preds.items():
            for source in sources:
                succ[source].append(node)
        if skips:
            for source, node in self.alt_edges:
                succ[source].append(node)
        found = {self.fn.entry}
        stack = [self.fn.entry]
        while stack:
            for nxt in succ.get(stack.pop(), ()):
                if nxt not in found:
                    found.add(nxt)
                    stack.append(nxt)
        return found

    def dataflow(self):
        """Reaching definitions of the locals (spec §6.3, §12.6) over Clang's CFG of the function: every cfg node is
        expanded into the evaluation order CFGBuilder gives its expression (audit9 D9) — operands in order, the
        right side of an assignment before its left, a call's callee and arguments before the call, the
        definition of an assignment / `++` / `--` after its operands; `&&`, `||` and `?:` branch, and a condition
        of `if` / `while` / `for` / `?:` that is `&&` / `||` branches straight to the true / false successors
        (VisitLogicalOperator), a `do` condition is evaluated, then branched on; an operand whose truth the CFG
        builder knows (``value``) goes one way only; a noreturn call ends its path.  A definition reaches a read
        along those paths: an assignment in one arm of `?:`, on the right of `&&` / `||` or in a loop condition is
        a definition on the paths through it only."""
        fn = self.fn
        nodes = self.b.nodes
        usemap = {}
        for uses in fn.uses.values():
            for use, var in uses:
                usemap[use] = var
        if not usemap and not fn.params:
            return
        kids = defaultdict(list)            # node -> [(index, role, child, attrs)]
        enumerator_of = {}
        for u, v, attrs in self.b.edges[fn.edge_start:]:
            layer = attrs.get("layer")
            if layer == M.AST:
                kids[u].append((attrs.get("index", 0), attrs.get("role") or "", v, attrs))
            elif layer == M.REF and nodes[v].get("role") == "enumerator":
                enumerator_of[u] = v
        for found in kids.values():
            found.sort(key=lambda k: (k[0] if isinstance(k[0], int) else 0, k[1]))
        cfg_nodes = set(self.order)
        stop = ("then", "else", "body", "item")
        event = []          # micro node -> None, ("r", use, var) a read, ("d", site, var, full) a definition
        succ = []
        visited = set()

        def new(ev=None):
            event.append(ev)
            succ.append([])
            return len(event) - 1

        def then(cur, ev):
            nxt = new(ev)
            succ[cur].append(nxt)
            return nxt

        def join(*ends):
            ends = list(dict.fromkeys(ends))
            if len(ends) == 1:
                return ends[0]
            joined = new()
            for end in ends:
                succ[end].append(joined)
            return joined

        def flush(cur, pending, mark=0):
            """The definitions of the writes met since ``mark`` (an assignment's left side), after ``cur``."""
            for site, var, full in pending[mark:]:
                cur = then(cur, ("d", site, var, full))
            del pending[mark:]
            return cur

        def flush_both(t, f, pending, mark=0):
            if len(pending) == mark:
                return t, f
            if t == f:
                t = f = flush(t, pending, mark)
                return t, f
            return flush(t, list(pending), mark), flush(f, pending, mark)

        def prune(out, truth):
            """(true exit, false exit) of a block whose truth the CFG builder may know."""
            if truth is None:
                return out, out
            return (out, new()) if truth else (new(), out)

        def logical(n):
            d = nodes[n]
            return d["kind"] == M.OPE and d.get("type") == "Binary" and d.get("name") in ("&&", "||")

        # (audit9 N) a GNU statement expression is evaluated where it stands in its expression (CFGBuilder::
        # VisitStmtExpr: its compound statement in the block of that point - in an arm of ?:, on the right of
        # && / ||): the walk enters its first statement there, and the edges that leave its statements for what
        # follows it come back after it (``conts``); its statements are cfg nodes of their own, placed before the
        # statement that contains it (``place``)
        pos = {node: index for index, node in enumerate(self.order)}
        chain_of = {}                       # cfg node with statement expressions -> index of its first statement
        heads = defaultdict(list)           # first statement -> [(cfg node, its region)], innermost first
        for node, first, entry in self.chains:
            chain_of[node] = first
            heads[entry].append((node, first, pos[node]))
        for found in heads.values():
            found.sort(key=lambda h: h[2] - h[1])
        conts = {}                          # id(statement expression) -> the micro node after it

        def enter(n, cur):
            gid = fn.gnu_block.get(n)
            span = self.gnu_spans.get(gid)
            if span is None or span[3] is None or gid in conts:
                return cur
            _, first, end, head = span
            for node, start, stop in heads.get(head, ()):
                if first <= stop < end:
                    head = node
            succ[cur].append(firsts[head])
            conts[gid] = new()
            return conts[gid]

        def value(n, cur, pending, top=False):
            """``n`` evaluated for its value after ``cur``: the last micro node."""
            d = nodes[n]
            kind, typ, name = d["kind"], d.get("type"), d.get("name")
            if n in cfg_nodes and not top:
                return cur                  # a statement of its own (a GNU statement expression's)
            if kind == M.BLOCK and n in fn.gnu_block:
                return enter(n, cur)
            if logical(n):
                return join(*branch(n, cur, pending))
            if kind == M.OPE and typ == "Ternary":
                return join(*ternary(n, cur, pending))
            if kind == M.INIT:
                children = [k for k in kids.get(n, ()) if not nodes[k[2]].get("overridden")
                            and not nodes[k[2]].get("excess")]
            elif kind == M.OPE and typ == "Generic":
                children = [k for k in kids.get(n, ()) if k[3].get("selected")]
            else:
                children = [k for k in kids.get(n, ()) if k[1] not in stop]
            if kind == M.OPE and typ == "Assign":
                children = sorted(children, key=lambda k: 0 if k[1] == "rhs" else 1)   # (clang: the right first)
            mark = len(pending)
            for _, _, child, _ in children:
                cur = value(child, cur, pending)
            if kind == M.USE and n in usemap:
                visited.add(n)
                var = usemap[n]
                access = d["access"]
                partial = d.get("partial", False)
                if access != "write" or partial:
                    cur = then(cur, ("r", n, var))
                if access in ("write", "readwrite"):
                    pending.append((n, var, not partial))
            if kind == M.OPE and (typ == "Assign" or name in ("++", "--")):
                cur = flush(cur, pending, mark)
            if kind == M.CALL and d.get("noreturn"):
                return new()                # (Clang's CFG: the block of a noreturn call goes to Exit only)
            return cur

        def arm(n, cur, pending):
            mark = len(pending)
            return flush(value(n, cur, pending), pending, mark)

        def branch(n, cur, pending):
            """(true exit, false exit) of `&&` / `||` ``n`` (CFGBuilder::VisitLogicalOperator: a nested `&&` / `||`
            operand passes the exits on; another operand is a block evaluated for its value, its edges pruned by
            the truth Clang knows)."""
            name = nodes[n].get("name")
            left, right = kids[n][0][2], kids[n][1][2]
            left_truth, right_truth = fn.truth.get(n, (None, None))
            if logical(left):
                lt, lf = branch(left, cur, pending)
            else:
                lt, lf = prune(value(left, cur, pending), left_truth)
            start = lt if name == "&&" else lf
            mark = len(pending)
            if logical(right):
                rt, rf = branch(right, start, pending)
            else:
                rt, rf = prune(value(right, start, pending), right_truth)
            rt, rf = flush_both(rt, rf, pending, mark)
            if name == "&&":
                return rt, join(lf, rf)
            return join(lt, rt), rf

        def ternary(n, cur, pending):
            """The exits of `?:` ``n``: both arms join (its value is branched on, if at all, after the join)."""
            parts = {role: child for _, role, child, _ in kids.get(n, ())}
            if "then" not in parts:
                # GNU `a ?: b` (BinaryConditionalOperator): the common `a` is evaluated for its value, then branched
                # on (no `&&` / `||` straight to the arms); its value is the result
                ct, cf = prune(value(parts["cond"], cur, pending), fn.truth.get(n))
                both = join(ct, arm(parts["else"], cf, pending))
                return both, both
            if logical(parts["cond"]):          # (VisitConditionalOperator -> VisitLogicalOperator)
                ct, cf = branch(parts["cond"], cur, pending)
            else:
                ct, cf = prune(value(parts["cond"], cur, pending), fn.truth.get(n))
            both = join(arm(parts["then"], ct, pending), arm(parts["else"], cf, pending))
            return both, both

        exits = {}
        firsts = {}
        for node in self.order:
            start = new()
            firsts[node] = start
            pending = []
            d = nodes[node]
            body = new()
            if node == fn.entry:
                cur = body
                for param in fn.params:
                    cur = then(cur, ("d", param, param, True))
                exits[node] = (cur, cur)
            elif d["kind"] in (M.SEL, M.LOOP) and d.get("type") in ("if", "while", "for", "do"):
                cond = [child for _, role, child, _ in kids.get(node, ()) if role == "cond"]
                if not cond:
                    exits[node] = (body, body)
                elif d.get("type") == "do":         # (VisitDoStmt: the whole condition, then the branch)
                    out = flush(value(cond[0], body, pending), pending)
                    exits[node] = (out, out)
                elif logical(cond[0]):              # (VisitIfStmt / VisitWhileStmt / VisitForStmt)
                    exits[node] = flush_both(*branch(cond[0], body, pending), pending)
                else:
                    out = flush(value(cond[0], body, pending), pending)
                    exits[node] = (out, out)
            else:
                cur = body
                if d["kind"] in (M.SEL, M.LOOP, M.LABEL, M.JUMP, M.VAR, M.ASM):
                    for _, role, child, _ in kids.get(node, ()):
                        if role in stop or (role in ("init", "update") and d["kind"] == M.LOOP):
                            continue
                        cur = value(child, cur, pending)
                elif node != fn.exit:
                    cur = value(node, cur, pending, top=True)
                cur = flush(cur, pending)
                if node in fn.var_init:
                    cur = then(cur, ("d", node, node, True))
                exits[node] = (cur, cur)
            # the uses the walk did not meet (none expected): their reads first, their definitions last
            cur = start
            late = []
            for use, var in fn.uses.get(node, ()):
                if use in visited:
                    continue
                visited.add(use)
                data = nodes[use]
                if data["access"] != "write" or data.get("partial", False):
                    cur = then(cur, ("r", use, var))
                if data["access"] in ("write", "readwrite"):
                    late.append((use, var, not data.get("partial", False)))
            succ[cur].append(body)
            if late:
                exits[node] = flush_both(*exits[node], late)
        walked = [(start, stop, gid, owner) for gid, (owner, start, stop, _) in self.gnu_spans.items() if gid in conts]

        def redirect(source, target):
            """The micro node a cfg edge enters (audit9 N): the end of a statement expression's statements goes back
            to the point after it in its expression; an edge into the first statement of a cfg node's statement
            expressions from outside enters that node (whose walk enters them in turn)."""
            at, to = pos.get(source), pos.get(target)
            if target == fn.exit:
                return firsts[target]           # (placed wherever it was first linked: no statement of a chain)
            if at is not None and to is not None:
                inner = None
                for start, stop, gid, owner in walked:
                    if start <= at < stop and not start <= to < stop and (inner is None or stop - start < inner[1]):
                        inner = (gid, stop - start, owner)
                if inner is not None:
                    owner = inner[2]
                    if chain_of.get(owner, pos[owner]) <= to <= pos[owner]:
                        return conts[inner[0]]
                head = target
                for node, start, stop in heads.get(target, ()):
                    if start <= at <= stop:
                        break
                    if any(s == start and o == node for s, _, _, o in walked):
                        head = node
                return firsts[head]
            return firsts[target]

        merged = {}
        for source, target, branch in self.branches:
            if branch == M.NORETURN or source not in exits or target not in firsts:
                continue
            t, f = exits[source]
            if branch == M.TRUE:
                out = t
            elif branch == M.FALSE:
                out = f
            else:
                if source not in merged:
                    merged[source] = join(t, f)
                out = merged[source]
            succ[out].append(redirect(source, target))
        # reachable from Entry (Clang's CFG drops the unreachable blocks: a definition after `return`, after a
        # noreturn call or in a pruned branch reaches no use)
        reach = [False] * len(event)
        stack = [firsts[fn.entry]]
        reach[stack[0]] = True
        while stack:
            for nxt in succ[stack.pop()]:
                if not reach[nxt]:
                    reach[nxt] = True
                    stack.append(nxt)
        defs = []
        bit_of = {}
        masks = defaultdict(int)
        for m, ev in enumerate(event):
            if ev is not None and ev[0] == "d" and reach[m]:
                bit_of[m] = len(defs)
                defs.append((ev[1], ev[2]))
                masks[ev[2]] |= 1 << bit_of[m]
        if not defs:
            return
        preds = [[] for _ in event]
        for m, nexts in enumerate(succ):
            if reach[m]:
                for nxt in nexts:
                    preds[nxt].append(m)
        live = [m for m in range(len(event)) if reach[m]]
        out = [0] * len(event)
        changed = True
        while changed:
            changed = False
            for m in live:
                found = 0
                for p in preds[m]:
                    found |= out[p]
                ev = event[m]
                if ev is not None and ev[0] == "d":
                    if ev[3]:
                        found &= ~masks[ev[2]]
                    found |= 1 << bit_of[m]
                if found != out[m]:
                    out[m] = found
                    changed = True
        reaching = defaultdict(int)
        for m in live:
            ev = event[m]
            if ev is not None and ev[0] == "r":
                reaching[ev[1]] |= out[m] & masks[ev[2]]
        edges = self.b.edges
        for node in self.order:
            for use, var in fn.uses.get(node, ()):
                bits = reaching.pop(use, 0)
                while bits:
                    low = bits & -bits
                    bit = low.bit_length() - 1
                    bits ^= low
                    edges.append((defs[bit][0], use, {"layer": M.DFG, "var": var}))

_ALL_PARENS = 1 << 30     # known_condition(own=…): every pair of parentheses around it ignored (IgnoreParens)


def _typeof_expression(specifiers):
    """``__typeof__(expression)`` (or a typeof of a type name with a bound) in the specifiers (audit8 R21)."""
    for spec in specifiers or ():
        if isinstance(spec, dict) and spec.get("type") == "GNUTypeof":
            operand = spec.get("operand") or {}
            if operand.get("type") != "TypeName":
                return True
            if _typeof_expression(operand.get("specifiers")):
                return True
            node, chain = operand.get("declarator"), []
            while isinstance(node, dict) and node.get("type") != "Identifier":
                chain.append(node)
                node = node.get("declarator")
            if _declarator_has_sizes(chain):
                return True
    return False


def _has_statement_expression(e):
    """A GNU statement expression somewhere in the expression ``e``."""
    stack = [e]
    while stack:
        x = stack.pop()
        if isinstance(x, list):
            stack.extend(x)
        elif isinstance(x, dict):
            if x.get("type") == "GNUStatementExpression":
                return True
            stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
    return False


def _parameters_have_sizes(parameters):
    """A parameter list with an array bound in it (nested function types too), or a typeof of an expression
    (Clang's ParmVarDecl TypeLoc has the expression: a node, audit8 R21)."""
    for param in parameters or ():
        if isinstance(param, dict) and param.get("type") == "Parameter" and _typeof_expression(param.get("specifiers")):
            return True
        if isinstance(param, dict) and param.get("type") == "Parameter" and param.get("declarator") is not None:
            node = param["declarator"]
            chain = []
            while isinstance(node, dict) and node.get("type") != "Identifier":
                chain.append(node)
                node = node.get("declarator")
            if _declarator_has_sizes(chain):
                return True
    return False


def _declarator_has_sizes(chain):
    """A declarator chain with an array bound (in the parameters of its function types too)."""
    for d in chain:
        if d.get("type") == "ArrayDeclarator" and d.get("size") is not None:
            return True
        if d.get("type") == "FunctionDeclarator" and _parameters_have_sizes(d.get("parameters")):
            return True
    return False


def _has_type_name(e):
    """A type name is written in expression ``e`` (`sizeof(T)`, a cast, a compound literal …)."""
    stack = [e]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if x.get("type") == "TypeName":
                return True
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return False


def _composite_dims(previous, written):
    """Leading array lengths of the composite of an earlier declaration's type and this one's (C17 6.2.7): a
    length one of them gives (int or "?") is kept; None only where neither gives it."""
    if not previous or not written:
        return list(written or previous or [])
    return [w if w is not None else (previous[i] if i < len(previous) else None) for i, w in enumerate(written)]


def _attribute_modes(extensions):
    """[(offset, mode)] of ``__attribute__((mode(M)))`` (the lexer drops the attribute; the list shows its effect)."""
    found = []
    for item in extensions:
        spelling = item.get("spelling", "")
        if spelling.startswith("__attribute"):
            for match in re.finditer(r"\b(?:__)?mode(?:__)?\s*\(\s*(\w+)\s*\)", spelling):
                found.append((item["offset"], match[1]))
        elif spelling.startswith(("[", "<:")):
            # (`[[gnu::mode(HI)]]`: the same attribute where Clang applies it; audit9 D3)
            from .c_layout import c23_gnu_attributes, _C23_DECLARATION_PLACES
            if item.get("place") in _C23_DECLARATION_PLACES:
                found.extend((item["offset"], a["args"].strip()) for a in c23_gnu_attributes(spelling)
                             if a["name"] == "mode" and a["args"] and re.fullmatch(r"\s*\w+\s*", a["args"]))
    return found


def _mode_type(words, mode):
    """The integer type of x86-64 Linux that ``mode(M)`` makes of the integer type ``words`` (None: not integer)."""
    parts = words.split()
    if not parts or any(p not in ("signed", "unsigned", "int", "short", "long", "char") for p in parts):
        return None
    base = {"QI": "char", "BYTE": "char", "HI": "short", "SI": "int", "DI": "long", "WORD": "long",
            "POINTER": "long", "TI": "__int128"}.get(mode.strip("_").upper())
    if base is None:
        return None
    unsigned = "unsigned" in parts
    if base == "char":
        return "unsigned char" if unsigned else "signed char"
    return ("unsigned " if unsigned else "") + base


def _inline_externally_visible(flags):
    """Clang's FunctionDecl::isInlineDefinitionExternallyVisible for a C function with an inline declaration
    (spec §12.7): ``flags`` = [(inline, extern, gnu_inline attribute, definition)] of its file-scope declarations in
    order.  With ``gnu_inline`` on the definition or a declaration before it (GNU89 semantics; an attribute is
    inherited by the later declarations), the definition is the external one unless it is `extern inline` and no
    declaration is `inline` without `extern`; otherwise (C99 / C17 6.7.4p7) it is when some declaration is not
    `inline` or is `extern`."""
    gnu = False
    definition = None
    for inline, extern, attribute, is_definition in flags:
        gnu = gnu or (attribute and inline)     # (handleGNUInlineAttr: ignored on a declaration not `inline`)
        if is_definition:
            definition = (inline, extern)
            break
    if gnu and definition is not None:
        if not (definition[0] and definition[1]):
            return True
        return any(inline and not extern for inline, extern, _, _ in flags)
    return any(not inline or extern for inline, extern, _, _ in flags)


def _attribute_names(extensions, effective=False):
    """[(offset, name)] of the GNU attributes the lexer dropped: ``__attribute__((weak, alias("x")))``
    gives weak and alias.  Names are normalized (``__weak__`` → ``weak``).  ``effective``: of a C23 list only the
    attributes Clang applies to the declaration (audit9 D3) - a ``gnu::`` / ``clang::`` one it knows
    (c_layout.c23_gnu_attributes) or a standard one, not after the specifiers - so that `[[weak]]` (unknown to
    Clang: ignored) is no weak declaration and `[[gnu::weak]]` is one."""
    found = []
    for item in extensions:
        spelling = item.get("spelling", "")
        c23 = re.match(r"(?:\[|<:)\s*(?:\[|<:)(.*)(?:\]|:>)\s*(?:\]|:>)$", spelling, re.S)
        if c23 and effective:
            from .c_layout import c23_gnu_attributes, _C23_DECLARATION_PLACES
            if item.get("place") not in _C23_DECLARATION_PLACES:
                continue
            names = [a["name"] for a in c23_gnu_attributes(spelling)]
            for part in c23[1].split(","):
                m = re.match(r"\s*(\w+)\s*(?:\(|$)", part)
                if m and m[1].strip("_") in ("deprecated", "maybe_unused", "nodiscard", "noreturn", "Noreturn",
                                             "fallthrough"):
                    names.append("noreturn" if m[1].strip("_") == "Noreturn" else m[1].strip("_"))
            found.extend((item["offset"], name) for name in names)
            continue
        if c23:
            # `[[deprecated, gnu::unused, _Noreturn]]` (C23 attributes, kept like the GNU ones: audit6 R7): the
            # name after a `scope::`; `_Noreturn` is noreturn
            inner = re.sub(r"\b\w+\s*:\s*:\s*", "", c23[1])
        elif not spelling.startswith("__attribute"):
            continue
        else:
            inner = spelling[spelling.find("(") + 1:spelling.rfind(")")]
            inner = inner[inner.find("(") + 1:inner.rfind(")")] if inner.startswith("(") else inner
        depth, start = 0, 0
        parts = []
        for position, char in enumerate(inner + ","):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 0:
                parts.append(inner[start:position])
                start = position + 1
        for part in parts:
            match = re.match(r"\s*([A-Za-z_]\w*)", part)
            if match:
                name = match[1]
                if name.startswith("__") and name.endswith("__") and len(name) > 4:
                    name = name[2:-2]
                if c23 and name == "_Noreturn":
                    name = "noreturn"
                found.append((item["offset"], name))
    return found


def _macro_record(macro, col):
    """A #define of a system header, as ``graph.graph["header_macros"]`` keeps it."""
    return {"name": macro.name, "params": macro.params, "body": macro.body, "function_like": macro.function_like,
            "file": macro.file, "line": macro.line, "col": col, "undef_at": getattr(macro, "undef_at", None),
            "variadic": bool(getattr(macro, "variadic", False))}


_TYPE_QUALS = {"const", "volatile", "restrict", "_Atomic"}
_TYPE_WORDS = {"void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "_Bool",
               "_Complex", "__int128"} | _TYPE_QUALS


def _calls_builtin(e):
    """A call of a builtin whose arguments only the builder checks (`__builtin_clz()`), or a compound literal
    whose elements may not fit (`(int){ 1, 2 }`, `(int){ sv }`), is in ``e``."""
    pending = [e]
    while pending:
        x = pending.pop()
        if isinstance(x, list):
            pending.extend(x)
        elif isinstance(x, dict):
            if x.get("type") == "CallExpression" and _BUILTIN.fullmatch(x["callee"].get("name") or "") \
                    and x["callee"]["name"] != "__builtin_choose_expr" \
                    or x.get("type") == "BuiltinExpression" and x.get("name") != "__builtin_offsetof":
                return True
            if x.get("type") == "CompoundLiteral" and not (
                    all(isinstance(item, dict) and item.get("type") == "NumericLiteral" for item in x.get("elements") or ())
                    and (x["target"].get("declarator") is not None or len(x.get("elements") or ()) < 2)):
                return True
            pending.extend(v for v in x.values() if isinstance(v, (dict, list)))
    return False


def _written_storage(storage):
    """static / extern / "" — the storage class a declaration is written with (register, auto and
    _Thread_local are not storage classes of the list)."""
    return "static" if "static" in storage else "extern" if "extern" in storage else ""


_LOC_KEYS = ("file", "line", "col", "end_line", "in_system_header", "from_macro", "variants", "text", "src_text",
             "src_text_exact")
_RECORDED_KEYS = ("spelling_file", "spelling_line", "spelling_col", "macro_stack", "macro_calls", "from_arg",
                  "provenance", "_tokens")


class _Loc(tuple):
    """A location tuple that may carry the recorded origin (``extra``)."""
    extra = None

    @property
    def in_system_header(self):
        """The place is in a system header (the checks that Clang does not report there ask; before audit 8 the
        attribute did not exist and every such check reported in system headers too)."""
        return bool(self[4])


def _set_loc(data, loc):
    for key, value in zip(_LOC_KEYS, loc):
        data[key] = value
    extra = getattr(loc, "extra", None)
    if extra:
        data.update(extra)


def _loc_of(data):
    loc = _Loc(tuple(data[key] for key in _LOC_KEYS))
    if "provenance" in data:
        loc.extra = {key: data[key] for key in _RECORDED_KEYS if key in data}
    return loc


_LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'')


def _balanced(text):
    text = _LITERAL.sub('""', text)
    return all(text.count(a) == text.count(b) for a, b in ("()", "[]", "{}"))


class _UnknownShape(Exception):
    """A type in an initializer cannot be laid out (unresolved / incomplete / non-constant length)."""


def _reordered(paths):
    """True unless every item initializes a later, non-overlapping subobject than the one before.

    A list of one item cannot be reordered, whatever its designator."""
    if len(paths) <= 1:
        return False
    for before, after in zip(paths, paths[1:]):
        if before is None or after is None:
            return True
        if not before < after or after[:len(before)] == before or before[:len(after)] == after:
            return True
    return paths[:1] == [None]


def _vla_outward(dims):
    """Array lengths with Clang's rule for an element that is a variable length array: the array of it is one too
    (Sema::BuildArrayType: an element type of no constant size makes a VariableArrayType, whatever the bound —
    `int b[3][m]` has the lengths ['?', '?']); an outer `[]` stays incomplete."""
    last = max((i for i, d in enumerate(dims) if d == "?"), default=-1)
    return [("?" if isinstance(d, int) and i < last else d) for i, d in enumerate(dims)]


def sum_masks(masks, variables):
    total = 0
    for var in variables:
        total |= masks[var]
    return total


def _number(raw):
    """The ``value`` of a Num node: an integer literal's value, a floating literal's nearest double (infinity
    when it is beyond double's range, as a decimal one: `0x1p1024`, `0x1p16000Q`), or None."""
    text = raw.rstrip("uUlL")
    try:
        if text[:2] in ("0x", "0X"):
            if "." in text or "p" in text.lower():
                try:
                    return float.fromhex(raw.rstrip("fFlLqQ"))
                except OverflowError:
                    return math.inf
            return int(text, 16)
        if text[:2] in ("0b", "0B"):
            return int(text, 2)
        if re.fullmatch(r"0[0-7]*", text):
            return int(text, 8)
        if re.fullmatch(r"\d+", text):
            return int(text)
        return float(raw.rstrip("fFlLqQ"))
    except ValueError:
        return None


_ESCAPES = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, "'": 39, '"': 34, "a": 7, "b": 8, "f": 12, "v": 11, "?": 63}


def _character(raw):
    body = raw[raw.index("'") + 1:-1]
    if len(body) == 1:
        return ord(body)
    if body.startswith("\\"):
        rest = body[1:]
        if re.fullmatch(r"[0-7]{1,3}", rest):
            return int(rest, 8)
        if rest[:1] == "x" and re.fullmatch(r"x[0-9a-fA-F]+", rest):
            return int(rest[1:], 16)
        if len(rest) == 1 and rest in _ESCAPES:
            return _ESCAPES[rest]
    return None


def build_c_graph(unit, root=None, token_spans=False):
    """One translation unit → ``nx.MultiDiGraph`` (spec §5, §6).

    ``token_spans`` (recorded provenance only): keep, in ``g.graph["token_spans"]``, the preprocessed-token
    range each node's location came from (used by graph.variants).

    Deep trees (thousands of terms or `else if` links, as Clang 18 accepts) are walked with a large stack
    (``py_deep.call_deep``, spec §12.1): never a RecursionError."""
    from .py_deep import call_deep

    def build():
        builder = CGraphBuilder(unit, root)
        builder.keep_token_spans = token_spans
        try:
            g = builder.build()
        finally:
            if builder.prototype_bodies and builder.check_on:
                # (the tags the parameters of a prototype define make no nodes: what is wrong in their bodies is looked
                # for in a second builder, whose errors come in Clang's order; spec 12.22.24 L5)
                collected = getattr(unit, "collected_semantic", None)
                if collected is not None:
                    del collected[:]
                again = CGraphBuilder(unit, root)
                again.define_bodies = True
                again.build()
        from .c_indirect import resolve_indirect
        resolve_indirect(g)
        return g
    return call_deep(build)


# -- validation -----------------------------------------------------------------
_EDGE_REQUIRED = {M.AST: ("role", "index"), M.CFG: ("branch",), M.REF: ("access",), M.DFG: ("var",),
                  M.CALL_LAYER: ("certainty",), M.TYPE_LAYER: ("relation",), M.INCLUDE: ("line",)}


def validate_graph(g):
    """Every node has the common attributes with a file and a line ≥ 1; every edge has a known layer."""
    problems = []
    kinds = set(M.NODE_KINDS)
    for node, data in g.nodes(data=True):
        missing = [name for name in M.COMMON_ATTRS if name not in data]
        if missing:
            problems.append(f"{node}: missing {', '.join(missing)}")
            continue
        if data["kind"] not in kinds:
            problems.append(f"{node}: unknown kind {data['kind']!r}")
        if not isinstance(data["file"], str) or not data["file"]:
            problems.append(f"{node}: no file")
        if not isinstance(data["line"], int) or data["line"] < 1:
            problems.append(f"{node}: no line ({data['line']!r})")
    for u, v, data in g.edges(data=True):
        layer = data.get("layer")
        if layer not in _EDGE_REQUIRED:
            problems.append(f"{u} -> {v}: unknown layer {layer!r}")
            continue
        missing = [name for name in _EDGE_REQUIRED[layer] if name not in data]
        if missing:
            problems.append(f"{u} -> {v} ({layer}): missing {', '.join(missing)}")
    return problems
