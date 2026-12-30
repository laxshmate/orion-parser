"""Wrong graphs (made from right ones) against the implementer's compare(): which mistakes does it see?"""
import sys, copy, collections
R = "/home/user/wt/ckja1f"
sys.path[:0] = [R + "/src", R + "/tools/conformance"]
from check_java_names import compare, read_answers
from java_scope_cases import read_cases
from orionparser.graph import java_model as J, model as M
from orionparser.graph.java_builder import build_java_graph
from orionparser.languages.java.pipeline import JavaPipeline
A = read_answers(R + "/tests/graph_java/answers.txt"); C = read_cases(); pipe = JavaPipeline(); G = {}
for n, (f, s) in C.items():
    if n in A: t = pipe.parse(s); G[n] = s, t, build_java_graph(s, path=f, tree=t)
def nodes(g, k, f=lambda d: True): return [(n, d) for n, d in g.nodes(data=True) if d["kind"] == k and f(d)]
def ref(g, n): return next((v, k) for _, v, k, d in g.out_edges(n, keys=True, data=True) if d["layer"] == "ref" and d["access"] != "bind")
def attr(kind, name, new, f=lambda d: True):
    def m(g):
        c = [x for x in nodes(g, kind, f) if name in x[1] and new(x[1][name], x[1], g) != x[1][name]]
        if not c: return False
        c[0][1][name] = new(c[0][1][name], c[0][1], g); return True
    return m
def use_access(g):
    for n, d in nodes(g, "Use", lambda d: d["access"] == "write"):
        v, k = ref(g, n); d["access"] = "read"; g.edges[n, v, k]["access"] = "read"; return True
def edge(name, val):
    def m(g):
        for u, v, d in g.edges(data=True):
            if d["layer"] == "ref" and name in d and d[name] != val: d[name] = val; return True
    return m
def closure_off(g):
    for u, v, d in g.edges(data=True):
        if d.get("closure"): del d["closure"]; return True
def closure_on(g):
    for u, v, d in g.edges(data=True):
        if d["layer"] == "ref" and d["access"] in ("read", "write") and g.nodes[v].get("role") == "local" and not d.get("closure"): d["closure"] = True; return True
def open_up(reason, blocked, f):
    "a decided name is left open"
    def m(g):
        un = lambda: f"X::?{reason}"
        for n, d in nodes(g, "Use", f):
            v, k = ref(g, n) if d["space"] not in ("package", "module") else (None, None)
            if v is None or g.nodes[v]["kind"] == "Unresolved": continue
            e = dict(g.edges[n, v, k]); g.remove_edge(n, v, k); e["certainty"] = "unresolved"; e.pop("closure", None)
            g.add_node(un(), kind="Unresolved", name=d["name"], what="symbol", reason=reason, file="", line=d["line"], col=d["col"], end_line=d["end_line"], end_col=d["end_col"], text="", range=d["range"])
            g.add_edge(n, un(), **e); d.pop("implicit_this", None)
            if blocked: d["blocked_by"] = [next(x for x, q in nodes(g, "Type"))]; d["lexical"] = v
            return True
    return m
def swap_reason(a, b):
    def m(g):
        for n, d in nodes(g, "Unresolved", lambda d: d["reason"] == a): d["reason"] = b; return True
    return m
def drop(kind, f):
    def m(g):
        c = nodes(g, kind, f)
        if c: g.remove_node(c[0][0]); return True
    return m
def blocked(g):
    for n, d in nodes(g, "Use", lambda d: "blocked_by" in d): d["blocked_by"] = []; return True
def lexical(g):
    for n, d in nodes(g, "Use", lambda d: "lexical" in d): del d["lexical"]; return True
def move_parent(g):
    for u, v, k, d in list(g.edges(keys=True, data=True)):
        if d["layer"] == "ast" and g.nodes[v]["kind"] == "Use" and g.nodes[u]["kind"] == "Func":
            r = next(x for x, q in nodes(g, "File")); g.remove_edge(u, v, k); g.add_edge(r, v, **{**d, "index": 999}); return True
def scope_attr(g):
    for n, d in nodes(g, "Var", lambda d: d["role"] == "local"):
        d["scope"] = next(x for x, q in nodes(g, "Type")); return True
