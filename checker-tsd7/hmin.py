import subprocess,json
n,s=json.load(open("tmp/hang1.json"))
def hang(x):
    try: subprocess.run(["node","-e","const ts=require('typescript');ts.createSourceFile('x.ts',JSON.parse(process.argv[1]),99)",json.dumps(x)],timeout=4,capture_output=True); return False
    except subprocess.TimeoutExpired: return True
import re
t=re.findall(r"\w+|\s+|.",s,re.S); n=len(t)//2
print(hang(s))
while n:
    i=0
    while i<len(t):
        c=t[:i]+t[i+n:]
        if hang("".join(c)): t=c
        else: i+=n
    n//=2
m="".join(t); print(repr(m)); json.dump([m],open("tmp/hangs.json","w"))
