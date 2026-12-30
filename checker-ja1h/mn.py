TU='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
AN=lambda t:TU+"@interface An { %s v(); }"%t
Q="class Q<X> { } "
P={
"F1plus":'class A { static boolean b; void m() { new Out() { Object z = switch (1) { default -> { if (false) { var j = j = 1; M.f(b ? new @An(v = j + E.X) Q<>() { } : null); } yield 1; } }; }; } } enum E { X } '+Q+AN("int"),
"F1neg":'class A { static boolean b; Object y = new Out() { Object z = switch (1) { default -> { if (false) { var k = k = 1; M.f(b ? new @An(v = -k) Q<>() { } : null); } yield 1; } }; }; } '+Q+AN("String"),
"F1cls":'class A { static boolean b; Object y = new Out() { Object z = switch (1) { default -> { if (false) { var k = k = 1; M.f(b ? new @An(v = k) Q<>() { } : null); } yield 1; } }; }; } '+Q+AN("Class<?>"),
"F1str":'class A { static boolean b; Object y = new Out() { Object z = switch (1) { default -> { if (false) { var k = k = 1; M.f(b ? new @An(v = "" + k) Q<>() { } : null); } yield 1; } }; }; } '+Q+AN("int"),
"F1sel":'class A { static boolean b; Object y = new Out() { Object z = switch (1) { default -> { if (false) { var k = k = 1; M.f(b ? new @An(v = (k).x) Q<>() { } : null); } yield 1; } }; }; } '+Q+AN("int"),
"F1ok":'class A { static boolean b; Object y = new Out() { Object z = switch (1) { default -> { if (false) { var k = k = 1; M.f(b ? new @An(v = k) Q<>() { } : null); } yield 1; } }; }; } '+Q+AN("int"),
"F1fin":'class A { static boolean b; Object y = new Out() { void n() { final int k = 1; M.f(b ? new @An(v = -k) Q<>() { } : null); } }; } '+Q+AN("int"),
"F1finS":'class A { static boolean b; Object y = new Out() { void n() { final String k = "a"; M.f(b ? new @An(v = k + 1) Q<>() { } : null); } }; } '+Q+AN("String"),
"F2div":'class A { static boolean b; static final boolean q = !Out.b; void m() { final int q = 2; M.f(b ? new @An(v = 1 / q) Q<>() { } : null); } } '+Q+AN("int"),
"F2divS":'class A { static boolean b; static final String q = Out.s; void m() { final int q = 2; M.f(b ? new @An(v = 1 / q) Q<>() { } : null); } } '+Q+AN("int"),
"F2mul":'class A { static boolean b; static final boolean q = !Out.b; void m() { final int q = 2; M.f(b ? new @An(v = 1 * q) Q<>() { } : null); } } '+Q+AN("int"),
"F3inst":'class A { static boolean b; final int j = 5; static Object z = switch (1) { default -> { if (false) { var j = j = 1; M.f(b ? new @An(v = j) Q<>() { } : null); } yield 1; } }; } '+Q+AN("int"),
"F3instm":'class A { static boolean b; final int j = 5; static void m() { final int j = 6; M.f(b ? new @An(v = j) Q<>() { } : null); } } '+Q+AN("int"),
"R2":'class A { static boolean b; static final int q = 1; static int i; Object z = switch (1) { default -> { if (false) { var j = j = null; var q = switch (1) { case 1 -> i; case 2 -> j; default -> -1; }; M.f(b ? new @An(v = q) Q<>() { } : null); } yield 1; } }; } '+Q+AN("int"),
"R2cls":'class A { static boolean b; static final int q = 1; Object z = switch (1) { default -> { if (false) { var j = j = null; var q = switch (1) { case 1 -> new C(); case 2 -> j; default -> new D(); }; M.f(b ? new @An(v = q) Q<>() { } : null); } yield 1; } }; } class C { } class D extends C { } '+Q+AN("int"),
"R3":'import java.lang.annotation.Target; import java.lang.annotation.ElementType; class A { static boolean b; enum String { X } <T extends String> void m() { class T { static final java.lang.String X = "s"; } M.f(b ? new @An(v = T.X) Q<>() { } : null); } } '+Q+"@Target(ElementType.TYPE_USE) @interface An { java.lang.String v(); }",
"R3loc":'import java.lang.annotation.Target; import java.lang.annotation.ElementType; class A { static boolean b; enum String { X; static void m() { final java.lang.String X = "s"; M.f(b ? new @An(v = X) Q<>() { } : null); } } } '+Q+"@Target(ElementType.TYPE_USE) @interface An { java.lang.String v(); }",
"R4":'class A { static boolean b; enum String { X; static void m() { final java.lang.String X = "s"; M.f(b ? new @An(v = X) Q<>() { } : null); } } } '+Q+AN("String"),
}
OUT=["class Out { static final boolean b = true; static final String s = \"o\"; }"]+["class Out { static final boolean b = true; static final String s = \"o\"; static final %s %s = %s; }"%(t,n,v) for n in "jkq" for t,v in (("int","9"),("String",'"o"'),("boolean","true"),("long","9L"),("double","1.5"))]+["class Out { static final boolean b = true; static final String s = \"o\"; static class %s { static final %s x = %s; static class E { static final int X = 1; } } }"%(n,t,v) for n in "jk" for t,v in (("int","9"),("String",'"o"'))]+["class Out { static final boolean b = false; static final String s = \"o\"; static class E { static final int X = 1; } static final int j = 4; }","class Out { static final boolean b = false; static final String s = \"o\"; static class E { static final String X = \"q\"; } static final int j = 4; }"]
o=[]
for n,t in P.items():
    ws=["\2w%s%d\3M.java\npackage p; class M { static %s { return x; } }\3Out.java\npackage p; %s"%("ng"[g],i,"<X> X f(X x)" if g else "Object f(Object x)",u) for g in(0,1) for i,u in enumerate(OUT)]
    if n[0]=="R": ws+=["\2x%s%d\3M.java\npackage p; class M { static %s { return x; } }\3%s"%("ng"[g],i,"<X> X f(X x)" if g else "java.lang.Object f(java.lang.Object x)",u) for g in(0,1) for i,u in enumerate(("String.java\npackage p; enum String { X }","java.java\npackage p; class java { static class lang { enum String { X } } }","Object.java\npackage p; class Object { }","Integer.java\npackage p; class Integer { }"))]
    o.append("\1%s\npackage p; %s\n%s"%(n,t,"".join(ws)))
open("out/mn.b","w").write("\n".join(o))
