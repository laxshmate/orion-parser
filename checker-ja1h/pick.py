import sys
want=set(sys.argv[2].split(","))
o=open(sys.argv[1],"w")
for f in sys.argv[3:]:
    for p in open(f,newline="").read().split("\1"):
        if p and p.partition("\n")[0] in want: o.write("\1"+p.rstrip("\n")+"\n")
