from ck import *; from orionparser.graph import java_model as J
for n,s in read_bundle("../out/co.b").items():
    g=build_java_graph(s,path="A.java",tree=JavaPipeline().parse(s)); print(n,J.validate_java_graph(g)[:2])
