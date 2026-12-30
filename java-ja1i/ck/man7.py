import json,re,collections,subprocess
from ck import read_bundle
L=[tuple(x[:3]) for x in json.load(open('out/left7.json')) if x[0][:3]=='gen' and x[2][0]!='v']
S={}; 
gen="static <X> X f(X x) { return x; } static <X> X f(int i, X x) { return x; } static <X> void b(X a, X b) { } static <X> void va(X... x) { }"; non="static Object f(Object x) { return x; } static Object f(int i, Object x) { return x; } static void b(Object a, Object b) { } static void va(Object... x) { }"
outs={'S':'static final int k = 90; static class S { static final int k = 92; }','0':'','k':'static final int k = 90;','P':'static class P { static final int k = 1; static class S { static final int k = 2; } static class T { static final int k = 3; } }','PV':'static class PV { static final int k = 4; static class S { static final int k = 5; } } static class PN { static final int k = 4; static class S { static final int k = 5; } } static class PS { static final int k = 4; static class S { static final int k = 5; } }','C':'static class C { static final int k = 6; static class T { static final int k = 6; } } static final int k = 90;','T':'static class T { static final int k = 3; static class S { static final int k = 5; } }'}
with open('out/_m7.b','w') as o:
    for b,n in sorted({x[:2] for x in L}):
        p='/home/user/ckja1f/new6/out/' if b[:5] in('gen18','gen19','gen20') else '/home/user/ja1f-work/ck/new/out/' if b[:5] in('gen16','gen17') else '../new/out/'
        s,*w=read_bundle(p+b+'.b')[n].split('\2'); o.write('\1%s~%s\n'%(b,n)+s)
        for gn,g in(('g',gen),('n',non)):
            for on,ob in outs.items():
                fs=[]
                for f in w[0].split('\3')[1:]:
                    if f.startswith(('Out.java','Outside.java')): nm=f.split('.')[0]; f=nm+'.java\nclass %s { %s }'%(nm,ob)
                    if f.startswith(('M.java','A0.java')):
                        if b[:5]=='gen19': f='M.java\nclass M { static boolean b; static Object o; static void g(java.util.function.Supplier<Object> s) { } %s } class G<Z> { %sG(Object z) { } } class H { %sH(Object z) { } }'%(g,*(["<Y> "]*2 if gn=='g' else ["",""]))
                        elif b[:5] in('gen16','gen17'): f='A0.java\nclass A0 { static boolean b; static Object o; %s } class G<Z> { G(Object z) { } } class H { %sH(Object z) { } }'%(g,"<Y> " if gn=='g' else "")
                    fs.append(f)
                o.write('\2'+'\3'.join(['w'+gn+on]+fs))
subprocess.run(["bash","-c",". ./env.sh; worp run out/_m7.b out/_m7.o 2>/dev/null"])
A=collections.defaultdict(lambda: collections.defaultdict(set)); ok=False
for l in open('out/_m7.o'):
    r=l.rstrip('\n').split('\t')
    if r[0]=='#': q,w=r[1].split('@'); ok=False
    elif r[0]=='OK': ok=True
    elif r[0]=='N' and ok: A[q,r[1]][r[5]].add(w)
C=collections.Counter()
for b,n,k in L:
    if k[0]=='v': continue
    a=A[b+'~'+n,k]; C[len(a)>1]+=1; print(len(a)>1,b,n,k,{x:sorted(y)[:2] for x,y in a.items()})
print(C)
