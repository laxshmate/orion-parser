"""tb.py TREE GNU|strict TEXT: verdict + the frames of the (first) error"""
import sys,tempfile,traceback
sys.path.insert(0,sys.argv[1]+"/src")
from pathlib import Path
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit
p=Path(tempfile.mkdtemp())/"t.c"; p.write_text(sys.argv[3].replace("\\n","\n")+"\n")
try:
    build_c_graph(analyze_c_unit(p,include_dirs=[p.parent],root=p.parent,gnu_extensions=sys.argv[2]!="strict"),root=p.parent); print("ACCEPT")
except Exception as e:
    print(str(e)[:200]); 
    while e:
        print(type(e).__name__); print(" < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)))[:1500]); e=e.__context__
