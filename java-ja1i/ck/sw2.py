"""sw.b with other files of the package named like types of java.lang"""
S=open("/home/user/ja1i-work/b/sw.b").read(); o=[]
X=["String.java\npackage p; class String { }","String.java\npackage p; enum String { X }","Object.java\npackage p; class Object { }","Integer.java\npackage p; class Integer { }","Class.java\npackage p; class Class<T> { }","Long.java\npackage p; class Long { }"]
for p in S.split("\1")[1:]:
    head,_,w=p.partition("\n\2")
    o.append("\1"+p.rstrip("\n")+"".join("\2w%s%d\3M.java\npackage p; class M { static %s { return x; } }\3%s"%("ng"[g],i,"<X> X f(X x)" if g else "java.lang.Object f(java.lang.Object x)",x) for g in (0,1) for i,x in enumerate(X))+"\n")
open("/home/user/ja1i-work/b/sw2.b","w").write("".join(o)); print(len(o))
