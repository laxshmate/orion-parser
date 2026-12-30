import sys,json,collections
C=collections.defaultdict(list)
for l in open(sys.argv[1]):
    a=json.loads(l)
    if a["k"]!="differ-false-reject": continue
    s=a["source"]; o=a["r"]["got"][1]; import re
    pre=re.findall(r"[\w$]+|\s+|.",s[max(0,o-30):o]); pre=[("W" if x.isalnum() and not x.islower() else x) for x in pre if not x.isspace()][-2:]
    C[(tuple(pre), re.match(r"[\w$]+|.|$",s[o:],re.S)[0][:9])].append(s[max(0,o-60):o]+"⟦"+s[o:o+25])
for k,v in sorted(C.items(),key=lambda x:-len(x[1]))[:int(sys.argv[2])]: print(len(v),k,repr(sorted(v,key=len)[:3])[:260])
