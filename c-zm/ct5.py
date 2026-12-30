"""ct5.py: ct.py + all collected errors of each pass"""
import sys
sys.path.insert(0,sys.argv[1]+"/src")
import orionparser.graph.c_builder as B
OB=B.build_c_graph
def b(unit,*a,**k):
    try: return OB(unit,*a,**k)
    except Exception as e: print("BUILDSTOP",repr(e)[:200]); raise
    finally:
        for x in getattr(unit,"collected_semantic",None) or (): print("  COL",x[0],x[1],x[2].split(":",1)[-1][:90],x[3:])
B.build_c_graph=b
exec(open("ct.py").read())
