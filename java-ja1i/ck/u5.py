"""over-approximation of `mentions`: q declared in the initializer of var j; its type does not come from j"""
import sys
AN='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v() default 0; String s() default ""; }'
D={"cast":"var q = (int) j;","cond":"var q = true ? 1 : j;","cond2":"var q = b ? j : 1;","eq":"var q = j == null;","inst":"var q = j instanceof C;","arr":"var q = new int[] { j };","arr2":"var q = new int[j];","newd":"var q = new Q<>(j);","new":"var q = new Q<Object>(j);","call":"var q = h(j);","hs":"var q = hs(j);","call0":"var q = hs(\"\" + j);","str":"var q = \"\" + j;","sw":"var q = switch (1) { default -> { Object x = j; yield 1; } };","sw2":"var q = switch (1) { default -> j; };","lamb":"var q = (Runnable) () -> { Object x = j; };","plain":"var q = j;","typed":"int q = j;","final":"final var q = (int) j;","mref":"var q = (Runnable) j::foo;","anon":"var q = new C() { Object z = j; };","shad":"","cls":"var q = C.class;","field":"var q = j.x;","m":"var q = j.m();","idx":"var q = j[0];","for":"for (var q : new int[] { j }) ","for2":"for (var q : hl(j)) ","forj":"for (var q : j) ","hl":"var q = hl(j);","not":"var q = !j;","neg":"var q = -j;","plus":"var q = j + 1;","pluss":"var q = \"a\" + j;","asg":"var q = (j = null);","castS":"var q = (String) j;"}
L={"l1":"h1(1, q -> { %s });","l2":"h1(j, q -> { %s });","l3":"((java.util.function.Consumer<String>) q -> { %s }).accept(null);","l4":"java.util.function.Consumer<String> c = q -> { %s };","l5":"h1(1, (var q) -> { %s });","l6":"h1(1, (Integer q) -> { %s });","l7":"j.m(q -> { %s });","l8":"java.util.List.of(1).forEach(q -> { %s });","l9":"hc(q -> { %s });","l10":"hc((var q) -> { %s });"}
Z="{ int j = 1; var q = j; %s }"
S=""
U={"r":"hr(() -> { final int q = 7; h(b ? new @An(v = q) Q<>() { } : null); });","y":"Object o = switch (1) { default -> { yield (Runnable) () -> { final int q = 7; h(b ? new @An(v = q) Q<>() { } : null); }; } };","y2":"hh(switch (1) { default -> { yield (Runnable) () -> { final int q = 7; h(b ? new @An(v = q) Q<>() { } : null); }; } });"}
C="static boolean b; static Object h(Object x) { return x; } static String hs(Object x) { return null; } static java.util.List<String> hl(Object x) { return null; } static <X> void h1(X x, java.util.function.Consumer<X> c) { } static void hr(Runnable r) { } static void hh(Object r) { } static void hc(java.util.function.Consumer<String> c) { }"
E=" class Q<X> { Q() { } Q(Object o) { } } class C { }"
def prog(hdr,body,gen):
    c=C.replace("static Object h(Object x)","static <X> X h(X x)") if gen else C
    return "class A { %s %s Object z = switch (1) { default -> { %s yield 1; } }; }%s %s"%(c,hdr,body,E,AN)
with open("u5.txt","w") as f:
    for gen in (0,1):
        for k,d in {**{k:(v+" { %s }" if v else None) for k,v in D.items()},**L}.items():
            if d is None: d=Z
            for u,x in U.items():
                for w,wrap in {"anon":"var j = new C() { void n() { %s } };","f":"var j = new C() { Object f = switch (1) { default -> { %s yield 1; } }; };"}.items():
                    # an own static final field q in A, and the inner final q of an anonymous class around
                    f.write("### %s.%s.%s\n%s\n"%(k+"."+u,w,"gen" if gen else "non",prog(S,wrap.replace("%s",d.replace("%s",x)),gen)))
