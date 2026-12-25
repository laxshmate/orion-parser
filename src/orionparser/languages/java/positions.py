"""Source ranges of the Java AST (docs/specs/java-property-graph-spec.md 5.2).

The grammar actions are not changed: `positioned_actions` wraps every production action, records the span of the
right-hand side beside the grammar symbols, and a hook per action (`Placer`, a method with the action's name) adds what
the span alone cannot tell: nodes made inside an action, and the ranges of names and types that the tree keeps as
strings.  Nothing is written into a node during the parse, because some actions compare nodes; `Placer.attach` writes
the keys into the finished tree.

Keys, on every node and on the two untyped dicts (`segments` entries, annotation element pairs):

- `range`: `[start, end]`, UTF-16 offsets into the file as written, end exclusive
- `loc`: `{"line", "col", "end_line", "end_col"}`, 1-based, columns in code points, the end is the last character
- `nameRange`: the declared name (labels included)
- `ranges`: `{field: ranges}` for what the tree holds as strings, counts or bare lists (see `Placer`)
- `docRange`: the `/** ... */` before a declaration
"""
from bisect import bisect_right

POSITION_KEYS = frozenset({"range", "loc", "nameRange", "ranges", "docRange"})


def without_positions(tree):
    """A copy of a tree (or a part of one) with the grammar's fields only."""
    result = [None]
    stack = [(result, 0, tree)]
    while stack:
        into, key, value = stack.pop()
        if value.__class__ is dict:
            into[key] = copy = dict.fromkeys(k for k in value if k not in POSITION_KEYS)
            stack.extend((copy, k, value[k]) for k in copy)
        elif value.__class__ is list:
            into[key] = copy = [None] * len(value)
            stack.extend((copy, i, item) for i, item in enumerate(value))
        else:
            into[key] = value
    return result[0]


class SourceMap:
    """Line, column and UTF-16 offset of the characters of one file."""

    def __init__(self, raw, line_starts):
        self.length = len(raw)
        self.line_starts = line_starts
        self.units = None                      # code point index -> UTF-16 offset; None: the same number
        if raw and max(raw) > "\uffff":
            units, at = [], 0
            for c in raw:
                units.append(at)
                at += 2 if c > "\uffff" else 1
            units.append(at)
            self.units = units

    def range(self, span):
        units = self.units
        return [span[0], span[1]] if units is None else [units[span[0]], units[span[1]]]

    def loc(self, span):
        starts = self.line_starts
        start, last = span[0], span[1] - 1
        if last < start:
            last = start
        line = bisect_right(starts, start)
        end_line = line if line == len(starts) or last < starts[line] else bisect_right(starts, last)
        return {"line": line, "col": start - starts[line-1] + 1,
                "end_line": end_line, "end_col": last - starts[end_line-1] + 1}


def _join(first, last):
    return first.span[0], last.span[1]


