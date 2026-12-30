"""Whether the two parsers of TypeScript in Orion read a file in the same way, without any other parser.

``reader.py`` decides whether a file is accepted, and the PLY grammar builds its tree.  When the grammar understands an accepted
file in another way than the reader, the file is rejected without a number, or its tree is wrong.  This check records the nodes
that the reader has finished, with their kinds and ranges, and compares them with those of the tree.

    python check_ts_two_parsers.py FILE...            files of TypeScript
    python check_ts_two_parsers.py --random SEED N    N inputs from the grammar of random_typescript.py
    python check_ts_two_parsers.py --cases FILE       lines of JSON with "name" and "source"
"""
import argparse
from bisect import bisect_left
import collections
import json
from pathlib import Path
import re
import sys

from orionparser.languages.javascript.pipeline import SourceSyntaxError
from orionparser.languages.typescript import pipeline as pipeline_module, reader as reader_module

# The kinds of the reader with the types that a tree can have for them.
KINDS = {
    "Arrow": "ArrowFunctionExpression", "Call": "CallExpression ImportExpression", "New": "NewExpression", "Property": "MemberExpression MetaProperty JSXMemberExpression",
    "Element": "MemberExpression", "Conditional": "ConditionalExpression", "As": "TSAsExpression TSSatisfiesExpression",
    "Binary": "BinaryExpression LogicalExpression AssignmentExpression AssignmentPattern SequenceExpression",
    "Unary": "UnaryExpression UpdateExpression", "Postfix": "UpdateExpression", "Await": "AwaitExpression", "Yield": "YieldExpression",
    "Tagged": "TaggedTemplateExpression", "NonNull": "TSNonNullExpression", "Assertion": "TSTypeAssertion", "Template": "TemplateLiteral",
    "Array": "ArrayExpression ArrayPattern", "Object": "ObjectExpression ObjectPattern", "FunctionExpression": "FunctionExpression",
    "ClassExpression": "ClassExpression", "MetaProperty": "MetaProperty", "Jsx": "JSXElement JSXFragment",
    "ConditionalType": "TSConditionalType", "TypeOperator": "TSTypeOperator", "Infer": "TSInferType", "TypeReference": "TSTypeReference",
    "TypeQuery": "TSTypeQuery", "ImportType": "TSImportType TSTypeQuery", "TypeLiteral": "TSTypeLiteral", "Tuple": "TSTupleType", "MappedType": "TSMappedType",
    "FunctionType": "TSFunctionType", "ConstructorType": "TSConstructorType", "Union": "TSUnionType TSIntersectionType",
    "LiteralType": "TSLiteralType UnaryExpression", "NullableType": "TSJSDocNullableType TSJSDocUnknownType", "NonNullableType": "TSJSDocNonNullableType",
    "Class": "ClassDeclaration", "Function": "FunctionDeclaration TSDeclareFunction", "ThisType": "TSTypePredicate TSThisType", "Predicate": "TSTypePredicate", "Asserts": "TSTypePredicate", "TemplateType": "TSTemplateLiteralType", "PostfixType": "TSArrayType TSIndexedAccessType TSOptionalType TSJSDocNullableType TSJSDocNonNullableType",
    "TypeParameter": "TSTypeParameter", "IndexSignature": "TSIndexSignature",
    "If": "IfStatement", "Do": "DoWhileStatement", "While": "WhileStatement", "For": "ForStatement ForInStatement ForOfStatement",
    "Jump": "BreakStatement ContinueStatement", "Return": "ReturnStatement", "With": "WithStatement", "Switch": "SwitchStatement", "Clause": "SwitchCase",
    "Throw": "ThrowStatement", "Try": "TryStatement", "Debugger": "DebuggerStatement", "Labeled": "LabeledStatement", "Empty": "EmptyStatement",
    "ExpressionStatement": "ExpressionStatement", "StaticBlock": "StaticBlock", "Declarator": "VariableDeclarator",
    "Interface": "TSInterfaceDeclaration", "TypeAlias": "TSTypeAliasDeclaration", "Enum": "TSEnumDeclaration", "EnumMember": "TSEnumMember",
    "ImportEquals": "TSImportEqualsDeclaration", "Import": "ImportDeclaration", "NamespaceExport": "TSNamespaceExportDeclaration",
}
KINDS = {kind: frozenset(types.split()) for kind, types in KINDS.items()}
# The reader has no nodes of its own for these, or has them with another range.
UNCHECKED = frozenset("JSXMemberExpression TSThisType TSLiteralType FunctionExpression TemplateLiteral TSTypeParameter AssignmentPattern ObjectPattern ArrayPattern TSImportType".split())
OTHER = {name for types in KINDS.values() for name in types}
# With "export" before them they start at different places.
ONLY_ENDS = {"Class", "ClassDeclaration", "Function", "FunctionDeclaration", "TSDeclareFunction", "Interface", "TypeAlias", "Enum", "TSInterfaceDeclaration", "TSTypeAliasDeclaration", "TSEnumDeclaration", "ImportEquals", "TSImportEqualsDeclaration"}
_NO_BRACKET = re.compile(r"(?:[\w$\\\s]|/\*[\s\S]*?\*/|//.*)*\.\.\.")


