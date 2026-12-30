"""is a change of the reader visible at all? compares what _read answers"""
import sys,itertools; sys.path.insert(0,"/home/user/wt/tsd8/src")
from gens import gen
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
from orionparser.languages.typescript import reader_scanner as S, reader as R
plain=S.Scanner.report
def same(self, code, start, length, argument=None):
    self.errors.append((code,start,length,argument)); self.reported.append((code,start,length,argument)); self.fresh=False
def look(name,src):
    p=T(name)
    try: d,parts,r=p._read(src)
    except Exception as e: return type(e).__name__
    return d,parts,[(k,v[0]) for k,v in r.gaps.items()] if d is None else 0, r.first.decided() if d is None else 0
n=k=0
for g,s in [(g,"m"+sys.argv[2]) for g in "A C D E F X G K M O Q Y T V AW".split()]+[("OLDS",sys.argv[2])]:
    for name,src in itertools.islice(gen(g,s),int(sys.argv[1])):
        a=look(name,src); S.Scanner.report=same; b=look(name,src); S.Scanner.report=plain; n+=1
        if a!=b: k+=1; print(g,name,repr(src)[:200],str(a[0])[:60],str(b[0])[:60],flush=True)
print(n,k)