flip = lambda v, d, g: not v
MUT = {
 "write is called read": use_access, "closure missing": closure_off, "closure where there is none": closure_on,
 "captured flipped": attr("Var", "captured", flip), "effectively_final undecided instead of wrong": lambda g: next((d.update(effectively_final_undecided=True) or d.pop("effectively_final") is not None for n, d in nodes(g, "Var", lambda d: "effectively_final" in d)), False),
 "constant undecided": lambda g: next((d.update(constant_undecided=True) or d.pop("constant") is not None for n, d in nodes(g, "Var", lambda d: "constant" in d)), False),
 "constant_type wrong (int -> short)": attr("Var", "constant_type", lambda v, d, g: "short" if v == "int" else v),
 "is_final of a component": attr("Var", "is_final", flip, lambda d: d["decl_kind"] == "record-component"),
 "local -> for decl_kind": attr("Var", "decl_kind", lambda v, d, g: "for", lambda d: d["decl_kind"] == "local"),
 "param -> lambda-param": attr("Var", "decl_kind", lambda v, d, g: "lambda-param", lambda d: d["decl_kind"] == "param"),
 "declared_type wrong": attr("Var", "declared_type", lambda v, d, g: "Wrong"),
 "is_static of a method": attr("Func", "is_static", flip, lambda d: d["func_kind"] == "method"),
 "is_definition": attr("Func", "is_definition", flip), "is_varargs of a method": attr("Func", "is_varargs", flip),
 "signature wrong": attr("Func", "signature", lambda v, d, g: "x()"), "qualname wrong": attr("Func", "qualname", lambda v, d, g: "Q"), "throws lost": attr("Func", "throws", lambda v, d, g: []), "ret_type wrong": attr("Func", "ret_type", lambda v, d, g: "Wrong"),
 "a lambda lost": drop("Func", lambda d: d["func_kind"] == "lambda"), "static-init lost": drop("Func", lambda d: d["func_kind"] == "static-init"),
 "component lost": drop("Var", lambda d: d["decl_kind"] == "record-component"), "a block lost": drop("Block", lambda d: True),
 "nesting member -> local": attr("Type", "nesting", lambda v, d, g: "local", lambda d: d.get("nesting") == "member"),
 "Type.modifiers lost": attr("Type", "modifiers", lambda v, d, g: []), "Type.fqn wrong": attr("Type", "fqn", lambda v, d, g: "x.Y"), "bounds wrong": attr("Type", "bounds", lambda v, d, g: ["Q"]),
 "scope_kind wrong": attr("Block", "scope_kind", lambda v, d, g: "block"), "depth wrong": attr("Block", "depth", lambda v, d, g: v + 5),
 "Var.scope is the class": scope_attr, "use under the wrong parent": move_parent,
 "blocked_by empty": blocked, "lexical lost": lexical,
 "implicit_this lost": lambda g: next((d.pop("implicit_this") is not None for n, d in nodes(g, "Use", lambda d: "implicit_this" in d)), False),
 "a decided local left open, 'may be inherited'": open_up(J.REASON_INHERITED, True, lambda d: d["space"] == "value" and "implicit_this" not in d),
 "a decided local left open, 'outside'": open_up(J.REASON_OUTSIDE, False, lambda d: d["space"] == "value" and "implicit_this" not in d),
 "a decided field left open, 'may be inherited'": open_up(J.REASON_INHERITED, True, lambda d: "implicit_this" in d),
 "a decided type left open, 'may be inherited'": open_up(J.REASON_INHERITED, True, lambda d: d["space"] == "type"),
 "a decided type left open, 'import'": open_up(J.REASON_IMPORT, False, lambda d: d["space"] == "type"),
 "a decided local left open, 'flow'": open_up(J.REASON_FLOW, False, lambda d: d["space"] == "value" and "implicit_this" not in d),
 "reason outside -> import": swap_reason(J.REASON_OUTSIDE, J.REASON_IMPORT), "reason member -> head": swap_reason(J.REASON_MEMBER, J.REASON_HEAD), "reason case -> static import": swap_reason(J.REASON_CASE, J.REASON_STATIC_IMPORT), "reason inherited -> outside": swap_reason(J.REASON_INHERITED, J.REASON_OUTSIDE),
 "binds_to of this": attr("Ope", "binds_to", lambda v, d, g: next((n for n, q in nodes(g, "Type") if n != v and q["category"] == "class"), v)),
 "qualified flag": attr("Ope", "qualified", flip), "File.package": attr("File", "package", lambda v, d, g: "zz"), "text": attr("Use", "text", lambda v, d, g: "zz"),
 "Jump type": attr("Jump", "type", lambda v, d, g: "continue" if v == "break" else "break"),
}
seen = {}
for name, m in MUT.items():
    applied = found = val = 0
    for c, (s, t, g) in G.items():
        h = copy.deepcopy(g)
        if not m(h): continue
        applied += 1
        try: p = compare(s, t, h, A[c], c.startswith("open-"))[0]
        except Exception as e: p = [repr(e)]
        found += bool(p); val += bool(J.validate_java_graph(h))
    print(f"{'DETECTED' if found else 'validate ' if val else 'MISSED  '} {name}: applied to {applied} graphs, compare found {found}, validate_java_graph {val}")
