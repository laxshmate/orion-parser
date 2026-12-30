import sys,pickle; W="/home/user/wt/ja1i"; sys.path[:0]=[W+"/tools/conformance",W+"/src"]
import check_java_names as K
from orionparser.languages.java.pipeline import JavaPipeline
from orionparser.graph.java_builder import build_java_graph
P=JavaPipeline(); f="/home/user/ja1i-work/mut/pool.pkl"; o=[]
for n,s,L in pickle.load(open(f,"rb")):
    t=P.parse(s)
    if not K.compare(s,t,build_java_graph(s,path="Case.java",tree=t),L,**K.rules("x"))[0]: o.append((n,s,L))
pickle.dump(o,open(f,"wb")); print(len(o))
