import sys,traceback,collections; sys.path.insert(0,"/home/user/wt/tsd8/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
p=T("x.ts"); p.ast_shape=sys.argv[2] if len(sys.argv)>2 else "estree"
try: p.parse(eval(sys.argv[1]))
except RecursionError as e: print(collections.Counter((x.filename[-30:],x.name,x.lineno) for x in traceback.extract_tb(e.__traceback__)).most_common(6))
