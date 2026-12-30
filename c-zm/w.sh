#!/bin/bash
# w.sh TXT [zq options]: the texts with the prefix of pre.txt, disagreements only
cd /home/user/a9zl/mp10; f=$1; shift
python3 - $f <<'P' > ${f%.txt}1.txt
import sys
p=open("pre.txt").read().rstrip("\n")
for l in open(sys.argv[1]):
    if l.strip(): print(p+l.rstrip("\n"))
P
./zq zq.py ${f%.txt}1.txt -b "$@" | sed 's/^\(X...... [^ ]*\).*Complex double cd; /\1 /'
