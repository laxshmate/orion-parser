import sys,traceback
sys.path.insert(0,"/home/user/wt/zm/src")
import resource; resource.setrlimit(resource.RLIMIT_AS,(2<<30,2<<30))
import threading
sys.argv=["x","/home/user/wt/zm","gnu",open("cb.txt").read()]
import orionparser.graph.py_deep as D
def run():
    pass
exec(open("tb.py").read().replace("[:1500]","[:900]"))
