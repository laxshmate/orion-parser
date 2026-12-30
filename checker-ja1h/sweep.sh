. /home/user/ckja1h/new8/lib.sh
mkdir -p out/gh; : > out/changed_dummy
while read k t f; do b=$(basename $f .b); id=${k}_$b; [ -e out/gh/$id.done ] && continue
nice -n 5 python ../new7/gh.py $f out/gh/$id.new; CKTREE=/home/user/wt/ckja1g nice -n 5 python ../new7/gh.py $f out/gh/$id.old
python - $f $id $t <<'P'
import sys
f,i,t=sys.argv[1:]
r=lambda p:dict(l.rstrip("\n").split("\t",1) for l in open(p))
a,b=r("out/gh/%s.new"%i),r("out/gh/%s.old"%i); ch={n for n in a if a[n]!=b[n]}
print(i,len(a),"changed",len(ch),"exc",sum(x[:3]=="EXC" for x in a.values()),"exc-old",sum(x[:3]=="EXC" for x in b.values()),flush=True)
with open("out/changed_%s.b"%t,"a") as o:
    for p in open(f,encoding="utf-8",newline="").read().split("\1"):
        n,_,s=p.partition("\n")
        if p and n in ch: o.write("\1%s~%s\n%s"%(i,n,s))
P
touch out/gh/$id.done; done < ../new7/bundles.txt
echo SWEEPDONE
