"""Recorded macro origins of nodes with the built-in preprocessor (spec §4, provenance "recorded")."""
import textwrap

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.languages.c.source_map import analyze_c_unit

HEADER = "#define HCALL(x) helper(x)\n"
SOURCE = textwrap.dedent("""\
    #include "defs.h"
    int helper(int);
    int g(int);
    #define INNER(v) g(v)
    #define OUTER(v) INNER(v + 1)
    #define ID(x) x
    #define TWO(a, b) ((a) + (b))
    #define MAKE(name) int name(void) { return g(0); }
    #define CAT(a, b) a##b
    MAKE(made)
    int f(int s)
    {
        int r = OUTER(s);
        r += ID(g(2));
        r += TWO(g(3),
                 g(4));
        r += ID(g(5)) + ID(g(6));
        r += CAT(he, lper)(7);
        r += HCALL(8);
        return r;
    }
    """)


def graph(tmp_path):
    (tmp_path / "defs.h").write_text(HEADER, encoding="utf-8")
    (tmp_path / "m.c").write_text(SOURCE, encoding="utf-8")
    g = build_c_graph(analyze_c_unit(tmp_path / "m.c", root=tmp_path), root=tmp_path)
    assert g.graph["provenance"] == "recorded" and validate_graph(g) == []
    return g


def calls(g):
    found = [d for _, d in g.nodes(data=True) if d["kind"] == M.CALL]
    found.sort(key=lambda d: (d["line"], d["col"], d["spelling_line"], d["spelling_col"]))
    return [(d["callee_name"], d["line"], d["col"], d["macro_stack"], d["macro_calls"],
             (d["spelling_file"], d["spelling_line"], d["spelling_col"]), d["from_arg"], d["src_text"],
             d["src_text_exact"]) for d in found]


def test_macro_stack_calls_spelling_and_source_text(tmp_path):
    assert calls(graph(tmp_path)) == [
        # a function made entirely by a macro: seen at the invocation, spelled in the #define
        ("g", 10, 1, ["MAKE"], [["m.c", 10, 1]], ("m.c", 8, 44), False, "MAKE(made)", False),
        # nested: OUTER at 13:13 expands INNER, invoked in OUTER's body (5:18); g is spelled in INNER's body
        ("g", 13, 13, ["OUTER", "INNER"], [["m.c", 13, 13], ["m.c", 5, 18]], ("m.c", 4, 18), False,
         "OUTER(s)", False),
        # written in an argument: seen at the invocation, spelled (and exact) in the argument
        ("g", 14, 10, ["ID"], [["m.c", 14, 10]], ("m.c", 14, 13), True, "g(2)", True),
        # an invocation over two lines: both arguments are seen at TWO (15:10)
        ("g", 15, 10, ["TWO"], [["m.c", 15, 10]], ("m.c", 15, 14), True, "g(3)", True),
        ("g", 15, 10, ["TWO"], [["m.c", 15, 10]], ("m.c", 16, 14), True, "g(4)", True),
        # the same macro twice on a line: each call has its own invocation
        ("g", 17, 10, ["ID"], [["m.c", 17, 10]], ("m.c", 17, 13), True, "g(5)", True),
        ("g", 17, 21, ["ID"], [["m.c", 17, 21]], ("m.c", 17, 24), True, "g(6)", True),
        # a name made with ##: spelled nowhere ("<scratch space>", as Clang; the place of its left operand),
        # placed by CAT's body (not an argument substitution: the paste happens in the body)
        ("helper", 18, 10, ["CAT"], [["m.c", 18, 10]], ("<scratch space>", 18, 14), False, "CAT(he, lper)(7)",
         False),
        # a macro defined in a header
        ("helper", 19, 10, ["HCALL"], [["m.c", 19, 10]], ("defs.h", 1, 18), False, "HCALL(8)", False),
    ]


def test_plain_code_has_no_macro_stack(tmp_path):
    g = graph(tmp_path)
    ret = [d for _, d in g.nodes(data=True) if d["kind"] == M.JUMP and d.get("type") == "return"
           and d["file"] == "m.c" and d["line"] == 20]
    assert len(ret) == 1
    d = ret[0]
    assert (d["macro_stack"], d["macro_calls"], d["from_arg"], d["src_text"], d["src_text_exact"]) == \
        ([], [], False, "return r;", True)
    assert (d["spelling_file"], d["spelling_line"], d["spelling_col"]) == ("m.c", 20, 5) == \
        (d["file"], d["line"], d["col"])


def test_macro_nodes_from_the_records(tmp_path):
    g = graph(tmp_path)
    macros = {d["name"]: d for _, d in g.nodes(data=True) if d["kind"] == M.MACRO}
    assert {"INNER", "OUTER", "ID", "TWO", "MAKE", "CAT"} <= set(macros) and macros["HCALL"]["file"] == "defs.h"
    assert (macros["TWO"]["line"], macros["TWO"]["col"], macros["TWO"]["params"]) == (7, 9, ["a", "b"])


def test_audit_source_text_reproductions(tmp_path):
    (tmp_path / "m8.c").write_text("#define B 5\nint f(int s) {\n  if (s >= B) s -= B;\n  return s;\n}\n",
                                   encoding="utf-8")
    (tmp_path / "m9.c").write_text("#define ON (1U)\n#define MASK (0x03U)\ntypedef unsigned char u8;\n"
                                   "u8 st, raw, m;\nvoid f(void) {\n  if (st == ON) { m = (u8)(raw & MASK); }\n}\n",
                                   encoding="utf-8")
    texts = set()
    for name in ("m8.c", "m9.c"):
        g = build_c_graph(analyze_c_unit(tmp_path / name, root=tmp_path), root=tmp_path)
        texts |= {(d["src_text"], d["src_text_exact"]) for _, d in g.nodes(data=True)
                  if d["kind"] == M.OPE and d["type"] in ("Binary", "Assign")}
    assert {("s >= B", False), ("st == ON", False), ("m = (u8)(raw & MASK)", False), ("raw & MASK", False),
            ("s -= B", False)} <= texts