class Placer:
    """Spans of one parse.

    `nodes`: id -> (node, start, end); the node is kept so that an id is never reused.
    `names`: id -> span of the declared name.  `fields`: id -> {field: places}, where places is

    - a tuple of segment spans for one name (`a.b.c` has three),
    - a list for a list field, one entry per item, None where the item is a node of its own,
    - a list of bracket pairs for `dimensions`, and one span for `members`, `body`, `variadic`, `diamond`,
      `onDemand`, `static`, `open`.

    A grammar symbol whose value is such a string or list carries the places as `symbol.at`.
    """

    def __init__(self):
        self.nodes, self.names, self.fields = {}, {}, {}

    def clear(self):
        self.nodes.clear()
        self.names.clear()
        self.fields.clear()

    # -- recording

    def node(self, node, span):
        self.nodes[id(node)] = (node, span[0], span[1])

    def widen(self, node, end):
        known = self.nodes[id(node)]
        if end > known[2]:
            self.nodes[id(node)] = (node, known[1], end)

    def put(self, node, field, places):
        """Ranges of a field; nothing is kept for an empty or node-only field."""
        if places and (places.__class__ is not list or any(place is not None for place in places)):
            self.fields.setdefault(id(node), {})[field] = places

    def name_node(self, node, symbol):
        """A NameExpression or Type an action made from a `name` symbol (or a PRIMITIVE token)."""
        self.node(node, symbol.span)
        self.put(node, "name", _places(symbol))

    def carry(self, node, old):
        """`node` is a copy of `old` made by an action."""
        if id(old) in self.names:
            self.names[id(node)] = self.names[id(old)]
        if id(old) in self.fields:
            self.fields[id(node)] = {**self.fields[id(old)], **self.fields.get(id(node), {})}

    def attach(self, tree, source):
        """Write the position keys into the finished tree."""
        places = SourceMap(source.raw, source.line_starts)
        to_range, loc, docs = places.range, places.loc, source.docs
        # The unit runs from its first token to the end of its last one; without a token it is empty, at the end.
        end = len(source.raw)
        self.nodes[id(tree)] = (tree, end, end) if source.first is None else (tree, source.first, source.last)
        for node, start, end in self.nodes.values():
            span = (start, end)
            node["range"] = to_range(span)
            node["loc"] = loc(span)
            if start in docs and node.get("type") in _DOCUMENTED:
                node["docRange"] = to_range(docs[start])
        # javac gives the comment before the first token to the package or module declaration, else to the first type
        # declaration when there is no import (even past stray semicolons), else to the unit.
        first = docs.get(len(source.raw) if source.first is None else source.first)
        if first is not None and tree["package"] is None and tree["module"] is None:
            types = [node for node in tree["declarations"] if node["type"] != "EmptyDeclaration"]
            if tree["imports"] or not types:
                tree["docRange"] = to_range(first)
            else:
                types[0]["docRange"] = to_range(first)
        elif first is None and tree["declarations"] and tree["declarations"][0]["type"] == "EmptyDeclaration" \
                and tree["package"] is None and not tree["imports"]:
            for node in tree["declarations"]:
                if node["type"] != "EmptyDeclaration":
                    node.pop("docRange", None)
                    break
        nodes = self.nodes
        for key, span in self.names.items():
            nodes[key][0]["nameRange"] = to_range(span)

        def convert(places):
            if places is None:
                return None
            return to_range(places) if places[0].__class__ is int else [convert(place) for place in places]

        for key, fields in self.fields.items():
            if key in nodes:
                nodes[key][0]["ranges"] = {field: convert(value) for field, value in fields.items()}

    # -- lists and strings: `at` of the result

    def p_name(self, p, value):
        s = p.slice
        s[0].at = (s[1].span,) if len(s) == 2 else (*s[1].at, s[3].span)

    def _same(self, p, value):
        s = p.slice
        s[0].at = _places(s[1])

    p_reference = p_ref_member = _same

    def _list(self, p, value):
        """x : item | x item | x ',' item | empty"""
        s = p.slice
        if len(s) == 2:
            s[0].at = [] if s[1].type == "empty" else [_places(s[1])]
        else:
            s[1].at.append(_places(s[-1]))
            s[0].at = s[1].at

    p_prefix = p_names = p_reference_list = p_requires_modifiers = p_catch_types = _list
    p_parameter_modifiers = p_local_class_modifiers = _list

    def _clause(self, p, value):
        """x : empty | KEYWORD list"""
        s = p.slice
        s[0].at = None if len(s) == 2 else s[2].at

    p_permits = p_name_clause = p_targets = _clause

    def p_class_extends(self, p, value):
        s = p.slice
        s[0].at = None if len(s) == 2 else [_places(s[2])]

    def p_dims(self, p, value):
        s = p.slice
        s[0].at = getattr(s[1], "at", None)

    def p_nonempty_dims(self, p, value):
        s = p.slice
        s[0].at = [*(s[1].at if s[1].type == "nonempty_dims" else ()), s[-1].span]

    # -- compilation units and modules

    def p_item(self, p, value):
        s = p.slice
        if len(s) > 2:
            name = next(symbol for symbol in s if symbol.type == "name")
            self.names[id(value)] = name.span
            self.put(value, "name", name.at)
            if s[2].type in ("static_opt", "open_opt"):
                self.put(value, "static" if s[1].type == "IMPORT" else "open", s[2].span)
            if len(s) == 7 and s[5].type == "*":
                self.put(value, "onDemand", s[5].span)

    def p_directive(self, p, value):
        s = p.slice
        if s[1].type == "REQUIRES":
            self.put(value, "name", s[3].at)
            self.put(value, "modifiers", s[2].at)
            return
        self.put(value, "name", s[2].at)
        if s[1].type == "PROVIDES":
            self.put(value, "implementations", s[4].at)
        elif s[1].type != "USES":
            self.put(value, "targets", s[3].at)

    # -- types declared

    def p_type_declaration(self, p, value):
        s = p.slice
        self.carry(value, s[2].value)
        self.put(value, "modifiers", s[1].at)

    def p_local_type(self, p, value):
        if len(p.slice) == 3:
            self.p_type_declaration(p, value)

    def _type_body(self, p, value):
        s = p.slice
        name = 3 if s[1].type == "@" else 2
        self.names[id(value)] = s[name].span
        for symbol in s:
            field = _HEADER.get(symbol.type)
            if field is not None:
                self.put(value, field, symbol.at)
        opening = next(i for i in range(name, len(s)) if s[i].type == "{")
        self.put(value, "members", _join(s[opening], s[-1]))

    p_normal_type = p_record_base = p_enum_base = p_annotation_declaration = _type_body

    def p_record_header(self, p, value):
        for component, parameter in zip(value, p.slice[2].value):
            self.nodes[id(component)] = (component, *self.nodes[id(parameter)][1:])
            self.carry(component, parameter)

    def p_type_parameter(self, p, value):
        s = p.slice
        self.names[id(value)] = s[1 if s[1].type == "IDENT" else 2].span
        if s[-1].type == "bounds":
            self.put(value, "bounds", s[-1].at)

    def p_enum_constant(self, p, value):
        s = p.slice
        self.names[id(value)] = s[2].span
        if value["body"] is not None:
            self.put(value, "body", s[4].span)

    # -- members

    def p_member(self, p, value):
        s = p.slice
        if len(s) == 2:
            return
        if len(s) == 3:                        # initializer
            self.put(value, "static", s[1].span)
            return
        self.put(value, "modifiers", s[1].at)
        if len(s) > 5:
            for index, symbol in enumerate(s):
                if symbol.type == "(":
                    self.names[id(value)] = s[index-1].span
                elif symbol.type == "VOID":
                    self.put(value, "returnType", (symbol.span,))
                elif symbol.type == "throws_opt":
                    self.put(value, "throws", symbol.at)
                elif symbol.type == "dims":
                    self.put(value, "dimensions", symbol.at)
        elif len(s) == 4:
            self.names[id(value)] = s[2].span

    def p_annotation_member(self, p, value):
        s = p.slice
        if len(s) == 2:
            return
        self.put(value, "modifiers", s[1].at)
        if len(s) == 9:
            self.names[id(value)] = s[3].span
            self.put(value, "dimensions", s[6].at)

    def p_receiver_parameter(self, p, value):
        s = p.slice
        qualified = s[-2].type == "."
        self.names[id(value)] = _join(s[-3] if qualified else s[-1], s[-1])
        if qualified:
            self.put(value, "qualifier", (s[-3].span,))

    def p_parameter(self, p, value):
        s = p.slice
        if s[1].type == "parameter_modifiers":
            self.put(value, "modifiers", s[1].at)
        if s[-2].type == "ELLIPSIS":
            self.names[id(value)] = s[-1].span
            self.put(value, "variadic", s[-2].span)
        else:
            self.names[id(value)] = s[-2].span
            self.put(value, "dimensions", s[-1].at)

    def p_variable(self, p, value):
        s = p.slice
        self.names[id(value)] = s[1].span
        self.put(value, "dimensions", s[2].at)

    def p_local_declaration(self, p, value):
        if len(p.slice) == 4:
            self.put(value, "modifiers", p.slice[1].at)

    def p_catch_parameter(self, p, value):
        s = p.slice
        self.names[id(value)] = s[-2].span
        self.put(value, "types", s[-3].at)
        self.put(value, "dimensions", s[-1].at)
        if len(s) == 5:
            self.put(value, "modifiers", s[1].at)

    # -- types and annotations

    def p_type(self, p, value):
        s = p.slice
        if s[1].value.__class__ is str:
            self.put(value, "name", _places(s[1]))
        else:
            self.carry(value, s[1].value)
        self.put(value, "dimensions", s[2].at)

    def _segments(self, node, symbol):
        """The entries of `segments` an action made from a `name`."""
        self.put(node, "name", symbol.at)
        for segment, span in zip(node["segments"], symbol.at):
            self.node(segment, span)
            self.names[id(segment)] = span

    def p_parameterized(self, p, value):
        s = p.slice
        if s[1].type == "name":
            self._segments(value, s[1])
        segment, end = value["segments"][-1], s[-1].span[1]
        if len(s) == 3:
            self.widen(segment, end)
        else:
            ident = s[4 if s[3].type == "type_annotations" else 3]
            self.node(segment, (s[3].span[0], end))
            self.names[id(segment)] = ident.span
            fields = self.fields[id(value)]
            fields["name"] = (*fields["name"], ident.span)
        self.widen(value, end)

    def p_diamond_type(self, p, value):
        s = p.slice
        if len(s) == 4:
            s[0].at = s[1].at
        else:
            if s[1].type == "name":
                self._segments(value, s[1])
            segment, ident = value["segments"][-1], s[-3]
            self.node(segment, (s[3].span[0], s[-1].span[1]))
            self.names[id(segment)] = ident.span
            fields = self.fields[id(value)]
            fields["name"] = (*fields["name"], ident.span)
            self.widen(value, s[-1].span[1])
        s[0].diamond = _join(s[-2], s[-1])

    def _annotated(self, p, value):
        s = p.slice
        if len(s) == 2:
            s[0].at = _places(s[1])
            return
        s[0].at = None
        if s[2].value.__class__ is str:
            self.put(value, "name", _places(s[2]))
        else:
            self.carry(value, s[2].value)

    p_annotated_type = p_array_element_type = _annotated

    def p_type_argument(self, p, value):
        if len(p.slice) == 3:
            self.carry(value, p.slice[2].value)

    def p_annotation(self, p, value):
        self.put(value, "name", p.slice[2].at)

    def p_annotation_pair(self, p, value):
        self.names[id(value)] = p.slice[1].span

    # -- statements

    def p_block_items(self, p, value):
        if len(p.slice) == 4:
            self.widen(p.slice[2].value, p.slice[3].span[1])

    def p_label(self, p, value):
        self.names[id(value)] = p.slice[1].span

    def p_jump(self, p, value):
        if len(p.slice) == 4:
            self.put(value, "label", (p.slice[2].span,))

    def p_switch_entries(self, p, value):
        if len(p.slice) == 3:
            self.widen(value[-1], p.slice[2].span[1])

    def p_switch_entry(self, p, value):
        s = p.slice
        if len(s) == 6:
            self.node(value["body"], _join(s[3], s[5]))

    def p_constructor_invocation(self, p, value):
        s = p.slice
        if len(s) == 2:
            return
        self.put(value, "target", (s[-5].span,))
        if s[2].type == "name":
            self.name_node(value["qualifier"], s[2])

    # -- expressions

    def p_lambda(self, p, value):
        s = p.slice
        if len(s) == 4:
            parameter, = value["parameters"]
            self.node(parameter, s[1].span)
            self.names[id(parameter)] = s[1].span

    def p_inferred_parameters(self, p, value):
        span = p.slice[-1].span
        self.node(value[-1], span)
        self.names[id(value[-1])] = span

    def p_intersection_cast(self, p, value):
        s = p.slice
        self.node(value["target"], _join(s[2], s[4]))
        self.put(value["target"], "bounds", [_places(s[2]), *s[4].at])

    def p_annotated_method_reference(self, p, value):
        s = p.slice
        qualifier = value["qualifier"]
        dims = s[3].type == "nonempty_dims"
        self.node(qualifier, _join(s[1], s[3] if dims else s[2]))
        if s[2].value.__class__ is str:
            self.put(qualifier, "name", _places(s[2]))
        else:
            self.carry(qualifier, s[2].value)
        if dims:
            self.put(qualifier, "dimensions", s[3].at)
        self.put(value, "name", _places(s[-1]))

    def p_method_reference(self, p, value):
        s = p.slice
        self.put(value, "name", _places(s[-1]))
        kind, qualifier = s[1].type, value["qualifier"]
        if kind == "primary":
            return
        if kind == "SUPER":
            self.node(qualifier, s[1].span)
        elif len(s) == 7:
            self.node(qualifier, _join(s[1], s[3]))
            self.put(qualifier, "qualifier", s[1].at)
        else:
            dims = s[2].type == "nonempty_dims"
            self.node(qualifier, _join(s[1], s[2] if dims else s[1]))
            if kind == "parameterized":
                self.carry(qualifier, s[1].value)
            else:
                self.put(qualifier, "name", _places(s[1]))
            if dims:
                self.put(qualifier, "dimensions", s[2].at)

    def p_instanceof(self, p, value):
        s = p.slice
        if len(s) == 5:                        # `x instanceof @A T`
            self.node(value["test"], _join(s[3], s[4]))
            self.carry(value["test"], s[4].value)

    def p_pattern(self, p, value):
        if len(p.slice) == 6:
            self.put(value, "modifiers", p.slice[1].at)

    def p_unary(self, p, value):
        s = p.slice
        if s[-1].type == "LIMIT_NUMBER":
            self.node(value["operand"], s[2].span)

    def p_postfix(self, p, value):
        s = p.slice
        if s[1].type == "name":
            self.put(value, "name", s[1].at)

    def p_primary(self, p, value):
        s = p.slice
        kind = s[1].type
        if kind == "new_class":
            if len(s) == 5:
                self.widen(value, s[4].span[1])
                self.put(value, "members", _join(s[2], s[4]))
        elif kind == "name":
            if s[2].type == "(":
                self.put(value, "name", s[1].at)
            else:
                self.name_node(value["array"], s[1])
        elif len(s) > 3 and s[2].type == ".":
            self.put(value, "name", (s[3].span,))

    def p_new_type(self, p, value):
        s = p.slice
        s[0].at, s[0].diamond = None, getattr(s[-1], "diamond", None)
        node = value[0]
        if len(s) == 2:
            s[0].at = _places(s[1])
        else:
            self.node(node, _join(s[1], s[2]))
            if s[2].value.__class__ is str:
                self.put(node, "name", s[2].at)
            else:
                self.carry(node, s[2].value)

    def p_new_class(self, p, value):
        new_type = p.slice[-4]
        self.put(value, "name", new_type.at)
        self.put(value, "diamond", new_type.diamond)

    def p_new_start(self, p, value):
        s = p.slice
        if len(s) > 2 and s[1].type == "name":
            self.name_node(value, s[1])

    def p_new_array(self, p, value):
        self.put(value, "elementType", p.slice[2].at)

    def p_class_literal(self, p, value):
        s = p.slice
        self.put(value, "name", _places(s[1]))
        self.put(value, "dimensions", getattr(s[2], "at", None))

    def p_explicit_invocation(self, p, value):
        s = p.slice
        self.put(value, "name", (s[4].span,))
        if s[1].type == "name":
            self.name_node(value["receiver"], s[1])

    def p_qualified_this(self, p, value):
        self.put(value, "qualifier", p.slice[1].at)

    def p_super_access(self, p, value):
        s = p.slice
        qualified = s[1].type == "name"
        receiver = value["receiver"]
        self.node(receiver, _join(s[1], s[3 if qualified else 1]))
        if qualified:
            self.put(receiver, "qualifier", s[1].at)
        ident = 5 if qualified else 3
        self.put(value, "name", (s[ident + (s[ident].type == "type_arguments")].span,))


