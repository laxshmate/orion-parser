"""ja.py: 'java' is a type of the package / an import, An carries @java.lang.annotation.X of its own; the real Target comes by an import"""
o=[]
FAKE='class java { static class lang { %s static class annotation { @interface Documented { } @interface Foo { } @interface Target { } } } }'
S={"enum":"enum String { X, k }","cls":"static class String { static final int X = 1; }"}
IMP={"single":"import java.lang.annotation.Target; import java.lang.annotation.ElementType;","demand":"import java.lang.annotation.*;","static":"import java.lang.annotation.Target; import static java.lang.annotation.ElementType.*;","none":""}
for sn,sd in S.items():
  for im,it in IMP.items():
    for where in ("pkg","own","ownstatic","u"):
      for ann in ("@java.lang.annotation.Documented","@java.lang.annotation.Foo","@java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.CLASS)",""):
        for el in ("java.lang.String","java.lang.String[]"):
          for body in ('<T extends java.lang.String> void m() { class T { static final STR X = "s"; } M.f(b ? new @An(v = T.X) Q<>() { } : null); }','static class T { static final java.lang.String X = null; } void m() { class T { static final STR X = "s"; } M.f(b ? new @An(v = T.X) Q<>() { } : null); }','static final STR X = "s"; <T extends java.lang.String> void m() { M.f(b ? new @An(v = T.X) Q<>() { } : null); }'):
            tgt="@Target(%s) "%("TYPE_USE" if im=="static" else "ElementType.TYPE_USE") if im!="none" else "@real.Tu "
            i2={"pkg":"","own":"import p.A.java;","ownstatic":"import static p.A.java;","u":"import u.java;"}[where]
            f=FAKE%sd
            t="package p; %s %s class A { static boolean b; %s %s } class Q<Z> { } %s%s @interface An { %s v(); }"%(it,i2,"static "+f if where[:3]=="own" else "",body.replace("STR","String"),tgt,ann,el)
            w=lambda g:"\3M.java\npackage p; class M { static %s }"%("<X> X f(X x) { return x; }" if g else "Object f(Object x) { return x; }")+("\3java.java\npackage p; "+f if where=="pkg" else "\3u/java.java\npackage u; public "+f.replace("static class","public static class").replace("enum","public enum").replace("@interface","public @interface") if where=="u" else "")
            o.append("\1%d.%s.%s.%s.%s\n%s\n\2wn%s\2wg%s\n"%(len(o),sn,im,where,ann[22:30],t,w(0),w(1)))
open("out/ja.b","w").write("".join(o)); print(len(o))
