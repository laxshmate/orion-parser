import json,random
r=random.Random("js7"); S=set()
N="get set static async accessor throw return break continue await yield of let in var new class if a 'a' 1 #p [a] * constructor".split()
F=["","\n",";","\n;"," a","\na"," a(){}","\na(){}","()","(){}","\n(){}"," = 1","\n= 1"," static {}","\nstatic {}","\nstatic\n{}"," {}","\n{}"," *a(){}","\n*a(){}"," [a]","\n[a]","\n'x'","\n1"," #q","\n#q"," = a\nb"," = a\n[b]"," = a\n(b)"," = a\n*b(){}"," = a\n/b/","/*\n*/static {}"," //\nstatic{}","\u2028static {}","\nstatic = 1","\nstatic a","\nstatic *a(){}","\nstatic async a(){}","\nget\na(){}","\nset a(b){}","\nasync a(){}","\nasync\na(){}"]
for a in ["",*N]:
    for b in N:
        for f in F:
            for c in ("class C { @ }","class C { @\n}","class C { x = 1\n@ }"):
                S.add(c.replace("@",(a+" " if a else "")+b+f))
        for f in F:
            S.add("class C { "+(a+"\n" if a else "")+b+f+" }"); 
W=["throw","return","break","continue","a","l: break","x","let","yield","await","async","do a; while(b)","if(a)b","x++","x =","() => {}","debugger","var a","new.target","`a`","/x/"]
G=["a","\na","\n/a/g","\n/a/g.x\n/b/","/a/","\n(a)","\n[a]","\n++a","++\na","\n`a`","\n{}","\n}","\n;","\n-a","\nlet a","\nlet\na","\nawait a","\nyield a","\nstatic","\nasync\nfunction f(){}","\nof","\n=> 1","\nclass C { throw\nstatic {} }","\nthrow\n/a/","/*\n*/a","//\na","\u2029a","\n+a","\n'a'","\n1","\n!a","\nfunction g(){}","\nthis","\ntrue","\n@a class C{}","\n#p","\n..."]
P=["@","{ @ }","function f() { @ }","async function f() { @ }","function* f() { @ }","l: for(;;) { @ }","class C { static { @ } }","class C { m() { @ } }","switch(a) { case 1: @ }","if (a) @","x = { throw\n@ }"]
D=["[a,b]","{a}","[a]","{a:b}","[a=1]","{a=1}","(a)","([a])","({a})","a.b","[[a]]","[...a]","{...a}","a","a()","`x`","1"]; O="= += **= &&= ||= ??= /= >>>= -=".split()
for p in P:
    for w in W:
        for g in G: S.add(p.replace("@",w+g))
    for d in D:
        for o in O: S.add(p.replace("@",f"({d} {o} b)")); S.add(p.replace("@",f"[{d} {o} b] = c")); S.add(p.replace("@",f"({{a: {d} {o} b}} = c)")); S.add(p.replace("@",f"for ({d} {o} b;;) ;"))
json.dump(sorted(S),open("tmp/js.json","w")); print(len(S))
