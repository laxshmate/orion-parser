#!/bin/bash
# pyt.sh OUT FILES.. : pytest on a copy of the tree as it is at the start, a file at a time (resumable: OUT.done lists)
. /home/user/wt/zm/tools/cloud/env.sh /home/user/wt/zm
O=$1; shift; T=/home/user/a9zl/mp10/snap_$(basename $O .log); R=${R:-/home/user/wt/zm}; [ -d $T ] || { mkdir -p $T; (cd $R; tar c --exclude=.venv --exclude=.git --exclude=c_pedantic .) | tar x -C $T; mkdir -p $T/tests/conformance; ln -sfn /home/user/wt/zm/tests/conformance/c_pedantic $T/tests/conformance/c_pedantic; }
cd $T; for f in "$@"; do grep -qx "$f" $O.done 2>/dev/null && continue; PYTHONPATH=$T/src timeout 3000 nice -n 19 python -m pytest -q -p no:cacheprovider $f > $O.tmp 2>&1; echo "$f: $(tail -n 1 $O.tmp)" >> $O; grep "^FAILED\|^ERROR" $O.tmp | cut -c1-300 >> $O; echo $f >> $O.done; done
echo ALL >> $O; rm -rf $T
