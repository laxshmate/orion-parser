"""Java sources for check_java_positions.py: every kind of node, the kinds the JDK's own sources never use, and the
places where offsets are easy to get wrong.  javac has to accept each one in its parser; what the ranges are is asked
of javac, not written down here."""

CASES = {
    "escaped brackets of type arguments": r"class A { B<C<D\u003e\u003e a; B<C<D<E\u003e>\u003e b; B<C<D>\u003e c; B<C<D\u003e> d; "
        r"Object o = new B<C<D\uu003e\u003e(); B<C<D>[]\u003e e; B<? extends C<? super D<E\u003e\u003e\u003e f; B<@X ? extends @Y C<D\u003e\u003e g; "
        r"B<@X C<D\u003e\u003e.F h; <T extends B<C<D\u003e\u003e\u003e void m() { } <T extends B<C\u003e, U extends @X B<C<D\u003e>\u003e void n() { } "
        r"boolean i = x instanceof B<C<D\u003e\u003e && y instanceof B<C<?\u003e\u003e, j = z instanceof B<C<?>\u003e; }",
    "annotated references as operands": "class A { boolean a = @X B::c == d, b = @X B::c == d == e && f; Object g = @X B::c != null ? d : e, "
        "h = @X B::c + 1 instanceof I, i = @X B::c instanceof I, j = x + @X B::c, k = c ? @X B::c : @X B::d; void f() { if (@X B::c) ; "
        "while (@X B::c == 1) ; f(@X B::c == d); return @X B::c; } int s = switch (@X B::c) { case 1 -> @X B::c == 1; case 2 -> @X B::c; }; "
        "Object l = () -> @X B::c == 1; int[] m = { @X B::c, @X B::d == 1 }; }",
    "annotated references behind casts": "class A { Object a = (B<C>) @X D::e, b = (B[]) @X int[]::new, c = (B<C> & D) @X E::f, d = (int) @X G::h, "
        "e = (B<C>) (D<E>) @X F::g, f = (B<C>) +1, g = (B<C>) - x, h = (B[]) ++y; }",
    "final before record patterns": "class A { boolean p = o instanceof final B(final C(var x), int y); void f(Object o) { switch (o) { "
        "case final B(int a) -> { } case B(int a, final C(int b)) -> { } case final D<E>(final int c) when c > 1 -> { } default -> { } } } }",
    "annotated references as arguments": "enum A { P(@X String::new), Q(@X B::c, @X B::d) { }, R(@X B::c == 1), S(1, @X B::c); }",
    "Ctrl-Z behind a module": "module m { }\n/* c */ // d\n\x1a",
    "escaped Ctrl-Z behind a module": "open module m { requires a; } \\u001a",
    "Ctrl-Z behind a class": "class A { }\n\x1a",
    "annotations on the brackets of every variable": "class A { int a, b @X [], c @Y [] @Z(1) [] = d, e[] @X []; void f() { int g[], h @X []; for (int i, j @X []; ; ) ; } }",
    "empty documentation comments": "/**/ class A { /***/ int a; /** */ void f() { } /** * */ int b, c; /** x */ /**/ int d; /*\\u002a/ int e; /** */ // x\n int g; }\n/**\n *\n */ class B { }",
    "empty file": "",
    "only comments": "// one\n/* two */\n",
    "only a doc comment": "/** nothing */\n",
    "semicolons only": ";;\n ;\n",
    "imports and semicolons": "/** unit */ import a.b;\nimport static a.b.c;import a.*; import static a . b . * ;\n;\n;",
    "package only": "/** p */ @A @B(1) package a . b /* c */ . c ; ",
    "stray semicolons": "/** first */ ; /** second */ ; /** third */ class A { ; ; } ; interface B { ; } ;",
    "semicolon without doc": "; /** d */ class A { }",
    "package and semicolon": "package p; ; /** d */ class A { }",
    "module": "import a.B;\n/** m */ @B module m.n . o { requires a; requires transitive b.c; requires static transitive d; "
              "exports p.q; exports p to a, b.c; opens r; opens r.s to t; uses U.V; provides S with a.X, Y; }\n// end\n",
    "open module": "/** m */ open  module m { }",
    "annotated open module": "@A(x = 1) open module m { requires transitive; }\n\n",
    "types": "abstract strictfp class A<T, @X U extends T & I<U> & @Y a.J> extends @E B<T>.C implements I<U>, a.b.J, @F K { }\n"
             "sealed interface I<T> extends J, a.K<T> permits A, b.B { }\nnon-sealed class N implements I { }\n"
             "public non-sealed /* c */ abstract class P implements I { }\n"
             "@A @interface Q { int a() default 1; String[] b() default {}; @B Class<?> c()[] default { }; int D = 1, E[] = { 1 }; class R { } ; }\n"
             "@interface S { }\npublic @interface T { }\n",
    "enums": "enum A { }\nenum B { , }\nenum C { ; int x; }\nenum D implements I { X, @P /** y */ Y(), Z(1, 2), /** w */ @Q(1) W { }, V() { int a; }, "
             "U(3) { void f() { } }, ; D() { } /** f */ int f, g; }\npublic enum E { A, B }\n",
    "records": "record A() { }\nrecord B<T extends I>(@P int a, String... b) implements I { /** c */ public @X B { } static int z; B(int q) { this(q, null); } }\n"
               "class C { void f() { record D(int x) { D { } } final record E(int... y) { } enum F { G } interface H { } @A class J { } abstract class K { } /** l */ class L { } } }\n"
               "record M(int @A [] @B [] c, @X List<int[]> @D ... d) { M { } }",
    "members": "class A { static { } { } static /* s */ { int x; } int a, b[], c = 1, d[][] = { { 1 }, { } }, e; final @X int[] f [] = null, g; "
               "A() { } public <T> A(T t) throws E, a.F, @X G { super(); } <T> void m() { } <T, U> @A @B int n() { return 1; } "
               "public <T> @A T o()[] { return null; } abstract int p() @X [] @Y []; void q(final int x, @A final String y[], int... z) { } "
               "native void r(A this, int x); void s(@X A this) { } class I { I(A A.this) { } } int[] t()[] { return null; } }",
    "comments in names": "import a /*1*/ . /*2*/ b . // 3\n c;\nclass A { a . /*c*/ b f = a\n.\nb\n. c ; Object g = a . b . /* x */ c ( ) . d ; "
                         "a . b < c > . /* y */ d < e > h; int /* z */ [ /* w */ ] /* v */ [ ] i; }",
    "type arguments": "class A { List<List<String>> a; Map<K, List<List<V>>> b; A<B<C<D<E>>>>c; List<int[]>[] d; List<? extends List<? super T>> e; "
                      "List<?> f; List<@X ?> g; List<@X @Y ? extends @Z T> h; A<B>.C<D<E>>[][] i; a.b.C<D>.E<F>.G j; Object k = new A<B<C<D>>>(); "
                      "Object l = a.<B<C>>m(); Object n = (A<B<C>>) o; boolean p = q instanceof A<B<C<?>>>; }",
    "diamonds": "class A { Object a = new B<>(); Object b = new a.b.C < /* d */ >(1) { int x; }; Object c = d.new E<>(); Object f = this.new <T> G<U>(); "
                "Object h = new A<B>.C<>(); Object i = new <T> J(); Object k = new @X L<>(); Object m = new a.@X N<>(); Object o = new A<B>.@X P<>() { }; "
                "Object q = a.b.new R(); Object s = new T() { }.u; }",
    "type annotations": "class A { @X String @Y [] @Z [] a; java.lang.@X String b; java.util.@X Map.@Y Entry<@Z K, V> c; Object d = (@X String) e; "
                        "Object f = (@X @Y a.@Z B & @W C) g; Object h = new @X int @Y [1] @Z [2] @W []; Object i = new int @X [] @Y [] { { 1 } }; "
                        "Object j = new @X String @Y [] { }; Object k = new a.@X B[3]; boolean l = m instanceof @X String; boolean n = m instanceof @X @Y String[]; "
                        "boolean n2 = m instanceof @X a.B<C>; @X int @Y [] o() @Z [] { return null; } A<B>.@X C<D> p; "
                        "Supplier q = @X A::new; Supplier r = @X @Y int @Z []::new; Supplier s = @X a.B<C>::d; Supplier t = @X a.b.C::<T>d; "
                        "Supplier r2 = @X String[]::new; Supplier r3 = @X A<B>[]::new; Object u = new @X(1) a.b.@Y(c = 2) C(); }",
    "ellipsis annotations": "class A { void a(String @X ... x) { } void b(int @X ... x) { } void c(String[] @X ... x) { } void d(String @X [] @Y [] @Z @W ... x) { } "
                            "void e(@P List<A> @X ... x) { } void f(a.b @X ... x) { } void g(int[]... x) { } void h(int[][]... x) { } void i(a.@X B @Y ... x) { } "
                            "void j(int[][] @X ... x) { } void k(A<B>.C @Y ... x) { } void l(final A<B>.C<D> @Y [] @X ... x) { } void m(A... x) { } }",
    "annotations": "@A @B() @C(1) @D(x = 1) @E(x = 1, y = { 1, 2, }) @F({ }) @G({ , }) @H(@I) @J({ @K, @L(1) }) @a.b.M(n = @O(p = \"\")) @P(-1) @Q(1 + 2) class A { }",
    "statements": "class A { void f() { ; { } if (a) b(); if ((a)) ; else c = 1; while (a) ; do ; while (a); do { } while ((b)) ; for (;;) ; "
                  "for (int i = 0, j[] = { 1 }; i < 1; i++, j--) { } for (i = 0, j(); ; ) break; for (final int x : y) continue; for (var z : (w)) ; "
                  "l : for (; a ; ) { break l; } m: n: while (true) { continue m; } return; } int g() { return (1); } void h() { throw e; assert a; assert (a) : b + c; "
                  "synchronized (this) { } int a = 1, b, c[] = null; final @X var d = 1; int e; a.b.C<D> f; new A(); this.x(); super.y(); a++; --a; (a).b(); } }",
    "try": "class A { void f() { try { } catch (E e) { } try { } finally { } try (A a = b) { } try (A a = b; ) { } try (A a = b; final var c = d) { } "
           "try (a) { } try (a.b; this.c ; ) { } catch (final @X E | a.F | G e) { } catch (H h []) { } finally { } } }",
    "switch": "class A { void f() { switch (a) { } switch (a) { case 1: case 2, 3: b(); c(); case 4: default: } switch (a) { default: b(); case 5: { } } "
              "switch (a) { case 1 -> b(); case 2, 3 -> { } case X -> throw e; default -> c = 1; } "
              "switch (a) { case null -> { } case null, default -> { } } switch (a) { case String s -> { } case B(int x, var y, C(D d), E()) when (x > 1) -> { } "
              "case final F f when g -> { } case a.G<H> g -> b(); case @X I i -> { } } switch (a) { case B b: case C c when d: e(); break; case null: default: int z = 1; } "
              "int r = switch (a) { case 1 -> 2; case 2 -> { yield 3; } case (3) -> throw e; default -> (4); }; r = switch (a) { case 1: yield 1; case 2: case 3: default: yield (2); }; "
              "r = 1 + switch (a) { default -> b(); } + 2; } }",
    "patterns": "class A { boolean f = a instanceof B b && c instanceof final D d || e instanceof F(var g, G<H> h) || i instanceof @X J j || k instanceof L() "
                "|| m instanceof a.N<O>(P(var q), int[] r, final @Y S s) || t instanceof int[] || u instanceof V[] w; }",
    "record var": "class A { void f() { for (;a instanceof B(var c , var d);) ; } }",
    "lambdas": "class A { Object a = b -> c; Object d = () -> { }; Object e = (f) -> f; Object g = (h, i) -> { return h; }; Object j = (int k, final L... l) -> k; "
               "Object m = (var n, var o) -> n; Object p = (@X var q, final var r) -> q; Object s = (T) (u) -> v -> w; Object x = (Y & Z) () -> 1; "
               "Object aa = (List<A> b, int[] c, int d[]) -> 1; Object bb = c ? d -> 1 : (e) -> { }; }",
    "references": "class A { Object a = B::c; Object d = a.b.C::d; Object e = this::f; Object g = super::h; Object i = A.super::j; Object k = L<M>::new; "
                  "Object n = int[]::new; Object o = P[][]::new; Object q = a.b.R<S>.T::<U, V>w; Object x = f()::g; Object y = \"\"::z; Object aa = (b)::c; "
                  "Object bb = C<D<E>>[]::new; Object cc = new A()::d; Object dd = a.b::<T>c; Object ee = String::new; Object ff = a.b[]::clone; }",
    "expressions": "class A { Object a = b.c.d(1, e)[f].g.<H>i().j; Object k = A.this; Object l = a.b.A.this.m; Object n = A.super.o(); Object p = super.<Q>r(1); "
                   "Object s = super.t; Object u = A.super.v; Object w = A.super.<X>y(); Object z = int.class; Object aa = void.class; Object bb = a.b.C.class; "
                   "Object cc = int[][].class; Object dd = a.B[].class; Object ee = f(g(h())); Object ff = a.b.<C>d(); Object gg = a ? b : c ? d : e; "
                   "Object hh = (int) +1 - -2 - - 3 + ~a * !b; Object ii = -1; Object jj = -0x1; Object kk = -1L; Object ll = -1.0; Object mm = - /* c */ 5; "
                   "Object nn = -2147483648; Object oo = -9223372036854775808L; Object pp = a++ + ++b - c-- - --d; Object qq = (a = b) + (c += d); "
                   "Object rr = a = b = c; Object ss = a[1][2] = 3; Object tt = new int[1][2][]; Object uu = new int[] { 1, 2, }; Object vv = new int[][] { { }, { , } }; "
                   "Object ww = ((((a)))); Object xx = \"a\" + 'b' + \"c\" + \"d\" + 1; Object yy = a.length; Object zz = a.b[0].c; Object ab = f()[0]; "
                   "Object ac = a << b >> c >>> d; Object ad = a >= b; Object ae = a >>= b; Object af = a >>>= b; Object ag = a < b == c > d; Object ah = -010; Object ai = 1_000; "
                   "Object aj = a.b.c.new D(); Object ak = (a).b; Object al = (A) b.c(); Object am = 1. + .5e1f + 0x1p3 + 1e3 + 07 + 0b1L; }",
    "operators": "class A { int a = b & c | d ^ e % f / g; boolean h = i != j; void k() { a &= 1; a |= 2; a ^= 3; a %= 4; a /= 5; a *= 6; a <<= 7; } }",
    "constructor calls": "class A { A() { this(1); } A(int a) { super(); int b; } A(long a) { <T>this(a); } A(char a) { <T, U> super ( a ) ; } A(byte a) { a.super(); } "
                         "A(short a) { a.b.<T>super(1); } A(float a) { (c).super(); } A(double a) { new B().super(a); } }",
    "parenthesized targets": "class A { void f() { (x) = 4; ((x)) = 4; (a[0]) += 1; (this.x)++; --(a.b); (((a))[1]) -= (b); (x)--; ++((x)); (f().g) = (h) = 1; } }",
    "text blocks": 'class A { String a = """\n    x\n      "y" \\u0041 \\\n    z""" + """\n  """; String b = """\n  a\\tb\n  """.trim(); }',
    "CR line ends": "/** d */\rclass A {\r  int a;\r\r  String b = \"\"\"\r    x\r    \"\"\"; // c\r  int d; }\r",
    "CRLF line ends": "/** d */\r\nclass A {\r\n  int a;\r\n\r\n  String b = \"\"\"\r\n    x\r\n    \"\"\"; /* c\r\n */ int d; }\r\n",
    "mixed line ends": "class A {\n\r int a;\r\n\n int b;\r\r\n int c; }",
    "tabs": "\tclass A {\n\t\tint\ta\t=\t1;\n  \tint b; }",
    "form feeds": "class A {\f\n\fint a;\f}",
    "escapes": r"\u0063lass \u0041 { i\u006et a\u0062 = \u0031; String s = \"\"; \uuuu0061.b c; int d\u005b\u005d; List<A\u003e e; /\u002a* doc *\u002f int f; int g\u003b }".replace(r"\"\"", '""'),
    "escaped line ends": r"class A { // comment\u000aint a;\u000d\u000aint b;/** x\u000d */int c; }",
    "escaped surrogates": r"class \uD801\uDC00 { int \ud801\udc01b; String s = " + '"' + r"\ud83d\ude00" + '"; int c; }',
    "lone surrogates": r"class A { char a = '\ud800', b = '\uDC00'; String c = " + '"' + r"\udc00\ud800" + '"; }',
    "surrogate pairs": "class \U00010400 { int \U00010401b, c; String s = \"\U0001f600\U0001f600\"; /* \U0001f600 */ int d; /** \U0001f600 */ void e(\U00010400 f) { f.\U00010402.g = 1; } }",
    "surrogates on the line": "/* \U0001f600 */ class A { }\n/* \U0001f600 */ class B { int a; }",
    "ignorable characters": "class A\u0000B { int a\u00adb = c\u200bd; }",
    "end of file mark": "class A { }\n\x1a",
    "comment at the end": "class A { } // end",
    "documentation": "/** unit? */\n/** A */ /* not */ // nor\n@X /** no */ public /** no */ class A { /** a */ int a, /** no */ b; /* plain */ int c; /**/ int d; "
                     "/** old */ /** new */ void e() { /** local */ int x; /** L */ final class L { } /** M */ class M { } /** no */ x = 1; } /** f */ <T> void f() { } "
                     "/** g */ A() { } /** no */ { } /** no */ static { } /** no */ ; /** h */ @X interface H { /** i */ int I = 1; /** j */ void j(); } "
                     "/** k */ enum K { /** v */ V, /** w */ @X W, /***/ Z } /** n */ @interface N { /** o */ int o(); /** q */ int Q = 1; } /** r */ record R(/** no */ int s) { /** t */ R { } } /** late */ }",
    "documentation of imports": "/** unit */\nimport a.b;\n/** A */ class A { }",
    "documentation of a second type": "class A { }\n/** B */ class B { }\n/** end */",
    "underscores and contextual words": "class A { int record, sealed, permits, when, yield, var, module, open, to, with; void f() { record = 1; yield: ; var var = 1; } }",
    "generic constructors": "class A { <T> A() { } @Y <T> A(int a) { } <T extends B<C<D>>> int e() { return 1; } }",
    "arrays of generics": "class A { A<B>[] a[], b[][]; A<B>.C[] d; Object e = new A<?>[1]; Object f = new A.B[] { }; Object g = new a.B[1][]; }",
    "resources of types": "class A { void f() { try (A<B> a = b; C[] d = e; F f = (g)) { } } }",
}
