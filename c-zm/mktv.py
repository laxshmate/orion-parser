"""mktv.py: all.txt -> tests/graph/test_c_audit9_zm.py (agree in place and message, 3 targets) and w9zm_NNNN.c (agree in place)"""
import sys,random,json
sys.path.insert(0,"/home/user/wt/zm/tests/graph")
from zl import *
from test_c_audit9_zj import alike
S=[l for l in open("all.txt").read().split("\n") if l]
fm=lambda v:"ok" if v=="OK" else re.sub(r" \[-W[^\]]*\]$","",v).strip()
def job(part):
    A={t:Ask(t) for t in T3}; out=[]
    for i,s in part:
        c={(t,m):cl(s,t,m) for t in T3 for m in("gnu","strict")}; o={(t,m):A[t](s,m) for t in T3 for m in("gnu","strict")}
        place=all(pos(c[k])==pos(o[k]) for k in c)
        same=all(fm(c[t,m])==fm(c[T3[0],m]) for t in T3 for m in("gnu","strict"))
        try: words=same and all(alike(fm(c[k]),fm(o[k])) for k in c)
        except Exception: words=False
        out.append((i,s,place,words,fm(c[T3[0],"gnu"]),fm(c[T3[0],"strict"])))
    for a in A.values(): a.stop()
    return out
E=list(enumerate(S))
with ThreadPoolExecutor(3) as ex: R=sorted(x for y in ex.map(job,[E[0::3],E[1::3],E[2::3]]) for x in y)
D=Path("/home/user/wt/zm/tests/conformance/c_pedantic")
for p in D.glob("w9zm_*.c"): p.unlink()
old={p.read_text(errors="replace") for p in D.glob("*.c")}; n=0
for i,s,place,words,g,t in R:
    x=s.replace("\\n","\n")+"\n"
    if place and x not in old: old.add(x); n+=1; (D/f"w9zm_{n:04d}.c").write_text(x)
rows=[(s,g,t) for i,s,place,words,g,t in R if place and words and len(s)<330 and "/tmp/" not in g+t and "must specify at least" not in g+t and "missing terminating" not in g+t]
random.Random(5).shuffle(rows); keep=[r for r in rows if len(r[0])<140][:420]
d=lambda x:json.dumps(x,ensure_ascii=False)
open("/home/user/wt/zm/tests/graph/test_c_audit9_zm.py","w").write('''"""The sizes of the parameters looked at with all the checks of the graph builder, the declarators the parser is still reading,
a second error in the same declaration, an enumeration in its own body (2026-12-28, spec §12.22.25).

Every row of CASES has Clang 18.1.8's first error with its message, in the GNU mode (-fgnu-keywords) and the strict mode
(-pedantic-errors), the same on x86_64-linux-gnu, arm-linux-musleabi and aarch64-linux-gnu.  Written by a script from
clang's output."""
import pytest

from test_c_audit9_zd import TARGETS, verdicts
from test_c_audit9_zj import alike

# (source, GNU mode, strict mode)
CASES = [
'''+"".join(f"    ({d(s.replace(chr(92)+'n',chr(10))+chr(10))},\n     {d(g)}, {d(t)}),\n" for s,g,t in keep)+''']


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_same_place_and_message_as_clang(tmp_path, mode, target):
    column = 1 if mode == "gnu" else 2
    found = verdicts(tmp_path, [row[0] for row in CASES], mode, target)
    wrong = [(row[0], row[column], orion) for row, orion in zip(CASES, found) if not alike(row[column], orion)]
    assert not wrong, wrong


def test_an_array_a_typedef_leaves_open_gets_its_length_from_the_initializer(tmp_path):
    """`typedef int A[]; A x = { 1, 2, 3 };`, `__typeof__(int[]) y = { [3] = 1 };`: the lengths in the graph."""
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    path = tmp_path / "t.c"
    path.write_text("typedef int A[]; A x = { 1, 2, 3 }; __typeof__(int[]) y = { [3] = 1 };\\n"
                    "int a[sizeof x == 12 ? 1 : -1], b[sizeof y == 16 ? 1 : -1]; A z;\\n", encoding="utf-8")
    graph = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    assert {data["name"] for _, data in graph.nodes(data=True) if data.get("kind") == "Var"} >= {"x", "y", "z", "a", "b"}
''')
print(len(S),"place",sum(r[2] for r in R),"variants",n,"rows",len(rows),"kept",len(keep))
