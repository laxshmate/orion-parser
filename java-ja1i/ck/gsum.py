import re,sys,collections
t=open(sys.argv[1]).read().split("### "); print(t[0].strip()); n=int(sys.argv[2]) if len(sys.argv)>2 else 10
for p in t[1:n+1]:
    h,*l=p.split("\n     "); a=h.split("\n")[0]; src=h.split("\n",1)[1].strip()
    print("###",a,re.findall(r"class A[^{]*",src)[0], re.findall(r"@interface An \{[^}]*",src))
    for x in l: print("     ",x.replace("メソッドの選択をしていない","METH").replace("親をまだ解けない型から継承したメンバかもしれない","INH").strip()[:170])