class RecordingReader(reader_module.Reader):
    """The reader with a record of the nodes, which is taken back together with everything else."""
    active = None

    def __init__(self, text, **options):
        super().__init__(text, **options)
        self.behind = -1    # where the name of the parameter starts, or its "..."
        self.nodes, self.bases, self.heritage_word = [], None, None
        self.records = *self.records, self.nodes

    def statement(self):
        RecordingReader.active = self
        return super().statement()

    def class_like(self, pos, modifiers, kind):
        kept, self.bases = self.bases, set()
        result = super().class_like(pos, modifiers, kind)
        self.bases = kept
        return result

    def interface(self, pos):
        kept, self.bases = self.bases, None
        result = super().interface(pos)
        self.bases = kept
        return result

    def heritage_clause(self):
        """The reference keeps the first base of a class, the first list of interfaces, and the bases of an interface."""
        self.heritage_word, pos, bases = self.tok, self.full, self.bases
        result = super().heritage_clause()
        if bases is not None and self.text.startswith("extends", self.after_trivia(pos)):
            bases.add("extends")
        if self.text.startswith("implements", self.after_trivia(pos)):
            if bases is None or "implements" in bases:
                self.finish("Dropped", pos)
            else:
                bases.add("implements")
        return result

    def heritage_type(self):
        clause, bases, pos = self.heritage_word, self.bases, self.full
        result = super().heritage_type()
        self.heritage_word, self.bases = clause, bases
        if clause == "extends" and bases is not None:
            if "extends" in bases:
                self.finish("Dropped", pos)
            bases.add("extends")    # also before a second clause
        return result

    def field(self, pos, modifiers, name, question):
        """The reference drops the value of an abstract property."""
        start = self.full
        result = super().field(pos, modifiers, name, question)
        if modifiers is not None and "abstract" in modifiers.kinds:
            self.finish("Dropped value", start)
        return result

    def initializer(self):
        start = self.full
        result = super().initializer()
        if result is not None:
            self.finish("Value", start)
        return result

    def parameter(self, outer_await, certain=True, in_async=0):
        """The reference has no place for the value of a rest parameter."""
        outer, self.behind = self.behind, None
        result = super().parameter(outer_await, certain, in_async)
        self.behind, pos = outer, self.behind
        if result is not None and pos is not None and _NO_BRACKET.match(self.text, pos):
            self.finish("Dropped value", pos)
        return result

    def modifiers(self, *arguments, **options):
        kept = self.behind
        result = super().modifiers(*arguments, **options)
        self.behind = self.start if kept is None else kept
        return result

    def decorator(self, modifiers):
        pos = self.full
        found = super().decorator(modifiers)
        if found:
            self.finish("Decorator", pos)
        return found


class RecordingReadings(reader_module.TwoReadings):
    """It keeps which nodes belong to which statement of the first reading, and to which part that is read again."""

    def __init__(self, text, **options):
        super().__init__(text, **options)
        self.of_rows, self.of_regions = [], {}

    def more(self):
        before = len(self.first.nodes)
        result = super().more()
        if len(self.rows) > len(self.of_rows):
            self.of_rows.append(self.first.nodes[before:])
        return result

    def read_region(self, start, position):
        del self.again.nodes[:]
        result = super().read_region(start, position)
        self.of_regions[start] = list(self.again.nodes)
        return result

    def nodes(self, parts):
        for kind, first, last in parts:
            if kind == "again":
                yield from self.of_regions[first]
            else:
                for nodes in self.of_rows[first:last]:
                    yield from nodes


def record():
    """Put the recording classes in the place of the ordinary ones."""
    plain = reader_module.Node

    def node(kind, pos, end, flags=0, more=None):
        made = plain(kind, pos, end, flags, more)
        if RecordingReader.active is not None:
            RecordingReader.active.nodes.append(made)
        return made

    reader_module.Node, reader_module.Reader, pipeline_module.TwoReadings = node, RecordingReader, RecordingReadings


