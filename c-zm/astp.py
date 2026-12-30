import sys,json,tempfile
sys.path.insert(0,"/home/user/wt/zm/src")
from pathlib import Path
from orionparser.languages.c.source_map import analyze_c_unit
p=Path(tempfile.mkdtemp())/"t.c"; p.write_text(sys.argv[2].replace("\\n","\n")+"\n")
u=analyze_c_unit(p,include_dirs=[p.parent],root=p.parent,gnu_extensions=sys.argv[1]!="strict"); print(json.dumps(u.ast,default=str)[-1500:])
