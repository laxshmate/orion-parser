"""r3.py: element type String / java.lang.String and an enum String (Class) of the file that cannot be that type; every other file is tried"""
import itertools
o=[]; TG={"imp":("import java.lang.annotation.Target; import java.lang.annotation.ElementType;","@Target(ElementType.TYPE_USE)"),"dem":("import java.lang.annotation.*;","@Target(ElementType.TYPE_USE)"),"full":("","@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE)"),"annimp":("import java.lang.annotation.Target;","@Target(java.lang.annotation.ElementType.TYPE_USE)")}
FORMS={ # members of A, name of the enum = String
 "tv":'static enum String { X, k } <T extends String> void m() { class T { static final java.lang.String X = "s"; } M.f(b ? new @An(v = T.X) Q<>() { } : null); }',
 "loc":'static enum String { X, k } void m() { class String { static final java.lang.String X = "s"; } M.f(b ? new @An(v = String.X) Q<>() { } : null); }',
 "body":'static enum String { X, k; void m() { final java.lang.String X = "s"; M.f(b ? new @An(v = X) Q<>() { } : null); } }',
 "body2":'static enum String { X, k; static class I { void m() { final java.lang.String X = "s"; M.f(b ? new @An(v = X) Q<>() { } : null); } } }',
 "sta":'static enum String { X, k } static class T { static final String X = String.X; } void m() { class T { static final java.lang.String X = "s"; } M.f(b ? new @An(v = T.X) Q<>() { } : null); }',
 "simp":'static enum String { X, k } void m() { final java.lang.String X = "s"; M.f(b ? new @An(v = X) Q<>() { } : null); }',
 "param":'static enum String { X, k } static class T { static final java.lang.String X = "s"; } <T extends String> void m() { M.f(b ? new @An(v = T.X) Q<>() { } : null); }'}
OTH=[""]+["\3java.java\npackage p; class java { static class lang { %s %s } }"%(s,a) for s in("enum String { X, k }",'static class String { static final int X = 1; }') for a in("",'static class annotation { @interface Target { ElementType value(); } enum ElementType { TYPE_USE } }')]+["\3String.java\npackage p; "+s for s in("enum String { X, k }","@interface String { int X = 1; }","class String { }")]
for (tn,(im,tg)),(fn,f),el,imp,place in itertools.product(TG.items(),FORMS.items(),("java.lang.String","String","java.lang.String[]"),("","import p.A.String;","import static p.A.String;","import p.A.*;","import static p.A.String.*;"),("top","member")):
    if fn=="simp" and "String.*" not in imp: continue
    an="%s @interface An { %s v(); }"%(tg,el)
    t="package p; %s %s class A { static boolean b; %s %s } class Q<Z> { } %s"%(im,imp,f,an if place=="member" else "",an if place=="top" else "")
    ws=["\2w%s%d\3M.java\npackage p; class M { static %s { return x; } }%s"%("ng"[g],i,"<X> X f(X x)" if g else "Object f(Object x)",z) for g in(0,1) for i,z in enumerate(OTH)]
    o.append("\1%s.%s.%s.%s.%s\n%s\n%s\n"%(fn,tn,el,imp.replace("import ","").replace(" ","-").rstrip(";") or "noimp",place,t,"".join(ws)))
open("out/r3.b","w").write("".join(o)); print(len(o))