def compare(name, source):
    """None for a file that the reader rejects, or the differences: (what, kind, start, end)."""
    RecordingReader.active = None
    pipeline = pipeline_module.TypeScriptPipeline(name)
    pipeline.ast_shape = "estree"
    kept = []
    read = pipeline._read

    def reading(text):
        kept.append(read(text))
        return kept[0]

    pipeline._read = reading
    try:
        tree = pipeline.parse(source)
    except SourceSyntaxError as error:
        if not kept or kept[0][0] is not None:
            return None
        return [("the grammar rejects it", str(error), error.offset, error.offset)]
    _, parts, readings = kept[0]
    first = readings.first
    nodes, types, decorators, shown, dropped = set(), collections.defaultdict(set), set(), set(), set()

    # The tree counts in units of UTF-16.
    wide = [offset for offset, char in enumerate(source) if ord(char) > 0xffff]
    values, abstract = [], []

    def place(kind, start, end):
        return (-1 if kind in ONLY_ENDS else start), end

    for node in readings.nodes(parts):
        if node.pos >= 0:
            start, end = min(first.after_trivia(node.pos), node.end), node.end
            text = source[start:end]
            if wide:
                start, end = start + bisect_left(wide, start), end + bisect_left(wide, end)
            if node.kind == "Decorator":
                decorators.add((start, end))
            elif node.kind == "Dropped":
                dropped.add((start, end))
            elif node.kind == "Value":
                values.append((start, end))
            elif node.kind == "Dropped value":
                abstract.append((start, end))
            elif node.kind in KINDS and text not in {"import", "import.defer"}:
                nodes.add((node.kind, start, end, node.end))
    pending, found = [tree["body"]], []
    while pending:
        item = pending.pop()
        if item.__class__ is list:
            pending.extend(item)
        elif item.__class__ is dict:
            if "type" in item and "range" not in item:
                found.append(("without a place", item["type"], 0, 0))
                item["range"] = [0, 0]
            elif item.get("type") == "Identifier" and item["name"] != "constructor" and item["range"][0] < item["range"][1]:
                at = item["range"][0] - (bisect_left(wide, item["range"][0]) if wide else 0)
                if source[at:at + 1] != "\\" and not wide and not source.startswith(item["name"][:1], at):
                    found.append(("at another place than its name", item["name"], *item["range"]))
            if item.get("type") in OTHER:
                types[place(item["type"], *item["range"])].add(item["type"])
                if item["type"] == "TSImportType" and "source" not in item:
                    dropped.add(tuple(item["range"]))
            elif item.get("type") == "Decorator":
                shown.add(tuple(item["range"]))
            pending.extend(value for key, value in item.items() if key not in {"range", "loc"} and (key != "options" or item["type"] != "TSImportType"))
    for start, end in abstract:
        inside = [value for value in values if start <= value[0] and value[1] <= end]
        dropped.update(sorted(inside, key=lambda value: value[0] - value[1])[:1])
    dropped |= decorators - shown    # the reference has no place for them in its tree
    sequences = {start: end for (start, end), names in types.items() if "SequenceExpression" in names}
    for kind, start, end, own_end in sorted(nodes):
        if kind == "Binary" and end < sequences.get(start, 0) and source[first.after_trivia(own_end):][:1] == ",":
            continue    # the first expressions of a longer sequence
        if (not KINDS[kind] & types.get(place(kind, start, end), frozenset()) and kind not in {"Declarator", "LiteralType"}
                and not any(outer[0] <= start and end <= outer[1] for outer in dropped)):
            found.append(("not in the tree", kind, start, end))
    at = collections.defaultdict(set)
    for kind, start, end, _ in nodes:
        at[place(kind, start, end)].add(kind)
    for (start, end), names in types.items():
        for name in names:
            if name not in UNCHECKED and not any(name in KINDS[kind] for kind in at[start, end]):
                found.append(("only in the tree", name, start, end))
    return found


def main():
    arguments = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arguments.add_argument("files", nargs="*", type=Path)
    arguments.add_argument("--random", nargs=2, metavar=("SEED", "N"))
    arguments.add_argument("--cases", type=Path)
    arguments.add_argument("--show", type=int, default=20)
    arguments.add_argument("--different", type=Path, help="write the files with differences there, as --cases reads them")
    arguments.add_argument("--length", type=int, default=200, help="how much of a source is shown")
    options = arguments.parse_args()

    def cases():
        for path in options.files:
            yield path.name, path.read_text(encoding="utf-8", errors="surrogatepass")
        if options.cases:
            with options.cases.open(encoding="utf-8") as lines:
                for line in lines:
                    case = json.loads(line)
                    yield case["name"], case["source"]
        if options.random:
            from random_typescript import inputs
            yield from inputs(options.random[0], int(options.random[1]))

    record()
    different = []
    counts, shown = collections.Counter(), collections.Counter()
    for name, source in cases():
        found = compare(name, source)
        counts["rejected by the reader" if found is None else "different" if found else "the same"] += 1
        if found:
            different.append(json.dumps({"name": name, "source": source}) + "\n")
        for what, kind, start, end in found or ():
            counts[what] += 1
            shown[what, kind] += 1
            if shown[what, kind] <= options.show:
                print(f"{what}: {kind} {start}-{end} {source[start:end][:60]!r} in {name} {source[:options.length]!r}")
    if options.different:
        options.different.write_text("".join(different), encoding="utf-8")
    print(dict(counts))
    print(dict(shown))
    return 1 if counts["different"] else 0


if __name__ == "__main__":
    sys.exit(main())
