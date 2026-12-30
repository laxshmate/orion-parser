import sys,time,tarfile,os; from core import *
T=lib(sys.argv[1]).__globals__["TypeScriptPipeline"]
t=tarfile.open(os.environ["ORION_TS_SRC_TGZ"]); m=next(x for x in t if x.name.endswith("src/compiler/checker.ts")); s=t.extractfile(m).read().decode()
p=T("checker.ts"); p.ast_shape="estree"; p.parse("a") if 0 else None; b=time.process_time(); p.parse(s); print(sys.argv[1],len(s),round(time.process_time()-b,1))
