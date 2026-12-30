import sys
out = open(sys.argv[2], "w", encoding="utf-8", newline=""); 
for part in ("\n" + open(sys.argv[1], encoding="utf-8").read()).split("\n### ")[1:]:
    n, _, s = part.partition("\n"); out.write("\x01" + n.strip() + "\n" + s + "\n")
