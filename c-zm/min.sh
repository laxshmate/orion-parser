#!/bin/bash
# min.sh: Checker 7's minimal examples on the three targets
cd /home/user/a9zl/mp10; for t in x86_64-linux-gnu arm-linux-musleabi aarch64-linux-gnu; do for f in fail ck6; do echo "MIN $f $t $(ZLTREE=${ZLTREE:-/home/user/wt/zm} ./zq zq.py -b -t $t ../ck9l/gen/$f.txt | tail -n 1)"; done; done
