"""writes tests/conformance/java_world_cases/{types,values,calls,switches}.txt"""
TU="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
TI="import java.lang.annotation.Target; import java.lang.annotation.ElementType; "
def M(g,p="package p; "): return {"M.java":p+"class M { static boolean b; static %s }\n"%("<Z> Z f(Z z) { return z; }" if g else "java.lang.Object f(java.lang.Object z) { return z; }")}
G,N=M(1),M(0); G0,N0=M(1,""),M(0,"")
F={}
def case(file,name,src,*worlds): F.setdefault(file,[]).append((name,src.strip()+"\n",worlds or (G,)))
U="M.f(M.b ? new %s Q<>() { } : null);"
Q="class Q<Z> { } "
def pk(n,t): return {n+".java":"package p; "+t+"\n"}
# ---- types
JAVA='static class java { static class lang { enum String { X }  static class annotation { @interface Documented { } } } }'
for w,im in (("an-import","import p.A.java;"),("a-static-import","import static p.A.java;"),("an-import-on-demand","import p.A.*;")):
    case("types","own-type-java-behind-%s-and-the-annotation-documented"%w,"package p;\n"+TI+im+"\nclass A { "+JAVA+' <T extends java.lang.String> void m() { class T { static final String X = "s"; } '+U%"@An(v = T.X)"+" } }\n"+Q+"@Target(ElementType.TYPE_USE) @java.lang.annotation.Documented @interface An { java.lang.String v(); }")
