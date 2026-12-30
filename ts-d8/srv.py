import sys,json; from core import lib
run=lib(sys.argv[1])
for l in sys.stdin: a=json.loads(l); print(json.dumps(run(a["name"],a["source"],a["ref"])),flush=True)
