"""Regressions for the sixth independent audit of the C analysis (2026-12-11, docs/specs/c-property-graph-spec.md
§12.15, §12.17.1, §12.18): the values Clang gives constants (_Generic, multi-character constants, float casts,
layout with packed / aligned / #pragma pack, __builtin_types_compatible_p), VLAs Clang folds to constant arrays,
block-scope `extern` composite types, the CLI call tree of implicit declarations.  Values are clang 18's
(`clang -Xclang -ast-dump`), checked by hand here; the mechanical comparison is tests/conformance/c_pedantic/a6_*."""
import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit
from orionparser.languages.c_family import CParseError

from test_c_builder import find, graph_of, one, out, var


def values(g):
    return {d["name"]: d.get("value") for _, d in g.nodes(data=True) if d.get("role") == "enumerator"}


def test_generic_selection_is_a_constant_of_the_selected_association(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { unsigned a : 3; unsigned b : 32; unsigned long long c : 40; };
        int c;
        enum { A = _Generic(c, int: 5, default: 0), B = _Generic((struct S){0}.a + 0, int: 1, default: 2),
               C = _Generic((struct S){0}.b + 0, unsigned: 1, default: 2),
               D = _Generic((struct S){0}.c + 0, unsigned long long: 1, default: 2),
               E = _Generic(c ? (void *)0 : (int *)0, int *: 1, default: 2),
               F = _Generic(c ? (void *)1 : (int *)0, void *: 1, default: 2), G = _Generic(-1.0f, float: 1, default: 2) };
        """)
    assert values(g) == {"A": 5, "B": 1, "C": 1, "D": 1, "E": 1, "F": 1, "G": 1}


def test_character_constants_and_float_casts(tmp_path):
    g = graph_of(tmp_path, """\
        enum { M1 = 'ab', M2 = 'abcd', M3 = 'abcde', M4 = '\\xff\\xff\\xff\\xff', M5 = '\\xff', M6 = u'\\xffff',
               M7 = 'a\\0', F1 = (int)1e30, F2 = (_Bool)0.5, F3 = (int)-3.99, F4 = (unsigned char)-1.5 };
        """)
    assert values(g) == {"M1": 24930, "M2": 1633837924, "M3": 1650680933, "M4": -1, "M5": -1, "M6": 65535,
                         "M7": 24832, "F1": 2147483647, "F2": 1, "F3": -3, "F4": 0}


def test_packed_aligned_and_pragma_pack_change_the_layout(tmp_path):
    g = graph_of(tmp_path, """\
        struct A1 { char c; int x; } __attribute__((packed));
        __attribute__((packed)) struct A3 { char c; int x; };
        struct A7 { char c; __attribute__((packed)) int x; };
        struct __attribute__((aligned)) A10 { char c; };
        #pragma pack(push, 2)
        struct A12 { char c; int x; double d; };
        #pragma pack(pop)
        struct A13 { char c; long x : 40; char d : 4; } __attribute__((packed));
        typedef int I2 __attribute__((aligned(2)));
        struct A16 { char c; I2 x; };
        struct __attribute__((packed, aligned(4))) A17 { char c; int x; char d; };
        enum __attribute__((packed)) E1 { e1 = 200 };
        enum { s1 = sizeof(struct A1), a1 = _Alignof(struct A1), s3 = sizeof(struct A3), s7 = sizeof(struct A7),
               s10 = sizeof(struct A10), s12 = sizeof(struct A12), a12 = _Alignof(struct A12),
               o12 = __builtin_offsetof(struct A12, d), s13 = sizeof(struct A13), s16 = sizeof(struct A16),
               a16 = _Alignof(struct A16), s17 = sizeof(struct A17), o17 = __builtin_offsetof(struct A17, d),
               se = sizeof(enum E1) };
        """)
    found = values(g)
    del found["e1"]
    assert found == {"s1": 5, "a1": 1, "s3": 8, "s7": 5, "s10": 16, "s12": 14, "a12": 2, "o12": 6, "s13": 7,
                     "s16": 6, "a16": 2, "s17": 8, "o17": 5, "se": 1}


def test_alignof_an_expression_is_gnu(tmp_path):
    g = graph_of(tmp_path, """\
        struct big { long double ld; char c; };
        static struct big g;
        int v __attribute__((aligned(32)));
        struct P { char c; int x; } __attribute__((packed)) p;
        enum { a1 = _Alignof(g), a2 = __alignof__(g.c), a5 = _Alignof(v), a7 = __alignof__(p.x) };
        """)
    assert values(g) == {"a1": 16, "a2": 1, "a5": 32, "a7": 1}
    path = tmp_path / "strict.c"
    path.write_text("int g;\nint a = _Alignof(g);\n", encoding="utf-8")
    with pytest.raises(Exception, match=r"2:9: GNU extension \('_Alignof' applied to an expression\)"):
        build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=False), root=tmp_path)


def test_types_compatible_p_has_a_value(tmp_path):
    g = graph_of(tmp_path, """\
        int tasks[8];
        enum { k1 = __builtin_types_compatible_p(int[8], int *), k2 = __builtin_types_compatible_p(typeof(tasks), int[8]),
               k3 = __builtin_types_compatible_p(const int, int), k4 = __builtin_types_compatible_p(long, long long) };
        """)
    assert values(g) == {"k1": 0, "k2": 1, "k3": 1, "k4": 0}


def test_file_scope_vla_bound_is_folded(tmp_path):
    g = graph_of(tmp_path, """\
        const int k = 3;
        int table[k];
        void f(void) { int local[k]; static int kept[k]; (void)local; (void)kept; }
        """)
    assert g.nodes[var(g, "table")]["array_lengths"] == [3]
    assert g.nodes[var(g, "local")]["array_lengths"] == ["?"]       # a VLA in a block
    assert g.nodes[var(g, "kept")]["array_lengths"] == [3]          # static: folded


def test_block_extern_composite_type_stays_in_its_block(tmp_path):
    with pytest.raises(Exception, match="5:16: invalid application of 'sizeof' to an incomplete type"):
        graph_of(tmp_path, """\
            int a[];
            void f(void) {
              extern int a[3];
            }
            int z = sizeof a;
            """)
    g = graph_of(tmp_path, """\
        int arr[];
        void f(void) {
          extern int arr[10];
          int n = sizeof arr;
          (void)n;
        }
        """)
    f = one(g, M.FUNC, name="f")
    block = out(g, f, M.AST)[-1][0]
    (decl, edge), = [(v, e) for v, e in out(g, block, M.AST) if v == var(g, "arr")]
    assert [g.nodes[n]["raw"] for n in edge["decl_children"]] == ["10"]     # the bound is the function's
    assert not [v for v, e in out(g, decl, M.AST) if e.get("role") == "size"]