case("types","java-lang-string-beside-an-own-enum-string","package p;\n"+TI+'\nclass A { enum String { X } <T extends String> void m() { class T { static final java.lang.String X = "s"; } '+U%"@An(v = T.X)"+' } }\n'+Q+"@Target(ElementType.TYPE_USE) @interface An { java.lang.String v(); }",N)
case("types","string-that-no-import-brings-beside-an-own-enum-string","package p;\n"+TI+'\nclass A { enum String { X; static void m() { final java.lang.String X = "s"; '+U%"@An(v = X)"+' } } }\n'+Q+"@Target(ElementType.TYPE_USE) @interface An { String v(); }",G)
case("types","string-that-a-static-import-brings","package p;\nimport static p.A.String;\nclass A { enum String { X } <T extends String> void m() { class T { static final java.lang.String X = \"s\"; } "+U%"@An(v = T.X)"+" } }\n"+Q+TU+"@interface An { String v(); }",G)
case("types","string-that-a-static-import-of-a-method-does-not-bring","package p;\nimport static p.A.String;\nclass A { static void String() { } static class B { enum String { X } static final java.lang.String X = \"s\"; } <T extends B.String> void m() { class T { static final java.lang.String X = \"s\"; } "+U%"@An(v = T.X)"+" } }\n"+Q+TU+"@interface An { String v(); }",N)
case("types","string-and-an-import-on-demand-with-another","package p;\nimport p.A.*;\nclass A { enum Strin { X } enum String { X } static final java.lang.String k = \"s\"; <T extends String> void m() { class T { static final java.lang.String X = \"s\"; } "+U%"@An(v = T.X)"+" } }\n"+Q+TU+"@interface An { java.lang.String v(); }",N)
# Object.java / String.java of the package
SJ=pk("String","class String { }"); OJ=pk("Object","class Object { }"); JJ={"java.java":"package p; class java { static class lang { static class Object { } static class String { } static class Integer { } } }\n"}
SW=lambda vals,pre="",f="",h="java.lang.Object z":"class A { static boolean b; static final int q = 1; %s %s = switch (1) { default -> { if (false) { var j = j = null; %s var q = switch (1) { %s }; "%(f,h,pre,vals)+U%"@An(v = q)"+" } yield 1; } }; }\n"+Q+TU+"@interface An { int v(); }\n"
def V(*v): return " ".join(("default" if i==len(v)-1 else "case %d"%(i+1))+" -> %s;"%x for i,x in enumerate(v))
def sw(name,v,open_=False,pre="",f="",extra="",ws=None,h="int z",cl=""): case("switches",name,"package p;\n"+SW(v if v.__class__ is str else V(*v),pre,f,h)+cl,*(ws or ((G,N)+((extra,) if extra else ())) if open_ or ws else (N,)))
X=lambda a,*b: {**a,**{k:v for d in b for k,v in d.items()}}
sw("object-of-the-package-and-an-int",("o","j","1"),ws=(N,X(G,OJ)),f="static Object o;")
sw("object-with-a-literal-in-the-file",("o","j","1"),f="static Object o; static Object p = 1;")
sw("object-with-null-in-the-file",("o","j","1"),ws=(N,X(G,OJ)),f="static Object o; static Object p = null; static Object[] r = { };")
sw("object-of-a-field-with-a-switch",("o","j","1"),f="static Object o; static Object p = switch (1) { default -> { yield 1; } };")
sw("object-that-a-method-returns-a-literal-for",("o","j","1"),f="static Object o; static Object g() { return 1; }")
sw("object-with-a-literal-in-a-lambda-and-a-class",("o","j","1"),ws=(N,X(G,OJ)),f="static Object o; static void g() { class Object { } Object p = new Object(); class B { <Object extends Integer> void h() { Object s = null; } } }")
sw("object-of-a-local-class-with-a-literal",("o","j","1"),ws=(N,X(G,OJ)),f="static Object o; static java.lang.Object g() { class B { static class C { static final int Object = 1; } int Object = 1; } return null; }")
sw("java-lang-object-behind-a-type-java",("o","j","1"),ws=(N,),f="static java.lang.Object o;")
sw("string-of-the-package-and-a-text",("s","j",'"a"'),ws=(N,X(G,SJ)),f="static String s;")
sw("string-with-a-literal-in-the-file",("s","j",'"a"'),f='static String s = "b";')
sw("string-of-an-element-with-a-default",("s","j",'"a"'),f='static String s; @interface B { String v() default "x"; }')
sw("strings-of-the-package",("s","j","t"),f="static String s, t;",ws=(N,X(N,SJ)))
sw("call-and-object",("o","j","g()"),f="static java.lang.Object o; static int g() { return 1; } static int g(int i) { return i; }")
sw("two-calls-of-one-method",("g()","j","s"),f="static C s; static C g() { return null; }",cl="class C { }")
sw("call-of-one-of-two-methods",("s","j","g(1)"),f="static C s; static C g() { return null; } static D g(int i) { return null; }",ws=(G,),cl="class C { } class D { }") if 0 else None
sw("first-of-two-methods-with-one-name",("s","j","g(1)"),f="static C s; static C g() { return null; } static D g(int i) { return null; }",open_=True,cl="class C { } class D { }")
sw("generic-method-with-a-name-of-a-class",("s","j","g(1)"),f="static C s; static <C> C g(C c) { return c; }",open_=True,cl="class C { }")
sw("method-that-a-parent-may-have",("c","j","g()"),f="static C c; static class I extends Out { }",cl="class C { }",ws=(N,X(N,pk("Out","class Out { }"))))if 0 else None
sw("subclass-behind-the-class",("c","j","d"),f="static C c; static E d;",cl="class C { } class D extends C { } class E extends D { }")
sw("class-behind-the-subclass",("d","j","c"),f="static C c; static D d;",cl="class C { } class D extends C { }",open_=True)
sw("two-classes",("c","j","d"),f="static C c; static D d;",cl="class C { } class D { }",open_=True)
sw("interface-and-class",("i","j","d"),f="static I i; static D d;",cl="interface I { } class D implements I { }")
sw("class-with-a-parent-from-elsewhere",("c","j","d"),f="static C c; static D d;",cl="class C { } class D extends Out { }",ws=(X(N,pk("Out","class Out { }")),X(G,pk("Out","class Out { }")),X(N,pk("Out","class Out extends C { }"))))
sw("classes-with-type-arguments",("c","j","d"),f="static C<Integer> c; static C<String> d;",cl="class C<T> { }",open_=True)
sw("equal-type-arguments",("c","j","d"),f="static C<Integer> c, d;",cl="class C<T> { }")
sw("wildcards",("c","j","d"),f="static C<?> c, d;",cl="class C<T> { }",open_=True)
sw("class-without-its-type-arguments",("c","j","d"),f="static C<Integer> c; static C d;",cl="class C<T> { }")
sw("class-with-type-arguments-behind-one-without",("d","j","c"),f="static C<Integer> c; static C d;",cl="class C<T> { }")
sw("parent-with-type-arguments",("c","j","d"),f="static C<String> c; static D d;",cl="class C<T> { } class D extends C<String> { }")
sw("parent-with-other-type-arguments",("c","j","d"),f="static C<Integer> c; static D d;",cl="class C<T> { } class D extends C<String> { }",open_=True)
sw("diamond-and-type-arguments",("c","j","new C<>()"),f="static C<Integer> c;",cl="class C<T> { }",open_=True)
sw("number-and-int",("n","j","1"),f="static Number n = 5;")
sw("int-and-long",("i","j","2L"),f="static int i;",open_=True)
sw("arrays-of-primitive-types",("a","j","c"),f="static long[] a; static int[] c;",open_=True)
sw("array-of-objects-and-of-a-class",("a","j","c"),f="static java.lang.Object[] a; static C[] c;",cl="class C { }")
sw("array-of-a-class-and-of-its-subclass",("a","j","c"),f="static C[] a; static D[] c;",cl="class C { } class D extends C { }")
sw("array-of-objects-and-of-int",("a","j","c"),f="static java.lang.Object[] a; static int[] c;",open_=True)
sw("array-of-objects-and-of-arrays-of-int",("a","j","c"),f="static java.lang.Object[] a; static int[][] c;")
sw("sum-of-int-and-long",("l","j","1 + l"),f="static long l;")
sw("sum-of-int-and-long-behind-an-int",("i","j","i + l"),f="static long l; static int i;",open_=True)
sw("minus-of-a-byte",("i","j","-y","~y","+y"),f="static byte y; static int i;")
sw("minus-of-a-byte-behind-a-byte",("y","j","-y"),f="static byte y;",open_=True)
sw("shift-by-a-long",("i","j","i << l"),f="static long l; static int i;")
sw("shift-of-a-long",("i","j","l << i"),f="static long l; static int i;",open_=True)
sw("sum-with-a-text",("s","j","1 + s",'"" + 1'),f='static String s = "a";')
sw("sum-with-a-text-behind-an-int",("i","j",'i + "a"'),f="static int i;",open_=True)
sw("comparisons",("b","j","i < 2","i == 1 && b","!b","s instanceof String"),f='static int i; static String s = "a";')
sw("comparison-behind-an-int",("i","j","i < 2"),f="static int i;",open_=True)
sw("operands-of-a-condition",("l","j","b ? i : l"),f="static long l; static int i;")
sw("operands-of-a-condition-behind-the-first",("i","j","b ? i : l"),f="static long l; static int i;",open_=True)
sw("constant-that-fits-into-a-byte",("y","j","b ? y : 1"),f="static byte y;")
sw("constant-that-does-not-fit-into-a-byte",("y","j","b ? y : 1000"),f="static byte y;",open_=True)
sw("int-that-is-no-constant-beside-a-byte",("y","j","b ? y : i"),f="static byte y; static int i;",open_=True)
sw("constant-from-elsewhere-beside-a-byte",("y","j","b ? y : i"),f="static byte y; static final int i = U.i;",ws=(X(N,pk("U","class U { static final int i = 1; }")),X(G,pk("U","class U { static final int i = 1000; }"))))
sw("char-and-short",("h","j","b ? h : c"),f="static short h; static char c;",open_=True)
sw("char-and-short-are-int",("i","j","b ? h : c"),f="static short h; static char c; static int i;")
sw("least-upper-bound-of-an-operand",("b ? c : d","j","c"),f="static C c; static D d;",cl="interface I { } class C implements I { } class D implements I { }")
sw("least-upper-bound-is-no-object",("b ? c : d","j","1"),f="static C c; static D d;",cl="interface I { } class C implements I { } class D implements I { }",open_=True)
sw("two-types-without-a-common-parent",("b ? c : 1","j","2L"),f="static C c;",cl="class C { }")
sw("anonymous-class-and-its-class",("new C() { }","j","c"),f="static C c;",cl="class C { }",open_=True)
sw("class-and-an-anonymous-class-of-it",("c","j","new C() { }"),f="static C c;",cl="class C { }")
sw("local-type-behind-a-variable",("c","j","new C()"),pre="C c = null; class C { }",cl="class C { }",open_=True)
sw("local-type-as-an-argument-behind-a-variable",("c","j","new B<C>()"),pre="B<C> c = null; class C { }",cl="class C { } class B<T> { }",open_=True)
sw("this-and-its-class",("a","j","this"),f="static A a;")
sw("cast-to-a-class",("c","j","(C) o"),f="static C c; static java.lang.Object o;",cl="class C { }")
sw("cast-of-a-number",("(Integer) 1","j","2"))
sw("class-literals",("C.class","j","C.class"),cl="class C { }")
sw("class-literals-of-two-classes",("C.class","j","D.class"),cl="class C { } class D { }",open_=True)
sw("elements-of-an-array",("1","j","a[0]","a.length","aa[0][0]"),f="static int[] a; static int[][] aa;")
sw("array-and-its-element",("aa[0]","j","aa"),f="static int[][] aa;",open_=True)
sw("field-behind-a-variable",("1","j","c.i","c.d.i"),f="static C c;",cl="class C { D d; } class D { int i; }".replace("class C { D d; }","class C { int i; D d; }"))
sw("variable-with-var",("i","j","v"),pre="var v = i;",f="static int i;")
sw("assignment",("l","j","l = i","l += i","l++"),f="static long l; static int i;")
sw("assignment-behind-the-type-of-its-right-side",("i","j","l = i"),f="static long l; static int i;",open_=True)
sw("null-and-a-value",("null","c","j"),f="static C c;",cl="class C { }")
sw("value-behind-the-one-without-a-type",("j","c"),f="static C c;",cl="class C { }",open_=True)
sw("yield-in-a-try","case 1 -> { try { yield j; } finally { } } default -> { try { yield 1; } catch (RuntimeException e) { yield 2; } }",open_=True)
sw("yield-in-a-loop","case 1 -> { while (b) { yield j; } throw null; } case 2 -> { for (;;) { yield j; } } default -> { do { yield 1; } while (b); }",open_=True)
sw("yield-in-a-loop-behind-a-type","case 1 -> { while (b) { yield 1; } throw null; } default -> { do { yield j; } while (b); }")
sw("values-of-an-enum",("a","j","values()"),f="static E[] a; enum E { X; static final int q = 1; } static E[] values(int i) { return null; }",open_=True) if 0 else None
# ---- values
OUT=lambda t:pk("Out","class Out { %s }"%t)
H=lambda v,el,f="static final int k = 1;",an="@An(v = %s)",body="var k = k = 1;":"package p;\nclass A { %s java.lang.Object y = new Out() { java.lang.Object z = switch (1) { default -> { if (false) { %s "%(f,body)+U%(an%v)+" } yield 1; } }; }; }\n"+Q+"enum E { X } "+TU+"@interface An { %s v(); }\n"%el
OG,ON=X(G,OUT("")),X(N,OUT(""))
AN=lambda t:TU+"static @interface An { %s v(); }"%t
for n,v in (("member-of-a-variable","k.x"),("member-behind-parentheses","(k).x"),("member-of-a-sum","(k + 1).x"),("member-with-the-name-of-the-variable","k.k")):
    case("values",n+"-that-a-parent-from-elsewhere-may-give",H(v,"int"),OG,X(N,OUT("static final int k = 5;")) if 0 else ON)
