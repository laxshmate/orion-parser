"""sr.py DIR: the regressions in DIR/*.jsonl"""
import json,glob,sys
for f in glob.glob(sys.argv[1]+"/*.jsonl"):
    for l in open(f):
        r=json.loads(l)
        if any(v for k,v in r["g"].items() if k!="ck"): print(f,r["m"],"\n ",r["s"],"\n  C",r["c"][:150],"\n  O",r["o"][:150],r["g"])
