import sys,pathlib,tempfile,os,traceback; W="/home/user/wt/ja1i"; sys.path[:0]=[W+"/tools/conformance",W+"/src"]
import check_java_names as K, java_scope_cases as S
from orionparser.graph.java_builder import build_java_graph
jdk=pathlib.Path(os.environ["ORION_JDK"]); real=K.blocks; keep={}
def blocks(p):
    s,e=real(p); keep["e"]=e; keep["s"]=s; return s,[]
K.blocks=blocks
with tempfile.TemporaryDirectory(dir="/home/user/ja1i-work/tmp") as d:
    d=pathlib.Path(d); K.compile_oracle(jdk,d/"c"); lines=K.lines_of; K.lines_of=lambda p,s: lines(p,s) if s else []
    R=K.ask_world_cases(jdk,d/"c",d/"w")
    for e in keep["e"]: print("REJ",e)
    bad=0
    for n,s,t,a in R:
        x=K.J.validate_java_graph(build_java_graph(s,path="Case.java",tree=t))+K.compare_worlds(s,t,build_java_graph(s,path="Case.java",tree=t),a) if all(a) else ["rejected"]
        if x: bad+=1; print(n,x[:3])
    print(len(R),"bad",bad)