case("values","array-with-a-member-of-the-variable",H("{ k.x, k }","int[]"),OG,ON)
case("values","array-with-a-text-and-a-number",H('{ "a", (int) k + k }',"String[]"),OG,ON)
case("values","name-that-a-parent-from-elsewhere-may-give",H("k","int"),OG,X(N,OUT("static final int k = 5;")))
case("values","minus-of-a-name-that-a-parent-may-give",H("-k","int"),OG,X(N,OUT("static final int k = 5;")))
case("values","not-of-a-name-that-a-parent-may-give",H("!k","int"),OG,X(N,OUT("static final boolean k = true; "+AN("boolean"))))
case("values","text-that-a-parent-may-give",H("k","int"),OG,X(N,OUT('static final String k = "a"; '+AN("String"))))
# an element type that is known: the annotation interface is a member of the innermost class
I=lambda v,el,b,an="@An(v = %s)",el2="":"package p;\nclass A extends Out { %s @interface An { %s v(); %s } static class B { static final int k = 3; void n() { %s "%(TU,el,el2,b)+U%(an%v)+" } } }\n"+Q+"enum E { X }\n"
def J(name,v,el,b="",ws=None,**k): case("values",name,"package p;\nclass A { static final int k = 3; %s @interface An { %s v(); %s } @interface In { int value(); } %s @interface Bn { In v(); int w(); } void m() { %s new Out() { void n() { "%(TU,el,k.get("el2",""),TU,b)+U%(k.get("an","@An(v = %s)")%v)+" } }; } }\n"+Q+"enum E { X }\n",*(ws or (OG,ON)))
# (the annotation could be inherited too: only values that no element takes decide)
case("values","division-by-a-boolean-from-elsewhere","package p;\nclass A { static final boolean q = !U.b; void m() { final int q = 2; "+U%"@An(v = 1 / q)"+" } }\n"+Q+TU+"@interface An { int v(); }",X(G,pk("U","class U { static final boolean b = true; }")))
case("values","division-by-an-int-from-elsewhere","package p;\nclass A { static final int q = U.i; void m() { final int q = 2; "+U%"@An(v = 1 / (q - 1))"+" } }\n"+Q+TU+"@interface An { int v(); }",X(G,pk("U","class U { static final int i = 1; }")),X(N,pk("U","class U { static final int i = 3; }")))
case("values","condition-from-elsewhere","package p;\nclass A { static final int q = 1; void m() { final java.lang.String q = \"a\"; "+U%"@An(v = U.c ? q : 2)"+" } }\n"+Q+TU+"@interface An { int v(); }",X(N,pk("U","class U { static final boolean c = true; }")))
case("values","condition-from-elsewhere-and-an-int","package p;\nclass A { static final long q = 5L; void m() { final int q = 7; "+U%"@An(v = U.c ? q : 2)"+" } }\n"+Q+TU+"@interface An { int v(); }",X(G,pk("U","class U { static final boolean c = true; }")))
case("values","condition-from-elsewhere-and-two-ints","package p;\nclass A { static final int q = 5; void m() { final byte q = 7; "+U%"@An(v = U.c ? q : 200)"+" } }\n"+Q+TU+"@interface An { byte v(); }",X(G,pk("U","class U { static final boolean c = true; }")) if 0 else X(N,pk("U","class U { static final boolean c = true; }"))) if 0 else None
case("values","unknown-name-in-a-sum","package p;\nclass A { static final int q = 5; void m() { final java.lang.String q = \"a\"; "+U%"@An(v = q - U.i)"+" } }\n"+Q+TU+"@interface An { double v(); }",X(N,pk("U","class U { static final int i = 1; }")))
case("values","unknown-name-that-makes-a-text","package p;\nclass A { static final int q = 5; void m() { final java.lang.String q = \"a\"; "+U%"@An(v = q + U.i)"+" } }\n"+Q+TU+"@interface An { String v(); }",X(G,pk("U","class U { static final int i = 1; }")),X(N,pk("U","class U { static final String i = \"b\"; }")))
case("values","enum-constant-from-elsewhere","package p;\nclass A { static final int q = 5; void m() { final java.lang.String q = \"a\"; M.f(M.b ? new @An(v = U.i, w = q) Q<>() { } : new @An(v = E.X, w = q) Q<>() { }); } }\n"+Q+"enum E { X } "+TU+"@interface An { E v(); int w(); }",X(N,pk("U","class U { static final int i = 1; }"),{"U.java":"package p; enum U { i }\n"}) if 0 else N) if 0 else None
case("values","var-with-a-value-from-elsewhere","package p;\nclass A { static final int q = 5; void m() { final var q = U.c ? \"a\" : U.s + 1; "+U%"@An(v = q)"+" } }\n"+Q+TU+"@interface An { int v(); }",X(N,pk("U","class U { static final boolean c = true; static final String s = \"s\"; }"))) if 0 else None
case("values","var-with-a-text-from-elsewhere","package p;\nclass A { static final int q = 5; void m() { final var q = \"a\" + U.s; "+U%"@An(v = q)"+" } }\n"+Q+TU+"@interface An { int v(); }",X(N,pk("U","class U { static final int s = 1; }")))
case("values","var-with-a-number-from-elsewhere","package p;\nclass A { static final java.lang.String q = \"a\"; void m() { final var q = 1 * U.s; "+U%"@An(v = q)"+" } }\n"+Q+TU+"@interface An { double v(); }",X(G,pk("U","class U { static final int s = 1; }")))
case("values","name-that-is-a-condition","package p;\nimport static p.U.*;\nclass A { static final int q = 5; void m() { final var q = c; M.f(c ? new @An(v = q + 1) Q<>() { } : null); } }\n"+Q+TU+"@interface An { int v(); }",X(N,pk("U","class U { static final boolean c = true; }")))
case("values","name-that-is-a-condition-elsewhere","package p;\nimport static p.U.*;\nclass A { static final int q = 5; int n(int i) { return c ? 1 : 2; } class B extends Out { void m() { final var q = c; M.f(M.b ? new @An(v = q + 1) Q<>() { } : null); } } }\n"+Q+TU+"@interface An { int v(); }",*(X(m,pk("U","class U { static final boolean c = true; }"),OUT("static final int c = 1;"+q)) for m,q in ((G,""),(N," static final int q = 9;"))))
# ---- calls
C=lambda a,b,el="int",t1="int",v1="1",t2="java.lang.String",v2='"a"',more="":"package p;\nclass A { static final %s k = %s; static final %s q = %s; %s void m() { final %s k = %s; final %s q = %s; %s } }\n"%("int","1","int","1",more,"int","2",t2,v2,a+" "+b)+"class Q<Z> { } class Q2<Z> { } "+TU+"@interface An { %s v(); }\n"%el
K="M.f(%s);"; kn=lambda n,c="Q<>":"new @An(v = %s) %s() { }"%(n,c)
case("calls","later-call-of-the-same-method",C(K%("M.b ? %s : null"%kn("k")),K%("M.b ? null : %s"%kn("q"))),N)
case("calls","earlier-call-of-the-same-method",C(K%("M.b ? null : %s"%kn("q")),K%("(M.b ? %s : %s)"%(kn("k"),kn("k")))),N)
M2=lambda a,b:{"M.java":"package p; class M { static boolean b; static %s static %s static %s }\n"%("<Z> Q<Z> f(Q<Z> z) { return z; }" if a else "Q<java.lang.String> f(Q<java.lang.String> z) { return z; }","<Z> Q2<Z> f(Q2<Z> z) { return z; }" if b else "Q2<java.lang.String> f(Q2<java.lang.String> z) { return z; }","<Z> Z g(Z z) { return z; }" if b else "java.lang.Object g(java.lang.Object z) { return z; }")}
case("calls","call-with-another-class",C(K%("M.b ? %s : null"%kn("k","Q2<>")),K%("M.b ? null : %s"%kn("q"))),M2(0,0),M2(0,1))
case("calls","call-of-another-method",C("M.g(M.b ? %s : null);"%kn("k","Q2<>"),K%("M.b ? null : %s"%kn("q"))),M2(0,0),M2(0,1))
M3=lambda a,b:{"M.java":"package p; class M { static boolean b; static %s static %s }\n"%("<Z> Z f(Z z) { return z; }" if a else "java.lang.Object f(java.lang.Object z) { return z; }","<Z> Z f(int i, Z z) { return z; }" if b else "java.lang.Object f(int i, java.lang.Object z) { return z; }")}
case("calls","call-with-another-number-of-arguments",C("M.f(1, M.b ? %s : null);"%kn("k"),K%("M.b ? null : %s"%kn("q"))),M3(0,0),M3(0,1))
case("calls","call-of-an-own-method",C("f(M.b ? %s : null);"%kn("k"),"f(M.b ? %s : null);"%kn("q"),more="static java.lang.Object f(java.lang.Object z) { return z; }"),N)
case("calls","call-of-a-method-with-one-name-in-two-classes","package p;\nclass A { static final int k = 1; static final int q = 1; static java.lang.Object f(java.lang.Object z) { return z; } void m() { final java.lang.String q = \"a\"; f(M.b ? new @An(v = q) Q<>() { } : null); } class B extends Out { static final int k = 1; void n() { final int k = 2; f(M.b ? new @An(v = k) Q<>() { } : null); } } }\n"+Q+TU+"@interface An { int v(); }\n",X(N,OUT("static java.lang.Object f(java.lang.Object z) { return z; }")),X(N,OUT("static <Z> Z f(Z z) { return z; }")))
case("calls","type-of-a-call-that-a-parent-may-give","package p;\nclass A extends Out { static final int k = 1; static final int q = 1; void m() { final java.lang.String q = \"a\"; final int k = 2; M.f(M.b ? new @An(v = k) Q<>() { } : null); M.f(M.b ? new @An(v = q) Q<>() { } : null); } "+TU+"@interface An { int v(); } }\n"+Q,X(N,OUT("")))
case("calls","call-beside-a-variable-without-a-type","package p;\nclass A { static final int k = 1; static final int q = 1; static <Z> Z g(Z z, java.util.function.Consumer<Z> c) { return z; } java.lang.Object z = switch (1) { default -> { if (false) { final java.lang.String q = \"a\"; final int k = 2; var j = j = null; M.f(M.b ? new @An(v = k) Q<>() { } : null); } yield 1; } }; }\n"+Q+TU+"@interface An { int v(); }\n",G,N)

