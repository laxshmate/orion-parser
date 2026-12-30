R="/home/user/wt/tsd8/src/orionparser/languages/"
class F:
    def __init__(s,p): s.p=p if p[0]=="/" else R+p; s.s=open(s.p).read()
    def r(s,a,b,n=1):
        assert s.s.count(a)==n,(a,s.s.count(a)); s.s=s.s.replace(a,b)
    def cut(s,a,b,new):
        assert s.s.count(a)==1,(a,s.s.count(a)); i=s.s.index(a); j=s.s.index(b,i); s.s=s.s[:i]+new+s.s[j:]
    def w(s): compile(s.s,s.p,"exec"); open(s.p,"w").write(s.s)
