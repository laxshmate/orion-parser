"""Java name resolution (graph layers ``ast`` / ``ref``, stage JA1) against javac's attribution.

    python tools/conformance/check_java_names.py --jdk "$ORION_JDK"                     # the cases
    python tools/conformance/check_java_names.py --jdk "$ORION_JDK" --all --work DIR --state FILE [--jobs 2]
        [--sample N] [--modules java.sql,java.xml]                                      # the JDK's own sources

JavaAttrOracle.java gives the element of every identifier after ``JavacTask.analyze()``.  A module of ``src.zip`` is one
compilation with ``--patch-module MODULE=ROOT``; ``DIR`` keeps the sources and the answers (about 0.6 GB), ``FILE`` one
line per finished bundle of files: a rerun goes on from there.

For every file javac accepts, keyed by the place in the source and with nothing of Orion's on javac's side:

* a name the graph binds is bound to the declaration javac binds it to (the kind of variable or type too);
* a name the graph leaves ``Unresolved`` is counted per reason, and the reason is checked: a local variable, parameter,
  pattern variable or type variable, or a declaration of the file, is left open only for a reason that allows it
  (``MAY_HIDE``), a "method" is a method for javac, "not in the file" is not in the file;
* every identifier of one side is on the other (``NOT_NAMES`` lists what javac has and the graph does not);
* the declarations: kinds, ``static``, ``final``, ``effectively_final``, ``constant``; the classes of ``this`` and
  ``super`` and of implicit receivers; the targets of labels; the binary names;
* tests/conformance/java_open_cases: javac accepts the file with two versions of another file and does not mean the same by
  some of its names; those have to be left open;
* ``validate_java_graph``, the positions of the names, and a second build gives the same graph.

Exit code 1 when anything differs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "src"), str(HERE)]

from orionparser.graph import java_constant as K  # noqa: E402
from orionparser.graph import java_model as J  # noqa: E402
from orionparser.graph import model as M  # noqa: E402
from orionparser.graph.java_builder import build_java_graph  # noqa: E402
from orionparser.languages.java.pipeline import JavaPipeline  # noqa: E402
from check_java_modules import source_archive  # noqa: E402
from java_scope_cases import FOLDER, read_cases, read_worlds  # noqa: E402

EXPORTS = [flag for package in ("api", "code", "tree", "util")
           for flag in ("--add-exports", f"jdk.compiler/com.sun.tools.javac.{package}=ALL-UNNAMED")]
VAR_KIND = {J.D_LOCAL: "LOCAL_VARIABLE", J.D_FOR: "LOCAL_VARIABLE", J.D_FOR_EACH: "LOCAL_VARIABLE", J.D_PARAM: "PARAMETER",
            J.D_LAMBDA: "PARAMETER", J.D_CATCH: "EXCEPTION_PARAMETER", J.D_RESOURCE: "RESOURCE_VARIABLE",
            J.D_PATTERN: "BINDING_VARIABLE", J.D_FIELD: "FIELD", J.D_STATIC: "FIELD", J.D_RECORD: "FIELD",
            J.D_ENUM: "ENUM_CONSTANT"}
TYPE_KIND = {J.C_CLASS: "CLASS", J.C_INTERFACE: "INTERFACE", J.C_ENUM: "ENUM", J.C_RECORD: "RECORD",
             J.C_ANNOTATION: "ANNOTATION_TYPE", J.C_TYPE_PARAM: "TYPE_PARAMETER"}
LOCALS = frozenset(("LOCAL_VARIABLE", "PARAMETER", "EXCEPTION_PARAMETER", "RESOURCE_VARIABLE", "BINDING_VARIABLE",
                    "TYPE_PARAMETER"))
MEMBERS = frozenset(("FIELD", "ENUM_CONSTANT"))
TYPES = frozenset(TYPE_KIND.values())
# reasons for which a name may be open although its declaration is in the file
MAY_HIDE = {
    "local": {J.REASON_INHERITED, J.REASON_FLOW, J.REASON_CASE},
    "member": {J.REASON_INHERITED, J.REASON_FLOW, J.REASON_MEMBER, J.REASON_HEAD, J.REASON_CASE, J.REASON_IMPORT,
               J.REASON_STATIC_IMPORT},
    "type": {J.REASON_INHERITED, J.REASON_FLOW, J.REASON_MEMBER, J.REASON_HEAD, J.REASON_IMPORT, J.REASON_STATIC_IMPORT},
}
NOT_NAMES = {
    "*": "the * of an import",
    "class": "the class of a class literal",
    "part of a module name": "the graph has one use for a dotted module name",
}
_RANGE_IS_LONGER = re.compile(r"(?:\s|/\*(?:[^*]|\*(?!/))*\*/|//[^\r\n]*[\r\n])*(?:;\Z|@)")


def java_text(value):
    """The spelling of a constant in JavaAttrOracle."""
    out = []
    for c in value:
        if " " < c < "\x7f" and c != "\\":
            out.append(c)
        else:
            raw = c.encode("utf-16-be", "surrogatepass")
            out += [f"\\u{raw[i]:02x}{raw[i + 1]:02x}" for i in range(0, len(raw), 2)]
    return "".join(out)


def declared_at(data):
    """Where javac has a variable: at its name, but an enum constant at its annotations and the parameters of a compact
    constructor at the start of the component."""
    first = data["decl_kind"] == J.D_ENUM or data["role"] == J.R_PARAM and data.get("implicit")
    return data["range"][0] if first else data["name_range"][0]


_BOX = {"int": "Integer", "char": "Character"}


def constant_text(data):
    if "constant" not in data:
        return "-"
    kind, value = data["constant_type"], data["constant"]
    text = value if isinstance(value, str) else ("true" if value else "false") if kind == "boolean" else str(value)
    return f"{_BOX.get(kind, kind.capitalize())} {java_text(text)}"


def places_of(source):
    """[(line, column in characters)] per UTF-16 offset, counted character by character (JLS §3.4)."""
    out, line, col, last = [], 1, 1, ""
    for c in source:
        if last == "\r" and c == "\n":
            line, col = out[-1]                 # the second half of one line end
            col += 1
        out.append((line, col))
        if c > "\uffff":
            out.append((line, col))
        col += 1
        if c in "\r\n":
            line, col = line + 1, 1
        last = c
    out.append((line, col))
    return out


def positions_wrong(source, g):
    places = places_of(source)
    for node, data in g.nodes(data=True):
        start, end = data["range"]
        first = places[start]
        last = places[end - 1] if end > start else first
        if (data["line"], data["col"], data["end_line"], data["end_col"]) != (*first, *last):
            yield f"{node}: the position of {data['range']} is {first}-{last}"


def rules(name):
    """How strictly the graph of a case is compared, by the start of its name."""
    return {"lenient": name.startswith("open-"), "decided": name.startswith(("decided-", "open-decided-"))}


def compare(source, tree, g, lines, lenient=True, decided=False):
    """(problems, counts) of one graph and the lines javac gave for the file.

    ``lenient``: a constant or the end of a statement may depend on something outside the file.  The cases say so in
    their name (``open-``); elsewhere such an answer is a difference.  ``decided``: also a variable of which the graph does
    not say whether it is captured (``decided-``)."""
    problems, counts = list(positions_wrong(source, g)), Counter()
    uses, receivers, variables, types, params, methods, jumps = {}, {}, {}, {}, {}, {}, {}
    targets = {}
    data_of = g.nodes
    for u, v, data in g.edges(data=True):
        if data["layer"] == M.REF and data["access"] != J.A_BIND:
            targets[u] = v
    for node, data in g.nodes(data=True):
        kind = data["kind"]
        if kind == M.USE:
            if uses.setdefault(data["range"][1], node) is not node:
                problems.append(f"two uses end at {data['range'][1]}")
        elif kind == M.OPE:
            receivers[data["range"][1]] = node
        elif kind == M.VAR and data["decl_kind"] != J.D_COMPONENT:
            variables[declared_at(data), VAR_KIND[data["decl_kind"]]] = node
        elif kind == M.TYPE:
            if data["category"] == J.C_TYPE_PARAM:
                params[data["range"][0]] = node      # javac: where its annotations start
            elif data["category"] != J.C_MODULE:
                types[data["range"][1]] = node
        elif kind == M.FUNC and data["func_kind"] in (J.F_METHOD, J.F_CONSTRUCTOR, J.F_COMPACT, J.F_ELEMENT):
            methods[data["name_range"][0]] = node
        elif kind == M.JUMP:
            jumps[data["range"][0]] = node
        name_range = data["range"] if kind == M.USE else data.get("name_range")
        if name_range is not None:
            start, end = name_range
            text = read(source, start, end)
            if text != data["name"] and "\\u" not in text and not (kind == M.USE and data["space"] == J.SP_MODULE) \
                    and data["name"] != "<init>" and data.get("category") != J.C_MODULE:
                problems.append(f"{node}: the name {data['name']!r} is not at {name_range}: {text!r}")

    def place(node):
        data = data_of[node]
        if data["kind"] == M.TYPE and data["category"] != J.C_TYPE_PARAM:
            return f"={data['range'][1]}", TYPE_KIND[data["category"]]
        if data["kind"] == M.TYPE:
            return f"={data['range'][0]}", "TYPE_PARAMETER"
        return f"={declared_at(data)}", VAR_KIND[data["decl_kind"]]

    module = tree["module"]
    module_name_ends = set()
    if module:
        for item in (module, *module["directives"]):
            fields = ["targets"] if item["type"] in ("Exports", "Opens") else \
                ["name"] if item["type"] in ("Requires", "ModuleDeclaration") else []
            for field in fields:
                places = item["ranges"].get(field, ())
                for dotted in [places] if field == "name" else places:
                    module_name_ends.update(place[1] for place in dotted[:-1])
    receiver_ends = set()                       # ``A this`` declares nothing: only javac has a node with a symbol
    pending = [tree] if "this" in source else []
    while pending:
        item = pending.pop()
        if item.__class__ is dict:
            if item.get("type") == "ReceiverParameter":
                receiver_ends.add(item["nameRange"][1])
            pending.extend(value for key, value in item.items() if key not in ("range", "loc", "ranges"))
        elif item.__class__ is list:
            pending.extend(value for value in item if value.__class__ in (dict, list))

    by_name = {}
    for end, node in uses.items():
        by_name.setdefault(data_of[node]["name"], []).append(end)
    seen_uses, seen = set(), set()
    lambdas = {tuple(data["range"]): node for node, data in g.nodes(data=True) if data.get("func_kind") == J.F_LAMBDA}
    closures = {u for u, _, data in g.edges(data=True) if data.get("closure")}
    used_inside = {v for _, v, data in g.edges(data=True) if data.get("closure")}
    captured = {(int(row[1]), row[2]) for row in lines if row[0] == "c"}
    at_end = {}                                 # where a use ends for javac -> the use
    for row in lines:
        what = row[0]
        if what == "n":
            end, name, kind, ref = int(row[1]), row[2], row[3], row[4]
            node = uses.get(end)
            if (node is None or data_of[node]["name"] != name) and name in by_name:
                # javac's range of a resource has the ``;``, that of a type before ``@A ...`` the annotations
                before = max((e for e in by_name[name] if e < end), default=None)
                if before is not None and _RANGE_IS_LONGER.match(read(source, before, end)):
                    node = uses[before]
            if node is None:
                if name in ("*", "class") or end in module_name_ends:
                    counts[f"skip\t{name if name in NOT_NAMES else 'part of a module name'}"] += 1
                else:
                    problems.append(f"{end}: javac has a name {name!r} ({kind}), the graph has no use")
                continue
            if node in seen_uses:
                problems.append(f"{end}: javac has two answers for {name!r}")
            seen_uses.add(node)
            at_end[end] = node
            data = data_of[node]
            if data["name"] != name and not (name == "<init>" and data["name"] == "new") and data["space"] != J.SP_MODULE:
                problems.append(f"{end}: javac's name is {name!r}, the graph's {data['name']!r}")
            compare_use(data, data_of, targets.get(node), place, row, problems, counts)
            reason = data_of[targets[node]].get("reason") if node in targets else None
            if not lenient and reason == J.REASON_FLOW:
                problems.append(f"{end}: {name!r} is left open for a constant outside the file")
            if not lenient and reason == J.REASON_CASE and kind in LOCALS:
                problems.append(f"{end}: {name!r} is left open for the type of the selector")
        elif what == "l":
            node = lambdas.get((int(row[1]), int(row[2])))
            seen.add(node)
            counts["lambdas"] += 1
            if node is None:
                problems.append(f"{row[1]}: javac has a lambda up to {row[2]}, the graph does not")
        elif what == "o":
            end, name = int(row[1]), row[2]
            if end in receiver_ends:
                counts["skip\treceiver parameter"] += 1
                continue
            node = receivers.get(end)
            seen.add(node)
            if node is None:
                problems.append(f"{end}: javac has {name!r}, the graph has no Ope")
                continue
            data = data_of[node]
            counts[f"receiver\t{data['type']}"] += 1
            if data.get("binds_to_undecided"):
                counts["receiver\tthe type of X.super is not decided"] += 1
                if data["type"].lower() != name or not lenient:
                    problems.append(f"{end}: {name} is of {row[3]}, the graph leaves it open")
                continue
            if data["type"].lower() != name or f"={data_of[data['binds_to']]['range'][1]}" != row[3]:
                problems.append(f"{end}: {name} is of {row[3]}, the graph says {data['binds_to']}")
            if name == "this" and row[4] != row[3]:
                problems.append(f"{end}: javac's type of this is {row[4]}, its symbol is of {row[3]}")
        elif what == "v":
            at, name, kind, flags = int(row[1]), row[2], row[3], row[4]
            node = variables.get((at, kind))
            if node is None:
                if name == "this":
                    counts["skip\treceiver parameter"] += 1
                else:
                    problems.append(f"{at}: javac declares {name!r} ({kind}), the graph does not")
                continue
            seen.add(node)
            data = data_of[node]
            counts[f"declared\t{kind}"] += 1
            problems += [f"{at}: {name}: {p}" for p in compare_variable(data, row, (at, kind) in captured, counts)]
            if data.get("captured_undecided") and decided:
                problems.append(f"{at}: whether {name} is captured is not decided")
            elif data.get("captured_undecided") and node in used_inside:
                problems.append(f"{at}: {name} is captured, the graph does not decide it")
            if data["name"] != name:
                problems.append(f"{at}: variable {name!r}, the graph's {data['name']!r}")
            mine = ("s" if data.get("is_static") else "") + ("f" if data["is_final"] else "") \
                + ("e" if data.get("effectively_final") else "")
            if data.get("effectively_final_undecided"):
                counts["effectively final not decided"] += 1
                if not lenient:
                    problems.append(f"{at}: whether {name} is effectively final is not decided")
                mine = flags
            if (mine or "-") != flags:
                problems.append(f"{at}: {name} has the flags {flags}, the graph says {mine or '-'}")
            counts["effectively final"] += "e" in flags
            if data.get("constant_undecided"):
                counts[f"constant not decided\t{'constant' if row[5] != '-' else 'not constant'} for javac"] += 1
                if not lenient:
                    problems.append(f"{at}: whether {name} is constant is not decided")
            else:
                counts["constant"] += row[5] != "-"
                if constant_text(data) != row[5]:
                    problems.append(f"{at}: the constant of {name} is {row[5][:80]}, the graph says {constant_text(data)[:80]}")
        elif what == "t":
            node = types.get(int(row[1]))
            seen.add(node)
            if node is None:
                problems.append(f"{row[1]}: javac declares the type {row[3]}, the graph does not")
                continue
            data = data_of[node]
            counts[f"declared\t{row[2]}"] += 1
            if TYPE_KIND[data["category"]] != row[2] and not (data["nesting"] == J.N_ANONYMOUS and row[2] in ("CLASS", "ENUM")):
                problems.append(f"{row[1]}: {row[3]} is a {row[2]}, the graph says {data['category']}")
            if data["nesting"] != row[4] or data["nesting"] != J.N_ANONYMOUS and data["name"] != row[3].rsplit(".", 1)[-1].rsplit("$", 1)[-1] \
                    .lstrip("0123456789" if row[4] == J.N_LOCAL else "") and "$" not in data["name"]:
                problems.append(f"{row[1]}: {row[3]} is a {row[4]} type, the graph says {data['nesting']} {data['name']}")
            if data.get("fqn", row[5]) != row[5]:
                problems.append(f"{row[1]}: the name with dots is {row[5]}, the graph says {data['fqn']}")
            if data.get("binary_name", row[3]) != row[3]:
                problems.append(f"{row[1]}: binary name {row[3]}, the graph says {data['binary_name']}")
        elif what == "p":
            node = params.get(int(row[1]))
            seen.add(node)
            counts["declared\tTYPE_PARAMETER"] += 1
            if node is None or data_of[node]["name"] != row[2]:
                problems.append(f"{row[1]}: javac declares the type variable {row[2]}, the graph does not")
        elif what == "m":
            node = methods.get(int(row[1]))
            if node is None:
                problems.append(f"{row[1]}: javac declares the method {row[2]}, the graph does not")
                continue
            seen.add(node)
            counts[f"declared\t{row[3]}"] += 1
            if data_of[node]["name"] != row[2]:
                problems.append(f"{row[1]}: method {row[2]}, the graph's {data_of[node]['name']}")
            problems += [f"{row[1]}: {row[2]}: {p}" for p in compare_method(data_of[node], row)]
        elif what == "j":
            node = jumps.get(int(row[1]))
            seen.add(node)
            counts["labelled jumps"] += 1
            if node is None or str(data_of[data_of[node]["binds_to"]]["range"][0]) != row[2]:
                problems.append(f"{row[1]}: the jump leads to the label at {row[2]}, the graph says "
                                f"{node and data_of[node]['binds_to']}")
    for row in lines:
        if row[0] == "a" and int(row[1]) in at_end:
            node = at_end[int(row[1])]
            problems += [f"{row[1]}: {data_of[node]['name']!r}: {p}"
                         for p in compare_access(data_of[node], data_of[targets[node]] if node in targets else None, node in closures, row)]
    for node in uses.values():
        if node not in seen_uses:
            data = data_of[node]
            if data["space"] in (J.SP_MODULE,):
                counts["skip\tmodule name without an element"] += 1
            else:
                problems.append(f"{data['range'][1]}: the graph has a use of {data['name']!r}, javac has no name there")
    for table in (receivers, variables, types, params, methods, jumps, lambdas):
        for node in table.values():
            if node not in seen:
                problems.append(f"{node}: javac has nothing there")
    return problems, counts


_ARGUMENTS = re.compile(r"<[^<>]*>")


def compact(text):
    """A type without spaces, ``T...`` as ``T[]``."""
    return re.sub(r"\s+", "", text).replace("...", "[]")


def erased(types):
    """The parameter types of ``m(...)`` as the graph spells them: no arguments, no qualifier."""
    text = compact(types)
    while _ARGUMENTS.search(text):
        text = _ARGUMENTS.sub("", text)
    return re.sub(r"\w+\.(?=\w)", "", text)


def compare_variable(data, row, captured, counts):
    """The attributes of a variable besides its flags.  A type with an annotation is not compared."""
    kind = {J.D_STATIC: J.D_FIELD, J.D_ENUM: J.D_FIELD, J.D_RECORD: J.D_FIELD}.get(data["decl_kind"], data["decl_kind"])
    if kind != row[6]:
        yield f"declared as {row[6]}, the graph says {kind}"
    written = data.get("declared_type")
    if row[7] == "-" and data["decl_kind"] == J.D_PATTERN and written == "var":
        pass                                    # javac does not keep the ``var`` of a component pattern
    elif row[3] != "ENUM_CONSTANT" and "@" not in row[7] and "@" not in (written or "") and not data.get("implicit") \
            and compact(written or "-") != compact(row[7]):
        yield f"the type is {row[7]}, the graph says {written}"
    if data["decl_kind"] in (J.D_PARAM, J.D_LAMBDA) and (row[8] == "true") != bool(data.get("is_varargs")):
        yield f"variable arity is {row[8]}, the graph says {data.get('is_varargs')}"
    if data["role"] in (J.R_FIELD, J.R_ENUMERATOR):
        return
    if data.get("captured_undecided"):
        counts[f"captured not decided\t{'captured' if captured else 'not captured'} for javac"] += 1
        if "captured" in data:
            yield "captured is there though it is not decided"
    elif data["captured"] != captured:
        yield f"{'captured' if captured else 'not captured'}, the graph says {data['captured']}"


def compare_method(data, row):
    for name, value in (("is_static", row[4]), ("is_definition", row[5]), ("is_varargs", row[6])):
        if str(bool(data[name])).lower() != value:
            yield f"{name} is {value}, the graph says {data[name]}"
    if "@" in "".join(row[7:]):
        return
    if compact(",".join(data["throws"]) or "-") != compact(row[7]):
        yield f"throws {row[7]}, the graph says {data['throws']}"
    if compact(data.get("ret_type", "-")) != compact(row[8]):
        yield f"returns {row[8]}, the graph says {data.get('ret_type')}"
    types = "" if row[9] == "-" else erased(row[9])
    if row[6] == "true":
        types = types.removesuffix("[]") + "..."
    if data["signature"] != f"{data['name']}({types})":
        yield f"the parameters are ({types}), the graph says {data['signature']}"


def compare_access(data, found, closure, row):
    _, _, access, owner, between = row
    if data["access"] == J.A_IMPORT:
        return
    if access != "-" and data["access"] != access and data["space"] == J.SP_VALUE:
        yield f"javac has a {access}, the graph a {data['access']}"
    if found is None:
        return
    if found["kind"] != M.UNRESOLVED:
        if owner != "-" and closure != (owner == "closure"):
            yield f"{owner} for javac, the graph says closure={closure}"
    elif found["reason"] == J.REASON_INHERITED and data["name"] != "EnumDesc" and (
            between == "known" or between == "closed" and (access != "-" or data["space"] == J.SP_TYPE)):
        # (``T.x``: a field T can be inherited in front of the type, also where every type up to its declaration is known)
        yield "open for a type that may inherit it, but every type between the use and its declaration is known"


def read(source, start, end):
    """The text of a range of UTF-16 offsets."""
    if source.isascii():
        return source[start:end]
    return read.units(source)[2 * start:2 * end].decode("utf-16-le", "surrogatepass")


def _units(source, last=[None, None]):
    if last[0] is not source:
        last[:] = source, source.encode("utf-16-le", "surrogatepass")
    return last[1]


read.units = _units


def compare_use(data, data_of, target, place, row, problems, counts):
    end, name, kind, ref = int(row[1]), row[2], row[3], row[4]
    space = data["space"]
    group = "local" if kind in LOCALS else "member" if kind in MEMBERS else "type" if kind in TYPES else kind
    where = {"=": "in the file", "@": "in the module", "~": "outside"}.get(ref[0], "no answer")
    if target is None:                          # a package or a module: decided without an edge
        good = space == J.SP_PACKAGE and kind == "PACKAGE" and ref.lstrip("~") == data["fqn"] \
            or space == J.SP_MODULE and kind in ("MODULE", "-")
        counts[f"use\t{space.upper()}\tagrees"] += 1
        if not good:
            problems.append(f"{end}: {name!r} is {kind} {ref}, the graph says {space} {data['fqn']}")
        return
    found = data_of[target]
    if found["kind"] != M.UNRESOLVED:
        counts[f"use\t{kind}\tagrees"] += 1
        if place(target) != (ref, kind):
            counts[f"use\t{kind}\tagrees"] -= 1
            counts[f"use\t{kind}\tWRONG"] += 1
            problems.append(f"{end}: {name!r} is {kind} {ref}, the graph binds it to {target}")
            return
        this = data.get("implicit_this")
        mine = f"={data_of[this]['range'][1]}" if this else ""
        if len(row) > 5 and mine != row[5] or len(row) == 5 and mine:
            problems.append(f"{end}: the implicit receiver of {name!r} is {row[5] if len(row) > 5 else 'none'}, "
                            f"the graph says {this}")
        counts["implicit receivers"] += bool(this)
        return
    reason = found["reason"]
    counts[f"use\t{kind}\t{reason}\t{where}"] += 1
    if reason == J.REASON_METHOD:
        if kind not in ("METHOD", "CONSTRUCTOR") and kind != "-":
            problems.append(f"{end}: {name!r} is {kind}, the graph says it is a method")
        return
    if reason == J.REASON_OUTSIDE and kind in MEMBERS:
        problems.append(f"{end}: {name!r} is a field {ref}: without a static import something here must inherit it")
    if kind in ("METHOD", "CONSTRUCTOR") and data["access"] != J.A_IMPORT:
        problems.append(f"{end}: {name!r} is a {kind}, the graph says {space}")
    if space == J.SP_VALUE and group not in ("local", "member", "-") or space == J.SP_TYPE and group not in ("type", "local"):
        if not (space == J.SP_VALUE and kind == "-"):
            problems.append(f"{end}: {name!r} is {kind}, the graph says {space}")
    if ref[0] == "=":
        if group not in MAY_HIDE or reason not in MAY_HIDE[group]:
            problems.append(f"{end}: {name!r} is {kind} {ref} of this file, the graph leaves it open: {reason}")
        if kind in LOCALS and "blocked_by" not in data and reason not in (J.REASON_FLOW, J.REASON_CASE):
            problems.append(f"{end}: {name!r} is open without a type that hides it")
        if "blocked_by" in data:
            agrees = "lexical" in data and place(data["lexical"])[0] == ref
            counts[f"behind an open type, declared in the file\t{'the outer declaration is right' if agrees else 'it is not'}"] += 1
    elif "lexical" in data:
        counts["behind an open type, declared elsewhere\tan outer declaration of the name would be wrong"] += 1


def same(a, b):
    return dict(a.nodes(data=True)) == dict(b.nodes(data=True)) and list(a.edges(data=True)) == list(b.edges(data=True)) \
        and list(a) == list(b)


def check_file(name, raw, lines, pipeline, **how):
    """(problems, counts, times)"""
    source = raw.decode("utf-8")
    start = time.perf_counter()
    try:
        tree = pipeline.parse(source)
        parsed = time.perf_counter()
        g = build_java_graph(source, path=name, tree=tree)
    except Exception as error:                  # reported with the file; the run goes on
        return [f"{type(error).__name__}: {error}"], Counter(exceptions=1), (0, 0)
    built = time.perf_counter()
    invalid = J.validate_java_graph(g)
    problems, counts = compare(source, tree, g, lines, **how)
    counts.update(files=1, nodes=len(g), edges=g.number_of_edges(), validation_problems=len(invalid))
    if not same(g, build_java_graph(source, path=name, tree=tree)):
        problems.append("a second build gives another graph")
    return [f"validate: {p}" for p in invalid] + problems, counts, (parsed - start, built - parsed)


# -- running javac

def compile_oracle(jdk, into):
    subprocess.run([jdk / "bin/javac", *EXPORTS, "-d", into, HERE / "JavaAttrOracle.java"], check=True,
                   stderr=subprocess.DEVNULL)


def oracle(jdk, classes, options, output, memory="4g", cwd=None):
    command = ["nice", "-n", "10", jdk / "bin/java", "-Xss512m", f"-Xmx{memory}", "-XX:+UseSerialGC", *EXPORTS, "-cp", classes,
               "JavaAttrOracle", *options]
    with open(output, "wb") as stream:
        done = subprocess.run(command, stdout=stream, stderr=subprocess.PIPE, cwd=cwd)
    if done.returncode:
        raise RuntimeError(done.stderr.decode()[-2000:])


def blocks(path):
    """({file: (start, end) of its lines, or None when rejected}, [errors]) of an oracle output"""
    found, errors = {}, []
    current = None
    offset = 0
    with open(path, "rb") as stream:
        for line in stream:
            if line.startswith(b"file\t"):
                _, name, verdict = line.decode().rstrip("\n").split("\t")
                if current:
                    found[current] = found[current], offset
                current = name if verdict == "accepted" else None
                found[name] = offset + len(line) if current else None
            elif line.startswith(b"error\t"):
                errors.append(line.decode().rstrip("\n").split("\t")[1:])
            offset += len(line)
    if current:
        found[current] = found[current], offset
    return found, errors


def lines_of(path, span):
    with open(path, "rb") as stream:
        stream.seek(span[0])
        return [line.split("\t") for line in stream.read(span[1] - span[0]).decode().split("\n") if line]


def write_answers(path, cases):
    """javac's lines per case, for tests/graph_java: names and constants, not the files of the JDK."""
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        for name, lines in cases:
            stream.write(f"# {name}\n" + "".join("\t".join(row) + "\n" for row in lines))


