"""ck.py BUNDLE ORACLE_OUT [-j N] [-v]  : Orion's graph of every program against CkAttr's answers."""
import sys, collections, time, json, signal, re
sys.path[:0] = [__import__("os").environ.get("CKTREE","/home/user/wt/ckja1h")+"/src"]
from concurrent.futures import ProcessPoolExecutor
from orionparser.graph.java_builder import build_java_graph
from orionparser.graph import java_model as J
from orionparser.languages.java.pipeline import JavaPipeline
VK = {"local": "LOCAL_VARIABLE", "for": "LOCAL_VARIABLE", "for-each": "LOCAL_VARIABLE", "param": "PARAMETER", "lambda-param": "PARAMETER",
      "catch": "EXCEPTION_PARAMETER", "resource": "RESOURCE_VARIABLE", "pattern": "BINDING_VARIABLE", "field": "FIELD",
      "static-field": "FIELD", "enum-constant": "ENUM_CONSTANT", "record-field": "FIELD", "record-component": "COMP"}
LOCALS = {"LOCAL_VARIABLE", "PARAMETER", "EXCEPTION_PARAMETER", "RESOURCE_VARIABLE", "BINDING_VARIABLE", "TYPE_PARAMETER"}
FAIL = ("WRONG", "THIS", "LABEL", "FLAGS", "CONST", "OPENLOCAL", "MISSING", "EXTRA", "CLOSURE", "ACCESS", "RECV", "VALIDATE", "EXC", "ORIONREJ", "TOTAL", "CAPTURED", "METHOD", "TYPE")

def read_bundle(path):
    out = {}
    for part in open(path, encoding="utf-8", newline="").read().split("\x01"):
        if part:
            n, _, s = part.partition("\n"); out[n] = s
    return out
def read_oracle(path):
    out, cur = {}, None
    for line in open(path, encoding="utf-8", newline="\n"):
        row = line.rstrip("\n").split("\t")
        if row[0] == "#": cur = out[row[1]] = []
        else: cur.append(row)
    return out

def constant(d):
    if "constant" not in d: return "-"
    k, v = d["constant_type"], d["constant"]
    t = v if isinstance(v, str) else ("true" if v else "false") if k == "boolean" else str(v)
    u = t.encode("utf-16-be", "surrogatepass"); b = ""
    for i in range(0, len(u), 2):
        c = u[i] * 256 + u[i + 1]
        b += chr(c) if 33 <= c < 127 and c != 92 else "\\u%04x" % c
    return {"int": "Integer", "char": "Character"}.get(k, k[0].upper() + k[1:]) + " " + b

def lc(s):
    "own line / column table per UTF-16 offset"
    T, l, k, i = [], 1, 1, 0
    while i < len(s):
        ch = s[i]; T.append((l, k))
        if ord(ch) > 0xffff: T.append((l, k))
        if ch == '\r' and s[i+1:i+2] == '\n': T.append((l, k + 1)); i += 2; l += 1; k = 1; continue
        i += 1
        if ch in '\r\n': l += 1; k = 1
        else: k += 1
    T.append((l, k)); return T
