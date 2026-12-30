import re
src=open("u1.py").read(); ns={}; exec(src[:src.index("with open")],ns); D,L,Z,C,AN,E=(ns[k] for k in("D","L","Z","C","AN","E"))
X={"inh":"new Out() { void n() { @An(v = q) int i; } };","inh2":"new Out() { Object f = new @An(v = q) C() { }; };","inh3":"new Out() { Object f = (@An(v = q) String) null; };"}
with open("out/cap1.b","w") as f:
    for k,d in {**D,**L}.items():
        d=(d+" { %s }" if k in D and d else d) or Z
        for u,x in X.items():
            f.write("\1%s.%s\nclass A { %s Object z = switch (1) { default -> { var j = switch (1) { default -> { if (false) { %s } yield 1; } }; yield 1; } }; }%s %s\2w0\3Out.java\nclass Out { static final int q = 90; }\2w1\3Out.java\nclass Out { }"%(k,u,C,d.replace("%s",x),E,AN))
