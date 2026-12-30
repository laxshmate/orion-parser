import sys,json,itertools
from gens import gen
g,seed,n=sys.argv[1],sys.argv[2],int(sys.argv[3])
seen=set()
for a,s in itertools.islice(gen(g,seed),n):
    if (a,s) not in seen: seen.add((a,s)); print(json.dumps({"name":a,"source":s}))