def compare(src, rows, g):
    P, C = [], collections.Counter()
    T = lc(src)
    for n, d in g.nodes(data=True):
        a, b = d['range']
        if b > a and ((d['line'], d['col']) != T[a] or (d['end_line'], d['end_col']) != T[b-1]): P.append(('POS', f"{n} {d['range']} {d['line']}:{d['col']}-{d['end_line']}:{d['end_col']} {T[a]} {T[b-1]}"))
    nd = g.nodes
    ref = {u: v for u, v, d in g.edges(data=True) if d["layer"] == "ref" and d["access"] != "bind"}
    clo = {u: d.get("closure", False) for u, v, d in g.edges(data=True) if d["layer"] == "ref" and d["access"] != "bind"}
    U, S, V, T, TP, M, L, JP = {}, {}, {}, {}, {}, {}, {}, {}
    for n, d in g.nodes(data=True):
        k = d["kind"]
        if k == "Use": U.setdefault(d["range"][1], []).append(n)
        elif k == "Ope": S[d["range"][1]] = n
        elif k == "Var":
            for p in {d["range"][0], d["name_range"][0]}: V.setdefault((p, VK[d["decl_kind"]]), []).append(n)
        elif k == "Type": (TP if d["category"] == "type-param" else T)[d["range"][0 if d["category"] == "type-param" else 1]] = n
        elif k == "Func":
            if d["func_kind"] == "lambda": L[tuple(d["range"])] = n
            elif "init" not in d["func_kind"]: M[d["name_range"][0]] = n
        elif k == "Jump": JP[d["range"][0]] = n
    def places(n):
        d = nd[n]
        if d["kind"] == "Type": return {"P%d" % d["range"][0]} if d["category"] == "type-param" else {"T%d" % d["range"][1]}
        return {"V%d:%s" % (p, VK[d["decl_kind"]]) for p in {d["range"][0], d["name_range"][0]}}
    used, seen = set(), set()
    names = 0; cap = set()
    twice = {r[1] for r in rows if r[0] == 'N' and len(r) > 8 and r[8] == 'closure'} & {r[1] for r in rows if r[0] == 'N' and len(r) > 8 and r[8] == 'own'}   # JA1e: one node of javac's tree seen twice (cdef.extending = clazz)
    for r in rows:
        w = r[0]
        if w == "TOTAL":
            C["javac names"] += int(r[1])
            if int(r[1]) != names: P.append(("TOTAL", f"javac has {r[1]} names, the oracle listed {names}"))
        elif w == "C": cap.add(r[1])
        elif w == "N":
            names += 1
            _, e, name, shape, kind, pl, recv, acc, own, betw = (r + [""] * 3)[:10]; e = int(e)
            c = U.get(e)
            if c is None and src[:0] == "":     # try-resources / annotations: longer range
                q = max((x for x in U if x < e), default=None)
                if q is not None and nd[U[q][0]]["name"] == name:
                    gap = src16(src, q, e).strip()
                    if gap == ";" or gap.startswith("@"): c = U[q]
            if c is None:
                if name in ("*", "class"): C["skip " + name] += 1
                else: P.append(("MISSING", f"{e} {name} {kind} {pl}"))
                continue
            n = c[0]; used.add(n); d = nd[n]
            if d["name"] != name and not (name == "<init>" and d["name"] == "new") : P.append(("MISSING", f"{e} name {name} vs {d['name']}"))
            t = ref.get(n)
            if t is None:
                C["package/module"] += 1
                if kind not in ("PACKAGE", "MODULE", "-"): P.append(("WRONG", f"{e} {name}: {kind} vs package"))
                continue
            if d["space"] in ("value",) and shape != "ref" and d["access"] != acc: P.append(("ACCESS", f"{e} {name}: {acc} vs {d['access']}"))
            td = nd[t]
            if td["kind"] == "Unresolved":
                why = td["reason"]; C["open|%s|%s|%s" % (kind, why, "in" if pl[0] == "=" else "out")] += 1
                if pl[0] == "=" and kind in LOCALS:
                    if why == J.REASON_INHERITED and betw.startswith("open") : pass
                    else: P.append(("OPENLOCAL", f"{e} {name} {kind} {pl} {betw}: {why}"))
                elif pl[0] == "=" and shape == "id" and kind != "METHOD" and kind != "CONSTRUCTOR":
                    if why == J.REASON_INHERITED and betw.startswith("open"): pass
                    else: P.append(("openfile", f"{e} {name} {kind} {pl} {betw}: {why}"))
                elif why == J.REASON_INHERITED and pl[0] == "=" and betw.startswith("closed"): P.append(("openfile", f"{e} {name} {kind} {pl} {betw}: {why}"))
                if why == J.REASON_OUTSIDE and pl[0] == "=": P.append(("OPENLOCAL", f"{e} {name} {kind} {pl}: {why}"))
                if "lexical" in d and pl[0] != "=" or "lexical" in d and pl[1:] not in places(d["lexical"]): C["lexical would be wrong"] += 1
                continue
            if pl == "~<any?>": C["javac gives no element (<any?>)"] += 1; continue      # JA1e: size of an array in a lambda; the full javac then fails
            C["ok|" + kind] += 1
            if pl[0] != "=" or pl[1:] not in places(t):
                C["ok|" + kind] -= 1; C["WRONG"] += 1
                P.append(("WRONG", f"{e} {name}: javac {kind} {pl}, graph {t}")); continue
            it = d.get("implicit_this"); mine = "=T%d" % nd[it]["range"][1] if it else ""
            if mine != recv: P.append(("RECV", f"{e} {name}: {recv} vs {mine}"))
            if r[1] in twice:
                C["BOTH own and closure, graph closure" if clo[n] else "BOTH own and closure, graph own"] += 1
                if not clo[n] and own == "closure": P.append(("CLOSURE", f"{e} {name}: both, graph own"))
            elif own and (own == "closure") != clo[n]: P.append(("CLOSURE", f"{e} {name}: {own} vs {clo[n]}"))
        elif w == "S":
            names += 1
            e = int(r[1]); n = S.get(e)
            if n is None:
                if any(x <= e for x in ()): pass
                C["this without Ope"] += 1
                if not receiver_param(src, e): P.append(("THIS", f"{e} no Ope for {r[2]}"))
                continue
            seen.add(n); d = nd[n]; C["this/super"] += 1
            if d.get("binds_to_undecided"): C["super undecided"] += 1; P.append(("SUPERUNDEC", f"{e} {r[2]}: {r[3]}")); continue
            if d["type"].lower() != r[2] or "=T%d" % nd[d["binds_to"]]["range"][1] != r[3]: P.append(("THIS", f"{e} {r[2]}: {r[3]} vs {d['binds_to']}"))
        elif w == "V":
            c = V.get((int(r[1]), r[3]))
            if not c: P.append(("MISSING", f"decl {r[1:4]}")); continue
            n = c[0]; seen.update(c); d = nd[n]; C["decl"] += 1
            if d["name"] != r[2]: P.append(("MISSING", f"decl {r[2]} vs {d['name']}"))
            f = ("s" if d.get("is_static") else "") + ("f" if d["is_final"] else "") + ("e" if d.get("effectively_final") else "")
            if d.get("effectively_final_undecided"): C["eff undecided"] += 1; f = r[4]
            if f != r[4]: P.append(("FLAGS", f"{r[1]} {r[2]}: javac {r[4]!r} vs {f!r}"))
            if d.get("constant_undecided"): C["const undecided " + str(r[5] != "-")] += 1
            else:
                C["constants"] += r[5] != "-"
                if constant(d) != r[5]: P.append(("CONST", f"{r[1]} {r[2]}: javac {r[5]} vs {constant(d)}"))
            if len(r) > 6:
                k = d["decl_kind"]; k = "field" if k in ("static-field", "enum-constant", "record-field") else k
                if k != r[6]: P.append(("ATTR", f"{r[1]} {r[2]} decl_kind {r[6]} vs {k}"))
                w = d.get("declared_type")
                if r[9] == "true" and w is not None and "@" not in r[7] and "@" not in w and r[3] != "ENUM_CONSTANT" and nt(w) != nt(r[7]): P.append(("ATTR", f"{r[1]} {r[2]} type {r[7]} vs {w}"))
                if (r[8] == "true") != bool(d.get("is_varargs")) and k == "param": P.append(("ATTR", f"{r[1]} {r[2]} varargs {r[8]}"))
            if "captured" in d:
                key = "V%s:%s" % (r[1], r[3])
                if d["captured"] and key not in rows_cap(rows): P.append(("CAPTURED", f"{r[2]} captured"))
                if not d["captured"] and key in rows_cap(rows): P.append(("CAPTURED", f"{r[2]} captured=False but javac captures"))
            elif d.get("captured_undecided"): C["captured undecided " + str("V%s:%s" % (r[1], r[3]) in rows_cap(rows))] += 1
        elif w == "T":
            n = T.get(int(r[1])); C["types"] += 1
            if n is None: P.append(("TYPE", f"missing {r}")); continue
            seen.add(n); d = nd[n]
            if len(r) > 6 and "fqn" in d and d["fqn"] != r[6]: P.append(("ATTR", f"fqn {r[6]} vs {d['fqn']}"))
            k = {"ANNOTATION_TYPE": "annotation"}.get(r[3], r[3].lower())
            if d["nesting"] != r[4] or (r[4] != "anonymous" and (d["category"] != k or d["name"] != r[2])) or d.get("binary_name", r[5]) != r[5]: P.append(("TYPE", f"{r} vs {d['category']} {d['nesting']} {d['name']} {d.get('binary_name')}"))
        elif w == "P":
            n = TP.get(int(r[1])); seen.add(n)
            if n is None or nd[n]["name"] != r[2]: P.append(("TYPE", f"type var {r}"))
        elif w == "M":
            n = M.get(int(r[1])); C["methods"] += 1
            if n is None: P.append(("METHOD", f"missing {r}")); continue
            seen.add(n); d = nd[n]
            if d["name"] != r[2] or str(bool(d["is_definition"])).lower() != r[4]: P.append(("METHOD", f"{r} vs {d['name']} {d['is_definition']}"))
            if len(r) > 5 and "@" not in " ".join(r[5:]):
                if str(bool(d["is_varargs"])).lower() != r[5]: P.append(("ATTR", f"{r[1]} {r[2]} varargs {r[5]}"))
                if nt(",".join(d["throws"])) != nt(r[6].replace("List()", "")): P.append(("ATTR", f"{r[1]} {r[2]} throws {r[6]} vs {d['throws']}"))
                if "ret_type" in d and nt(d["ret_type"]) != nt(r[7]): P.append(("ATTR", f"{r[1]} {r[2]} ret {r[7]} vs {d['ret_type']}"))
                q = nt(r[8].replace("List()", "")); 
                while re.search(r"<[^<>]*>", q): q = re.sub(r"<[^<>]*>", "", q)
                q = re.sub(r"\w+\.(?=\w)", "", q)
                if r[5] == "true": q = re.sub(r"\[\]$", "...", q)
                if d["signature"] != f"{d['name']}({q})": P.append(("ATTR", f"{r[1]} signature {q} vs {d['signature']}"))
            if str(d["is_static"]).lower() != r[3]: C["is_static differs"] += 1; P.append(("ATTR", f"{r[1]} {r[2]} static {r[3]}"))
        elif w == "L":
            n = L.get((int(r[1]), int(r[2]))); C["lambdas"] += 1
            if n is None: P.append(("METHOD", f"lambda {r}"))
            seen.add(n)
        elif w == "J":
            n = JP.get(int(r[1])); C["jumps"] += 1; seen.add(n)
            if n is None or str(nd[nd[n]["binds_to"]]["range"][0]) != r[2]: P.append(("LABEL", f"{r} vs {n and nd[n]['binds_to']}"))
    for c in U.values():
        if len(c) > 1: P.append(("EXTRA", f"two uses {c}"))
        for n in c:
            if n not in used and nd[n]["space"] != "module": P.append(("EXTRA", f"use {nd[n]['name']} {nd[n]['range']}"))
    for tab in (S, T, TP, M, L, JP):
        for n in tab.values():
            if n not in seen and nd[n].get("category") != "module": P.append(("EXTRA", f"{n}"))
    for (p, k), c in V.items():
        for n in c:
            if n not in seen and k != "COMP" : P.append(("EXTRA", f"{n}"))
    return P, C

