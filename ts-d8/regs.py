import sys,re,collections
G=collections.defaultdict(list)
for f in sys.argv[1:]:
  for l in open(f):
    if not l.startswith("REG"): print(l.strip()[:300]); continue
    m=re.search(r"TS accept T (.*?)(?: ok in (.*))?$",l) or re.search(r"TS (\[\[.*?) T (.*)$",l); q=re.search(r"'kind': '(\S+)', 'type': '(\w+)', 'key': '(\w+)'",l)
    G[(l.split()[1],q.groups() if q else str(m and m[1])[:16],m and m[2])].append(l)
for k,v in sorted(G.items(),key=lambda x:-len(x[1])):
    print(len(v),k)
    for l in sorted(v,key=len)[:7]: print('    ',l[4:260].rstrip())
