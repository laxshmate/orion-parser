import subprocess,json,itertools
from gens import gen
L=list(itertools.islice(gen("B","2"),9500,10500)); json.dump(L,open("tmp/hang.json","w"))
i=0
while i<len(L):
    p=subprocess.Popen(["node","--stack-size=3900","osrv.cjs","notree"],stdin=-1,stdout=-1,text=True)
    import threading
    t=threading.Timer(25,p.kill); t.start()
    try: o,_=p.communicate("".join(json.dumps({"name":n,"source":s})+"\n" for n,s in L[i:]))
    finally: t.cancel()
    k=o.count("\n"); i+=k
    if i<len(L): print("TS hangs on",9500+i,L[i][0],repr(L[i][1])); json.dump(L[i],open("tmp/hang1.json","w")); i+=1
print("checked",i)