# ---- what the mutations showed
E1="class A { enum String { X; void m() { final var X = \"s\"; "+U%"@An(v = X)"+" } } }\n"
case("types","java-lang-string-that-inherits-an-own-enum","package p;\n"+TI+"\n"+E1+Q+"@Target(ElementType.TYPE_USE) @java.lang.annotation.Documented @interface An { java.lang.String v(); }",G,X({"M.java":N["M.java"].replace("java.lang.Object","Object")},{"java.java":"package p; class java { static class lang extends A { static class annotation { @interface Documented { } } } }\n"}))
case("types","string-that-a-static-import-may-not-bring","package p;\nimport static p.U.String;\nclass A { static final int k = 1; void m() { final var k = \"s\"; "+U%"@An(v = k)"+" } }\n"+Q+TU+"@interface An { String v(); }",X(G,pk("U","class U { static void String() { } }")))
case("types","own-enum-string-behind-a-static-import-on-demand","package p;\nimport static p.A.java.*;\nclass A { static class java { enum Strings { X; void m() { final var X = \"s\"; "+U%"@An(v = X)"+" } } } }\n"+Q+TU+"@interface An { Strings v(); }",N)
case("types","private-enum-string-and-an-import-on-demand","package p;\nimport p.A.*;\nclass A { private enum String { X; void m() { final var X = \"s\"; "+U%"@An(v = X)"+" } } }\n"+Q+TU+"@interface An { String v(); }",G)
case("types","element-of-a-type-that-a-parent-may-give","package p;\nclass P { enum String { X; void m() { final var X = \"s\"; "+U%"@A.An(v = X)"+" } } }\nclass A extends Out { "+TU+"@interface An { String v(); } }\n"+Q,X(G,OUT("")),X(N,pk("Out","class Out extends P { }")))
case("types","enum-constants-of-two-enums","package p;\nclass A { <T extends E> void m() { enum T { X } "+U%"@An(v = T.X)"+" } }\n"+Q+"enum E { X } "+TU+"@interface An { E v(); }",G)
case("types","constant-of-an-enum-and-a-variable-without-a-type","package p;\nenum E { k; int z = switch (1) { default -> { if (false) { var k = k = 1; "+U%"@An(v = k)"+" } yield 1; } }; }\n"+Q+TU+"@interface An { E v(); }",N)
case("types","parent-java-lang-object","package p;\nclass B0 { static final int k = 1; static class A extends java.lang.Object { static final java.lang.String s = \"s\"; "+TU+"@interface An { int v(); } void m() { final int k = 2; "+U%"@An(v = k)"+" } } }\n"+Q,G)
case("types","parent-object-of-the-package","package p;\nclass B0 { static final int k = 1; static class A extends Object { "+TU+"@interface An { int v(); } void m() { final int k = 2; "+U%"@An(v = k)"+" } } }\n"+Q,G,X(N,pk("Object","class Object { static final int k = 9; }")))
case("types","own-enum-string-is-no-constant","package p;\nimport p.A.String;\nclass A { enum String { X } static final java.lang.String k = \"s\"; void m() { final String k = U.s; "+U%"@An(v = k)"+" } }\n"+Q+TU+"@interface An { java.lang.String v(); }",X(N,pk("U","class U { static final A.String s = A.String.X; }")))
sw("class-of-an-element-with-type-arguments",("c","j","C.class"),f="static Class c; @interface B { Class<?> v(); }",cl="class C { }")
sw("class-that-the-package-may-have",("c","j","C.class"),f="static Class c;",cl="class C { }",ws=(N,X(G,pk("Class","class Class { }"))))
sw("second-of-two-methods-with-one-name",("s","j","g(1)"),f="static D g(int i) { return null; } static C s; static C g() { return null; }",open_=True,cl="class C { } class D { }")
case("switches","method-that-a-parent-may-have","package p;\n"+SW(V("1","j",'g("a")'),f="static int g(java.lang.Object o) { return 1; }").replace("class A {","class A extends Out {"),X(N,OUT("")),X(G,OUT("static java.lang.String g(java.lang.String s) { return null; }")))
case("switches","values-of-an-enum","package p;\n"+SW(V("c","j","values()"),f="static C c; static C values(int i) { return null; }",h="static int z").replace("class A {","enum A { K; ")+"class C { }\n",N,G)
case("values","text-from-a-parent-and-a-number","package p;\nclass A { static class B extends Out { "+TU+"@interface An { java.lang.String v(); } void n() { final int k = 2; "+U%"@An(v = k)"+" } } }\n"+Q,X(N,OUT('static final java.lang.String k = "a";')))
B2="class A { class B extends Out { "+TU+"@interface An { int v(); int w(); In n(); } @interface In { int value(); } java.lang.Object z = switch (1) { default -> { if (false) { var k = k = 1; "
def B3(name,an,*ws): case("values",name,"package p;\n"+B2+U%an+" } yield 1; } }; } }\n"+Q,*ws)
B3("two-elements-with-one-name","@An(v = k, w = k.x, n = @In(1))",OG,ON)
B3("name-in-an-annotation-in-an-annotation","@An(v = k, w = 1, n = @In((k).x))",OG,ON)
B3("variable-without-a-type-behind-a-cast","@An(v = (int) k, w = 1, n = @In(1))",X(N,OUT("static final int k = 5;")))
B3("variable-without-a-type-behind-a-cast-of-another-element","@An(v = k, w = (int) k, n = @In(1))",X(N,OUT("static final int k = 5;")))
case("values","three-conditions-from-elsewhere","package p;\nclass A { static final int q = 1; void m() { final java.lang.String q = \"a\"; "+U%"@An(v = (U.a ? q : 2) + (U.a ? q : 2) + (U.a ? 3 : 4))"+" } }\n"+Q+TU+"@interface An { int v(); }",X(N,pk("U","class U { static final boolean a = true; }")))
case("values","condition-from-elsewhere-and-a-byte","package p;\nclass A { static final int q = 200; void m() { final java.lang.String q = \"a\"; "+U%"@An(v = U.a ? q : 2)"+" } }\n"+Q+TU+"@interface An { byte v(); }",X(N,pk("U","class U { static final boolean a = false; }")))
case("calls","call-of-a-method-with-one-name-in-a-class-and-its-member","package p;\nclass A { static final int q = 1; static java.lang.Object f(java.lang.Object z) { return z; } void m() { final java.lang.String q = \"a\"; f(M.b ? new B.@An(v = q) Q<>() { } : null); } static class B extends Out { static class Q<Z> { } static final int k = 1; void n() { final int k = 2; f(M.b ? new @An(v = k) Q<>() { } : null); } } }\n"+TU+"@interface An { int v(); }\n",X(N,OUT("static java.lang.Object f(java.lang.Object z) { return z; }")),X(N,OUT("static <Z> Z f(Z z) { return z; }")))
sw("anonymous-class-with-type-arguments",("c","j","new C<Integer>() { }"),f="static C<Integer> c;",cl="class C<T> { }")
case("values","member-of-a-constant-that-the-other-variable-hides","package p;\nclass C { }\nclass A extends Out { java.lang.Object z = switch (1) { default -> { var j = new C() { java.lang.Object f = switch (1) { default -> { var j = h(switch (1) { default -> { switch (1) { case 1: final double j = 1.5; default: if (false) { "+U%"@An(v = 1 + j.x.y)"+" } } yield 1; } }); yield 1; } }; }; yield 1; } }; static java.lang.Object h(java.lang.Object x) { return x; } "+TU+"@interface An { double v(); } }\n"+Q,OG)
case("switches","class-of-one-name-in-two-parents","package p;\n"+SW(V("c","j","bb.c"),f="static C c; static B bb; static class B extends Out2 { C c; }").replace("class A {","class A extends Out {")+"class C { }\n",X(N,OUT(""),pk("Out2","class Out2 { }")),X(G,OUT("static class C { }"),pk("Out2","class Out2 { static class C { } }")))
case("switches","this-of-a-class-with-type-variables","package p;\n"+SW(V("a","j","this"),f="static A<Integer> a;").replace("class A {","class A<T> {"),N,G)
if __name__=="__main__":
    import sys,os
    D="/home/user/wt/ja1i/tests/conformance/java_world_cases/"
    for f,l in F.items():
        open(D+f+".txt","w").write("".join("//# %s\n%s%s"%(n,s,"".join("//@@\n"+"".join("//@ %s\n%s"%(a,t) for a,t in w.items()) for w in ws)) for n,s,ws in l))
    print({f:len(l) for f,l in F.items()})
