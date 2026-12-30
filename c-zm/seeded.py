"""seeded.py SEED K: every Checker's generator with other seeds (SEED added) -> s<SEED>.txt (every K-th text, shuffled)"""
import sys,re,subprocess,random
from pathlib import Path
S=int(sys.argv[1]); K=int(sys.argv[2]); B=Path("/home/user/a9zl"); O=B/f"mp10/gen_{S}"
(O/"gen").mkdir(parents=True,exist_ok=True); (O/"att").mkdir(exist_ok=True)
F=[B/"ck9i/scr/gen1.py",B/"ck9i/scr/gen2.py",*[B/f"ck9j/scr/gen{i}.py" for i in(5,6,7,8)],*[B/f"ck9k/scr/g_{x}.py" for x in("af","al","fm","mi","od","ou")]]
for f in F:
    if not f.exists(): continue
    t=f.read_text()
    t=re.sub(r"random\.Random\((\d+)\)",lambda m:f"random.Random({int(m[1])+S})",t)
    for k in("ck9i","ck9j","ck9k"): t=t.replace(f"/home/user/a9zl/{k}/gen",str(O/"gen")).replace(f'Path("/home/user/a9zl/{k}")',f'Path("{O}")')
    p=O/f.name; p.write_text(t); r=subprocess.run([sys.executable,str(p)],capture_output=True,text=True); print(f.name,r.returncode,r.stdout.split("\n")[:3],r.stderr[-200:])
subprocess.run([sys.executable,str(B/"mp10/g7s.py"),str(S)],capture_output=True)
T=[]
for f in sorted((O/"gen").glob("*.txt")): T+=[l for l in f.read_text().split("\n") if l]
for f in sorted((B/"mp10/gen").glob("n?.txt")): T+=[l for l in f.read_text().split("\n") if l]
for f in sorted((O/"gen").glob("*.lst")):
    for q in f.read_text().split(): 
        x=Path(q).read_text().rstrip("\n")
        if "\\n" not in x: T.append(x.replace("\n","\\n"))
for g in("ga","gb"): T+=subprocess.run([sys.executable,str(B/f"mp10/{g}.py"),"1500",str(S)],capture_output=True,text=True).stdout.split("\n")
T=list(dict.fromkeys(t for t in T if t.strip())); random.Random(S).shuffle(T); print(len(T))
(B/f"mp10/s{S}.txt").write_text("\n".join(T[::K])+"\n"); print(len(T[::K]))
subprocess.run(["rm","-rf",str(O)])
