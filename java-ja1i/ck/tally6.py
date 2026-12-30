import glob,re,collections,os
W=collections.Counter(); R=collections.defaultdict(collections.Counter); acc=0; P=collections.Counter(); K=collections.Counter(); names=0
for f in sorted(glob.glob('log/*.txt')):
    b=os.path.basename(f)[:-4]
    if not re.match(r'(hands|n_|g18_|g19_|g20_|all_|o_|old_)',b): continue
    t=open(f).read()
    if not os.path.exists('log/%s.done'%b): print('NOT DONE',b)
    g=re.match(r'(n_gen\d+|g\d+|all|o_[a-z]+\d*|old|hands)',b)[1]
    m=re.findall(r"^(?:programs|files with) .*",t,re.M)
    for x in re.findall(r"'((?:TA-)?(?:WRONG|CLOSURE|CAPTURED|ACCESS|RECV|THIS|FLAGS|CONST|LABEL|VALIDATE|EXC|MISSING|EXTRA|METHOD|TYPE|ORIONREJ|ATTR|TOTAL|POS|SUPERONE))': (\d+)"," ".join(m)): K[g,x[0]]+=int(x[1])
    names+=sum(int(x) for x in re.findall(r"^\s+javac names (\d+)",t,re.M))
    W[g]+=sum(int(x) for x in re.findall(r"^\s+world OK (\d+)",t,re.M)) or sum(int(x) for x in re.findall(r"'OK': (\d+)",t)); P[g]+=sum(int(x) for x in re.findall(r"^programs (\d+)",t,re.M))or sum(int(x) for x in re.findall(r"'OK': (\d+)",t))
    for sec in re.split(r"-- against ",t)[1:]:
        o=sec[:6]
        m=re.search(r"accepted programs \d+ (\{.*\})",sec)
        if m:
            for k,v in eval(m[1]).items(): R[o][k]+=v; R[o+' '+g][k]+=v
print('programs',dict(P),sum(P.values())); print('accepted pairs',dict(W),sum(W.values()),'names',names); print('problems',dict(K))
for o in ('ckja1e','ckja1d','ckja1c'): print(o,dict(R[o]))
for o in R:
    if ' ' in o and any('right -> ' in k and 'closure' not in k for k in R[o]): print('  ',o,{k:v for k,v in R[o].items() if 'right -> ' in k and 'closure' not in k})
