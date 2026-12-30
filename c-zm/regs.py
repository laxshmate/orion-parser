"""regs.py DIR OUT [all]: texts of the regressions (all: of every disagreement) in DIR/*.jsonl"""
import json,glob,sys
S={}
for f in glob.glob(sys.argv[1]+"/*.jsonl"):
    for l in open(f):
        r=json.loads(l)
        if len(sys.argv)>3 or any(v for k,v in r["g"].items() if k!="ck"): S[r["s"]]=1
open(sys.argv[2],"w").write("\n".join(S)+"\n"); print(len(S))
