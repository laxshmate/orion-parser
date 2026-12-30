#!/bin/bash
# run.sh OUT TRIPLES SETS.. : mm.py on a copy of the tree as it is at the first start (resumable)
O=$1; cd /home/user/a9zl/mp10; T=$PWD/snap_$O
[ -d $T ] || { mkdir -p $T; cp -r /home/user/wt/zm/src $T/; }
ZLTREE=$T nice -n 19 ./zq mm.py "$@" && [ -n "$RMSNAP" ] && rm -rf $T
