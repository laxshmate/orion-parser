import json,sys
A={(l:=json.loads(x))[0]:l[1] for x in open("perf.T.txt")}
for v in sys.argv[1:]:
    B={(l:=json.loads(x))[0]:l[1] for x in open(f"perf.{v}.txt")}
    print("==",v,"slower than",v,">3x and >0.5s, or a different answer")
    for n,r in A.items():
        for a in r:
            b=next((x for x in B.get(n,[]) if x[0]==a[0]),None)
            if b and b[1]!="killed" and a[1]!="killed" and (a[1]>.5 and a[1]>3*max(b[1],.01) or str(a[2])[:3]!=str(b[2])[:3]): print("  ",n,a,b)
    print("  sum T",round(sum(a[1] for n,r in A.items() for a in r[:2] if a[1]!="killed")),v,round(sum(a[1] if a[1]!="killed" else 40 for r in B.values() for a in r)))
