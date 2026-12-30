"""judge one input with one tree. lib(VER) -> run(name, source, ref)"""
import sys,runpy,json,subprocess,os
sys.set_int_max_str_digits(0)
W="/home/user/tsd8-work"; TREES={"T":os.environ.get("TREE","/home/user/wt/tsd8"),**{v:f"{W}/trees/{v}" for v in ("O","D2","D3","N","M5","D6","D7")}}; OLD=("O","D2","D3","N","M5","D6","D7")
def cp(src,d):
    u=src.encode("utf-16-le","surrogatepass"); f=lambda i:len(u[:2*i].decode("utf-16-le","replace")); return [d[0],f(d[1]),f(d[1]+d[2])-f(d[1])]
def fix(src,b):
    if b.get("diagnostics") and not src.isascii() and any(ord(c)>0xffff for c in src): b["diagnostics"]=[cp(src,d) for d in b["diagnostics"]]
    return b
def lib(ver):
    old=sys.argv; sys.argv=["orion.py",TREES[ver],"/dev/null","/dev/null","/dev/null"]; g=runpy.run_path("/home/user/cktsd5/orion.py",run_name="lib"); sys.argv=old
    G=g["run"].__globals__
    def deep(f):
        def h(*a,**k):
            l=sys.getrecursionlimit(); sys.setrecursionlimit(200000)
            try: return f(*a,**k)
            finally: sys.setrecursionlimit(l)
        return h
    for q in ("revive","compare_tree","compare_flat"): G[q]=deep(G[q])
    return g["run"]
class Oracle:
    def __init__(s,*a): s.p=subprocess.Popen(["node","--stack-size=3900",W+"/osrv.cjs",*a],stdin=-1,stdout=-1,text=True,encoding="utf-8",errors="surrogatepass")
    def ask(s,name,src):
        s.p.stdin.write(json.dumps({"name":name,"source":src})+"\n"); s.p.stdin.flush(); return fix(src,json.loads(s.p.stdout.readline()))