def nt(t): return re.sub(r'\s+', '', t).replace('...', '[]')
_c = [None, None]
def rows_cap(rows):
    if _c[0] is not rows: _c[:] = rows, {r[1] for r in rows if r[0] == "C"}
    return _c[1]
def src16(s, a, b): return s.encode("utf-16-le", "surrogatepass")[2*a:2*b].decode("utf-16-le", "surrogatepass")
def receiver_param(src, e):
    import re
    return re.match(r"\s*[,)]", src16(src, e, e + 20) + ")") is not None and re.search(r"[\w>\])]\s+(\w+\.)*this$", src16(src, max(0, e - 200), e)) is not None and re.search(r"(return|yield|->|=)\s*this$", src16(src, max(0, e - 200), e)) is None

pipe = None
def job(item):
    global pipe
    name, src, rows = item
    pipe = pipe or JavaPipeline()
    signal.alarm(60)
    t = time.time()
    try: tree = pipe.parse(src)
    except ValueError as x: return name, rows[0][0], [("ORIONREJ", str(x)[:200])] if rows[0][0] == "OK" else [], {"orion rejects": 1}
    except Exception as x: return name, rows[0][0], [("EXC", "parse " + repr(x)[:200])], {}
    try:
        g = build_java_graph(src, path="A.java", tree=tree)
    except ValueError as x: return name, rows[0][0], [("EXC", repr(x)[:200])] if rows[0][0] == "OK" else [], {"build ValueError": 1}
    except Exception as x: return name, rows[0][0], [("EXC", repr(x)[:200])], {}
    bad = [("VALIDATE", p) for p in J.validate_java_graph(g)[:3]]
    signal.alarm(0)
    if rows[0][0] != "OK": return name, rows[0][0], [("VALIDATE_REJ", b[1]) for b in bad], {}
    P, C = compare(src, rows[1:], g)
    return name, "OK", bad + P, dict(C)

def main():
    a = sys.argv
    B = read_bundle(a[1]); O = read_oracle(a[2]); j = int(a[a.index("-j") + 1]) if "-j" in a else 2
    items = [(n, s, O[n]) for n, s in B.items() if n in O and O[n]]
    tot, verd, kinds, shown = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    limit = int(a[a.index("-n") + 1]) if "-n" in a else 6
    allp = []
    with ProcessPoolExecutor(j) as pool:
        for name, v, P, C in pool.map(job, items, chunksize=20):
            verd[v] += 1; tot.update(C)
            for k in {p[0] for p in P}: kinds[k] += 1
            for p in P:
                allp.append((name, *p))
                if shown[p[0]] < limit: shown[p[0]] += 1; print(name, *p)
    json.dump(allp, open(a[2] + ".diff.json", "w"), ensure_ascii=False, indent=0)
    print("verdicts", dict(verd)); print("files with", dict(kinds))
    for k, v in sorted(tot.items()): print("  ", k, v)
if __name__ == "__main__": main()