def read_answers(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            rows = out[line[2:]] = []
        else:
            rows.append(line.split("\t"))
    return out


# -- the JDK

def fingerprint():
    digest = hashlib.sha256()
    for path in [*sorted((ROOT / "src/orionparser/languages/java").glob("*.*")),
                 *sorted((ROOT / "src/orionparser/graph").glob("java_*.py")), ROOT / "src/orionparser/graph/model.py",
                 Path(__file__), HERE / "JavaAttrOracle.java"]:
        digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


def answers(args, classes, module, names):
    """The oracle's output for a module (kept in the work folder)."""
    key = hashlib.sha256(args.oracle_source + "\n".join(names).encode()).hexdigest()
    output = args.work / "oracle" / f"{module}.txt"
    note = output.with_suffix(".json")
    if not note.exists() or json.loads(note.read_text())["key"] != key:
        listing = output.with_suffix(".lst")
        listing.write_text("\n".join(names))
        start = time.time()
        oracle(args.jdk, classes, ["--patch", f"{module}={module}", f"@{listing}"], output, memory=args.memory,
               cwd=args.work / "src")
        note.write_text(json.dumps({"key": key, "seconds": round(time.time() - start, 1), "files": len(names)}))
    return output, json.loads(note.read_text())


def run_bundle(job):
    root, output, items = job
    pipeline = JavaPipeline()
    problems, counts, slowest = {}, Counter(), []
    for name, span in items:
        found, more, (parse, build) = check_file(name, (root / name).read_bytes(), lines_of(output, span), pipeline)
        counts.update(more)
        counts["parse ms"] += round(1000 * parse)
        counts["build ms"] += round(1000 * build)
        slowest.append((round(parse + build, 2), round(build, 2), name))
        if found:
            counts["differences"] += len(found)
            problems[name] = found[:8]
    return problems, dict(counts), max(slowest)


def check_jdk(args, classes):
    source_root = args.work / "src"
    archive = source_archive(args.jdk)
    (args.work / "oracle").mkdir(parents=True, exist_ok=True)
    if not (args.work / "src.done").exists():
        with ZipFile(archive) as sources:
            sources.extractall(source_root)
        (args.work / "src.done").touch()
    with ZipFile(archive) as sources:
        everything = sorted(name for name in sources.namelist() if name.endswith(".java"))
    total = Counter({"files in src.zip": len(everything)})
    left_out = [name for name in everything if "/snippet-files/" in name]     # examples for javadoc, not compiled
    modules = {}
    for name in everything:
        if "/snippet-files/" not in name:
            modules.setdefault(name.split("/", 1)[0], []).append(name)
    wanted = args.modules.split(",") if args.modules else list(modules)
    header = {"fingerprint": fingerprint(), "sample": args.sample, "bundle": args.bundle}
    done = {}
    if args.state.exists():
        lines = [json.loads(line) for line in args.state.read_text().splitlines(keepends=True) if line.endswith("\n")]
        if lines and lines[0] != header:
            raise SystemExit(f"{args.state} is from another version of the builder or the check")
        done = {line["key"]: line for line in lines[1:]}
        args.state.write_text("".join(json.dumps(line) + "\n" for line in lines or [header]))
    else:
        args.state.write_text(json.dumps(header) + "\n")
    rejected = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for module in wanted:
            output, note = answers(args, classes, module, modules[module])
            spans, errors = blocks(output)
            total["javac s"] += note["seconds"]
            total["files javac was given"] += len(modules[module])
            bad = [name for name in modules[module] if spans.get(name) is None]
            rejected += [(module, len(bad), errors[:3])] if bad else []
            total["files javac rejects"] += len(bad)
            items = [(name, spans[name]) for name in modules[module] if spans.get(name) is not None][::args.sample]
            jobs, keys = [], []
            for start in range(0, len(items), args.bundle):
                key = f"{module}:{start}"
                if key not in done:
                    keys.append(key)
                    jobs.append((source_root, output, items[start:start + args.bundle]))
            for key, (problems, counts, slowest) in zip(keys, pool.map(run_bundle, jobs)):
                done[key] = {"key": key, "problems": problems, "counts": counts, "slowest": slowest}
                with args.state.open("a") as stream:
                    stream.write(json.dumps(done[key], ensure_ascii=False) + "\n")
            mine = [line for key, line in done.items() if key.split(":")[0] == module]
            print(f"{module}: {sum(line['counts'].get('files', 0) for line in mine)} files, "
                  f"{sum(line['counts'].get('differences', 0) for line in mine)} differences, javac {note['seconds']} s", flush=True)
    problems, slowest = {}, []
    for key, line in done.items():
        if key.split(":")[0] in wanted:
            problems.update(line["problems"])
            total.update(line["counts"])
            slowest.append(line["slowest"])
    print(f"{len(left_out)} files left out (snippet-files: examples for javadoc, not part of the module)")
    for module, count, errors in rejected:
        print(f"javac rejects {module}: {count} files, {errors}")
    report(problems, total)
    print("slowest (parse + build s, build s):", *sorted(slowest, reverse=True)[:3])
    return bool(problems)


def report(problems, counts):
    table, reasons = {}, {}
    for key, n in counts.items():
        parts = key.split("\t")
        if parts[0] == "use":
            verdict = parts[2] if parts[2] in ("agrees", "WRONG") else "open"
            table.setdefault(parts[1], Counter())[verdict] += n
            if verdict == "open":
                reasons.setdefault((parts[2], parts[3]), Counter())[parts[1]] += n
    uses = sum(sum(row.values()) for row in table.values())
    print(f"{uses} uses of a name")
    print(f"{'javac says':22}{'agrees':>10}{'open':>10}{'wrong':>8}")
    for kind, row in sorted(table.items(), key=lambda item: -sum(item[1].values())):
        print(f"{kind:22}{row['agrees']:10}{row['open']:10}{row['WRONG']:8}")
    print("open, per reason")
    for (reason, where), row in sorted(reasons.items(), key=lambda item: -sum(item[1].values())):
        n = sum(row.values())
        print(f"{n:10} {100 * n / uses:5.1f}%  {reason} [{where}]: " + ", ".join(f"{k} {v}" for k, v in row.most_common()))
    for key, n in sorted(counts.items()):
        if not key.startswith("use\t"):
            print(f"{n:10} {key.replace(chr(9), ': ')}")
    print(f"{sum(map(len, problems.values()))} differences listed in {len(problems)} files")
    for name, found in list(problems.items())[:25]:
        print(name, *found[:5], sep="\n    ")


def check_cases(args, classes, folder):
    """The cases: every one has to be accepted by javac."""
    cases = read_cases()
    if args.cases:
        cases = {name: case for name, case in cases.items() if name in args.cases}
    paths = {}
    for name, (file, source) in cases.items():
        path = folder / name / file
        path.parent.mkdir()
        path.write_bytes(source.encode("utf-8"))
        paths[name] = path
    output = folder / "answers.txt"
    oracle(args.jdk, classes, ["--release", "--separate", *(f"{name}/{path.name}" for name, path in paths.items())], output,
           memory="1g", cwd=folder)
    spans, errors = blocks(output)
    problems, counts = {}, Counter()
    pipeline = JavaPipeline()
    for error in errors:
        problems.setdefault(error[0].split("/")[0], []).append(f"javac rejects the case: line {error[1]}, {error[2]}")
    if args.answers:
        write_answers(args.answers, [(name, lines_of(output, spans[f"{name}/{path.name}"])) for name, path in sorted(paths.items())
                                     if spans[f"{name}/{path.name}"]])
    for name, path in paths.items():
        span = spans[f"{name}/{path.name}"]
        if span is not None:
            found, more, _ = check_file(path.name, path.read_bytes(), lines_of(output, span), pipeline, **rules(name))
            counts.update(more)
            if found:
                problems[name] = found
    print(f"{len(cases)} cases")
    report(problems, counts)
    return bool(problems) or counts["files"] != len(cases)


# another file of the package: with it the method of an argument is generic or not (and an annotation from elsewhere)
OTHER_FILES = tuple("@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface O { double i() default 0; } "
                    "class M { static boolean b; static final int K = 3; static %s }" % method for method in
                    ("<Z> Z f(Z z) { return z; }", "Object f(Object z) { return z; }"))
OPEN_CASES = FOLDER.with_name("java_open_cases")


def ask_open_cases(jdk, classes, folder):
    """[(name, source, tree, [javac's lines with each of the other files])] of tests/conformance/java_open_cases: javac
    accepts the file with both of the others, and does not mean the same by some of its names."""
    out, pipeline = [], JavaPipeline()
    for name, (file, source) in read_cases(OPEN_CASES).items():
        answers = []
        for number, other in enumerate(OTHER_FILES):
            where = folder / f"{name}-{number}"
            where.mkdir(parents=True)
            (where / file).write_bytes(source.encode("utf-8"))
            # an annotation from elsewhere can have an element of the type of an enum of the case
            (where / "M.java").write_text(other.replace("0; }", "0; E e() default E.X; }", 1) if "enum E " in source else other)
            oracle(jdk, classes, ["--release", file, "M.java"], where / "answers.txt", memory="1g", cwd=where)
            spans, errors = blocks(where / "answers.txt")
            if errors:
                raise RuntimeError(f"javac rejects {name}: {errors[:3]}")
            answers.append(lines_of(where / "answers.txt", spans[file]))
        out.append((name, source, pipeline.parse(source), answers))
    return out


def compare_open(source, tree, g, answers):
    """Problems of a graph where javac has two answers: a name with two meanings is left open for the choice of the method
    (and no other name of the file), and so is whether a variable is captured; the rest is compared as always."""
    ends = {data["range"][1]: node for node, data in g.nodes(data=True) if data["kind"] == M.USE}
    meant = [{int(row[1]): tuple(row[2:5]) for row in lines if row[0] == "n" and int(row[1]) in ends and row[4][0] != "@"}
             for lines in answers]
    captured = [{int(row[1]) for row in lines if row[0] == "c"} for lines in answers]
    nothing = {int(row[1]) for lines in answers for row in lines if row[0] == "n" and row[3] == "-"}     # ``j.new C()``
    differ = {end for end in meant[0] if meant[0][end] != meant[1].get(end)}
    undecided = captured[0] ^ captured[1]
    problems = [] if differ else ["javac has only one answer"]
    for lines in answers:
        problems += [p for p in compare(source, tree, g, lines, False)[0] if not (
            p.split(":")[0].isdigit() and int(p.split(":")[0]) in differ | undecided | nothing)]
    for end in sorted(meant[0]):
        found = [g.nodes[v] for _, v, data in g.out_edges(ends[end], data=True) if data["layer"] == M.REF]
        is_open = [d.get("reason") in (J.REASON_METHOD, J.REASON_HEAD) for d in found] == [True]
        if is_open != (end in differ) and (
                end in differ or meant[0][end][2][0] == "=" and meant[0][end][1] not in ("METHOD", "CONSTRUCTOR")):
            problems.append(f"{end}: {meant[0][end]} or {meant[1][end]} for javac, the graph "
                            + ("leaves it open" if is_open else "decides it"))
    for node, data in g.nodes(data=True):
        if data["kind"] == M.VAR and data["name_range"][0] in undecided and not data.get("captured_undecided"):
            problems.append(f"{node}: javac has two answers whether it is captured, the graph says {data.get('captured')}")
    return problems


# reasons that say "another file may decide it otherwise", when the file has a declaration that it can be
_VARIABLES = LOCALS - {"TYPE_PARAMETER"} | {"FIELD", "ENUM_CONSTANT"}
_NOT_DECIDED = {J.REASON_METHOD, J.REASON_HEAD, J.REASON_INHERITED}


def ask_world_cases(jdk, classes, folder):
    """[(name, source, tree, Worlds of javac's lines)] of tests/conformance/java_world_cases: javac accepts the file with each of
    the worlds of other files."""
    cases, groups, pipeline = read_worlds(), [], JavaPipeline()
    for name, (source, worlds) in cases.items():
        for number, files in enumerate(worlds):
            where = folder / f"{name}-{number}"
            where.mkdir(parents=True)
            for file, text in {"Case.java": source, **files}.items():
                (where / file).write_bytes(text.encode("utf-8"))
            groups.append("+".join(f"{name}-{number}/{file}" for file in ("Case.java", *files)))
    oracle(jdk, classes, ["--release", "--separate", *groups], folder / "answers.txt", memory="1g", cwd=folder)
    spans, errors = blocks(folder / "answers.txt")
    if errors:
        raise RuntimeError(f"javac rejects {errors[:3]}")
    return [(name, source, pipeline.parse(source), Worlds(lines_of(folder / "answers.txt", spans[f"{name}-{number}/Case.java"])
                                                          for number in range(len(worlds))))
            for name, (source, worlds) in cases.items()]


class Worlds(list):
    """javac's lines for one file, with each of several worlds of other files."""


def compare_worlds(source, tree, g, answers):
    """Problems of a graph: what it decides has to be right in every world, and it may leave a variable of the file open only when
    the worlds have two answers (and the capture of a variable only when it is captured in one of them)."""
    ends = {data["range"][1]: node for node, data in g.nodes(data=True) if data["kind"] == M.USE}
    meant = [{int(row[1]): tuple(row[2:5]) for row in lines if row[0] == "n" and int(row[1]) in ends and row[4][0] != "@"}
             for lines in answers]
    captured = [{int(row[1]) for row in lines if row[0] == "c"} for lines in answers]
    differ = {end for one in meant for end in one if any(one[end] != other.get(end) for other in meant)}
    undecided = {place for one in captured for place in one if any(place not in other for other in captured)}
    problems = []
    for lines in answers:
        problems += [p for p in compare(source, tree, g, lines)[0] if not (
            p.split(":")[0].isdigit() and int(p.split(":")[0]) in differ | undecided
            or p.endswith(f" of this file, the graph leaves it open: {J.REASON_OUTSIDE}"))]     # an import on demand
    for end, node in ends.items():
        found = [g.nodes[v] for _, v, data in g.out_edges(node, data=True) if data["layer"] == M.REF]
        reason = found[0].get("reason") if len(found) == 1 else None
        if end in differ and reason is None:
            problems.append(f"{end}: the worlds have {sorted({str(one.get(end)) for one in meant})}, the graph decides it")
        _, kind, place = meant[0].get(end, ("", "", "-"))
        if end not in differ and reason in _NOT_DECIDED and place[0] == "=" and (
                kind in _VARIABLES or reason == J.REASON_METHOD and kind not in ("METHOD", "CONSTRUCTOR")):
            problems.append(f"{end}: {meant[0][end]} in every world, the graph leaves it open: {reason}")
    for node, data in g.nodes(data=True):
        if data["kind"] == M.VAR and ("captured" in data or data.get("captured_undecided")):
            place, open_ = data["name_range"][0], bool(data.get("captured_undecided"))
            if open_ != (place in undecided) and not (open_ and place in captured[0]):
                problems.append(f"{node}: captured {place in captured[0]} and {place in undecided}, the graph says "
                                f"{'undecided' if open_ else data['captured']}")
    return problems


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("cases", nargs="*", help="names of cases (default: all)")
    cli.add_argument("--jdk", type=Path, default=ROOT / ".venv/toolchains/jdk-21.0.2")
    cli.add_argument("--all", action="store_true", help="the modules of src.zip")
    cli.add_argument("--work", type=Path)
    cli.add_argument("--state", type=Path)
    cli.add_argument("--modules")
    cli.add_argument("--sample", type=int, default=1, help="every Nth file of each module")
    cli.add_argument("--bundle", type=int, default=40)
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--memory", default="4g", help="the heap of javac for a module (--all)")
    cli.add_argument("--answers", type=Path, help="write javac's answers for the cases (tests/graph_java/answers.txt)")
    args = cli.parse_args()
    args.jdk = args.jdk.resolve()
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        source = (HERE / "JavaAttrOracle.java").read_bytes()
        compile_oracle(args.jdk, stage / "classes")
        if args.all:
            if not args.work or not args.state:
                cli.error("--all needs --work and --state")
            args.work, args.oracle_source = args.work.resolve(), source
            failed = check_jdk(args, stage / "classes")
        else:
            (stage / "cases").mkdir()
            failed = check_cases(args, stage / "classes", stage / "cases")
            if not args.cases:
                for name, code, tree, answers_ in ask_open_cases(args.jdk, stage / "classes", stage / "open"):
                    g = build_java_graph(code, path="Case.java", tree=tree)
                    found = J.validate_java_graph(g) + compare_open(code, tree, g, answers_)
                    failed = failed or bool(found)
                    print(f"{name}: javac has two answers, {len(found)} differences", *found, sep="\n    ")
                for name, code, tree, answers_ in ask_world_cases(args.jdk, stage / "classes", stage / "worlds"):
                    g = build_java_graph(code, path="Case.java", tree=tree)
                    found = J.validate_java_graph(g) + compare_worlds(code, tree, g, answers_)
                    failed = failed or bool(found)
                    print(f"{name}: {len(answers_)} worlds, {len(found)} differences", *found, sep="\n    ")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
