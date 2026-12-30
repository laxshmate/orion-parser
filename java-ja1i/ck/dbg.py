import sys
from orionparser.graph import java_builder as JB
from orionparser.languages.java.pipeline import JavaPipeline
b,k=sys.argv[1:3]
S={p.partition("\n")[0]:p.partition("\n")[2] for p in open("/home/user/ja1i-work/b/%s.b"%b,newline="").read().split("\1") if p}
s=S[next(x for x in S if x.endswith(k))].split("\2")[0]
o=JB._Builder.choice
def ch(self,a,c,n): r=o(self,a,c,n); print("choice",s[a["range"][0]:a["range"][1]][:90],"->",r,"key",self.call_key(n,c)); return r
JB._Builder.choice=ch
u=JB._Builder.suits
def su(self,v,w,sc,m): r=u(self,v,w,sc,m); print("   suits",s[v["range"][0]:v["range"][1]],w,self.kinds(v,sc,m),r); return r
JB._Builder.suits=su
B=JB._Builder(s,"A.java",JavaPipeline().parse(s)); B.build(); print(B.learned,B.again)
