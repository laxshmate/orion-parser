"""Zl's tools: clang cache, workers, the recorded sets of Checker 5, 6, 7 (clang, 62290dfb, eb8f8583, efcee359)."""
import sys, sqlite3, tempfile, threading, json, os, subprocess, re
sys.path.insert(0,"/home/user/a9zl/ck9l/scr")
from c7 import *
Z=Path("/home/user/a9zl/mp10"); ATT=L/"att"
S5="im od sh pg as ty tys kn ct ctb sc pt vk vg".split(); S6="oa ob oc ou ov al pl af ax fm fv as2 st kr6 vb".split()
S7="na nb nc nd ne nf ng nh".split()
TREES={"6229":"/home/user/wt/ck5","eb8f":"/home/user/wt/ck6","efce":"/home/user/wt/z7","94d9":"/home/user/wt/z8"}
_l=threading.Lock(); _db=sqlite3.connect(str(Z/"clang.db"),check_same_thread=False,timeout=120)
_db.execute("create table if not exists c(k text primary key, v text)")
_db.execute("create table if not exists o(k text primary key, v text)")
_l2=threading.local()
def _get(t,k):
    with _l: r=_db.execute(f"select v from {t} where k=?",(k,)).fetchone()
    return r[0] if r else None
def _put(t,k,v):
    with _l: _db.execute(f"insert or replace into {t} values(?,?)",(k,v)); _db.commit()
def tf(): 
    if not hasattr(_l2,"d"): _l2.d=Path(tempfile.mkdtemp(prefix="zl_"))
    return _l2.d/"t.c"
def cl(s,t,m):
    k=f"{t}|{m}|{s}"; v=_get("c",k)
    if v is None:
        f=tf(); f.write_text(s.replace("\\n","\n")+"\n"); v=clang(f,t,m); _put("c",k,v)
    return v
class Ask:
    def __init__(s,t): s.t=t; s.w={}
    def __call__(s,x,m,tree=None):
        if tree is not None:
            k=f"{tree}|{s.t}|{m}|{x}"; v=_get("o",k)
            if v is not None: return v
        w=s.w.get(tree) or s.w.setdefault(tree,W(TREES[tree] if tree else os.environ.get("ZLTREE","/home/user/wt/zm"),s.t))
        f=tf(); f.write_text(x.replace("\\n","\n")+"\n"); v=w.ask(f,m)
        if tree is not None: _put("o",k,v)
        return v
    def stop(s):
        for w in s.w.values(): w.stop()
def records(s,t):
    """{(text,mode): dict(c, o=efcee, a=6229 or None, e=eb8f or None)}"""
    f=ATT/f"R_{s}_{t}.jsonl"
    if not f.exists(): f=ATT/f"N_{s}_{t}.jsonl"
    if not f.exists(): f=ATT/f"N_x{s}_{t}.jsonl"
    out={}
    for l in open(f):
        r=json.loads(l); old=r.get("old",{})
        out[r["s"],r["m"]]=dict(c=r["c"],o=r["o"],a=old.get("6229",r.get("b")),e=old.get("eb8f",r.get("e")))
    return out