_HEADER = {"class_extends": "extends", "interface_extends": "extends", "interfaces": "implements", "permits_opt": "permits"}
_DOCUMENTED = frozenset("""PackageDeclaration ModuleDeclaration ClassDeclaration InterfaceDeclaration EnumDeclaration
RecordDeclaration AnnotationInterfaceDeclaration FieldDeclaration MethodDeclaration ConstructorDeclaration
CompactConstructorDeclaration AnnotationElement EnumConstant""".split())

# Actions that only hand their one symbol up when the production has length 1.
_UNIT_COPIES = frozenset("p_binary p_unary p_conditional p_expression p_variable_initializer p_lambda_body p_expression_opt".split())


def _places(symbol):
    """Places of a symbol whose value is a string, None for a node."""
    if symbol.value.__class__ is not str:
        return None
    at = getattr(symbol, "at", None)
    return (symbol.span,) if at is None else at


def p_copy_up(p):
    """Named like an action: tools/conformance/ply_trace.py collects the reductions by that."""
    s = p.slice
    s[0].value, s[0].span = s[1].value, s[1].span


def _wrap(action, length, nodes, hook):
    if length == 1:
        def reduce_one(p):
            action(p)
            symbols = p.slice
            result, child = symbols[0], symbols[1]
            span = result.span = child.span
            value = result.value
            if value.__class__ is dict and value is not child.value and span is not None:
                nodes[id(value)] = (value, span[0], span[1])
            if hook is not None:
                hook(p, value)
        return reduce_one

    def reduce(p):
        action(p)
        symbols = p.slice
        for symbol in symbols[1:]:
            if symbol.span is not None:
                start = symbol.span[0]
                break
        else:
            symbols[0].span = None
            if hook is not None:
                hook(p, symbols[0].value)
            return
        i = -1
        while symbols[i].span is None:
            i -= 1
        end = symbols[i].span[1]
        result = symbols[0]
        result.span = (start, end)
        value = result.value
        if value.__class__ is dict and id(value) not in nodes:
            nodes[id(value)] = (value, start, end)
        if hook is not None:
            hook(p, value)
    return reduce


def p_empty(p):
    p.slice[0].value = p.slice[0].span = None


def positioned_actions(productions, placer):
    """The production actions with position recording, in the order of `productions`."""
    result = []
    for production in productions:
        action = production.callable
        if action is None:
            result.append(None)
        elif not production.len:
            result.append(p_empty)
        elif production.len == 1 and (production.func in _UNIT_COPIES
                                      or production.func == "p_postfix" and production.prod == ("primary",)):
            result.append(p_copy_up)
        else:
            result.append(_wrap(action, production.len, placer.nodes, getattr(placer, production.func, None)))
    return result
