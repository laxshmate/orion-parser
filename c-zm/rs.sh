#!/bin/bash
# rs.sh TXT..: zq.py on a copy of the tree as it is now -> NAME.out
cd /home/user/a9zl/mp10
for f in "$@"; do b=$(basename $f .txt); T=$PWD/snap_$b; rm -rf $T; mkdir -p $T; cp -r /home/user/wt/zm/src $T/; ZLTREE=$T nice -n 19 ./zq zq.py $f > $b.out 2>$b.err; echo "$b $(tail -1 $b.out)"; rm -rf $T; done
