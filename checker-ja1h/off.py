"""off.py FILE.java...: the project's own oracle and check_java_names.compare"""
import sys,os,pathlib,subprocess
W="/home/user/wt/ckja1h"; sys.path[:0]=[W+"/src",W+"/tools/conformance"]
import check_java_names as K
from orionparser.graph.java_builder import build_java_graph
from orionparser.languages.java.pipeline import JavaPipeline
jdk=pathlib.Path(os.environ["ORION_JDK"]); c=pathlib.Path("cls_h").resolve()
if not (c/"JavaAttrOracle.class").exists(): subprocess.run([jdk/"bin/javac",*K.EXPORTS,"-d",c,W+"/tools/conformance/JavaAttrOracle.java"],check=True)
for f in sys.argv[1:]:
    p=pathlib.Path(f).resolve(); K.oracle(jdk,c,["--release",p.name,*sorted(x.name for x in p.parent.glob("*.java") if x!=p)],pathlib.Path("out/off.o").resolve(),memory="1g",cwd=p.parent)
    spans,errs=K.blocks("out/off.o"); s=p.read_bytes().decode(); print(f,spans.get(p.name),errs[:2])
    a,b=spans[p.name]; L=[x.split("\t") for x in open("out/off.o","rb").read()[a:b].decode().split("\n") if x]
    t=JavaPipeline().parse(s)
    try: r=K.compare(s,t,build_java_graph(s,path=p.name,tree=t),L)
    except Exception: r=K.compare(s,t,build_java_graph(s,path=p.name,tree=t),[x for x in open("out/off.o","rb").read()[a:b].decode().split("\n") if x])
    print(r[0][:8])
