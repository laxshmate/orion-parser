"""vs.py BUNDLE ORACLE names: accepted programs, one line per use: javac, then every tree"""
import sys,subprocess,os,re,collections
T=["ckja1h","ckja1g","ckja1f","ckja1e","ckja1d","ckja1c"]; R=collections.OrderedDict(); H={}
for t in T:
    o=subprocess.run([sys.executable,"/home/user/ckja1h/new/sh.py",*sys.argv[1:4]],capture_output=True,text=True,env={**os.environ,"CKTREE":"/home/user/wt/"+t}).stdout
    cur=None;i=0
    for l in o.split("\n"):
        if l[:4]!="    ": cur=l;i=0; continue
        i+=1; m=re.match(r"\s+(.*) javac (\S+) (\S+) .*\| orion (.*)$",l); ok="<<<" not in m[4]; a=m[4].replace("<<<","").strip()
        R.setdefault((cur,i),[m[1],m[2]+m[3]]).append(("ok" if ok and a[0]!="?" else "OPEN" if a[0]=="?" and not ok else "o" if a[0]=="?" else "WRONG "+a))
C=collections.Counter()
for (n,i),v in R.items():
    C[tuple(v[2:])]+=1
    if len(set(v[2:]))>1 or "-a" in sys.argv: print(n[:40],v)
print("   ",T); [print("   ",q,k) for k,q in C.items()]
