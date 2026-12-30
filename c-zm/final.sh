#!/bin/bash
# final.sh: every measurement of the final commit, one at a time, resumable (a step with final/STEP.ok is skipped)
W=/home/user/a9zl/mp10/frz; M=/home/user/a9zl/mp10; L=/opt/orion-env/log/zm; F=$M/final; mkdir -p $F $L; cd $M
export ORION_MATERIAL=$M/mat
. $W/tools/cloud/env.sh $W; export PYTHONPATH=$W/src
step(){ local s=$1; shift; [ -f $F/$s.ok ] && return; echo "START $s $(cut -c1-8 $W/COMMIT) $(date -u +%T)" >> $L/final.log; "$@" > $F/$s.log 2>&1; echo "END $s $? $(date -u +%T)" >> $L/final.log; touch $F/$s.ok; }
step min env ZLTREE=$W ./min.sh
step att env ORION_MATERIAL=/home/user/a9zl nice -n 19 bash $W/tools/cloud/attacks.sh $W $L/att ck3 ck4
step x86 env ZLTREE=$W ORION_MATERIAL=/home/user/a9zl nice -n 19 ./zq mm.py fin x86_64-linux-gnu S7 S6 S5
step re env ORION_MATERIAL=/home/user/a9zl nice -n 19 python $W/tools/cloud/remeasure.py run $W $L/re
step recmp env ORION_MATERIAL=/home/user/a9zl python $W/tools/cloud/remeasure.py compare $L/re
step chain nice -n 19 bash $W/tools/cloud/baseline_chain.sh $W $L/chain cases target_builtins cache dataflow dataflow_strict pedantic graph audit159 tgt
step arm env ZLTREE=$W nice -n 19 ./zq mm.py fin arm-linux-musleabi S7 S6 S5
step a64 env ZLTREE=$W nice -n 19 ./zq mm.py fin aarch64-linux-gnu S7 S6 S5
step pyt env R=$W ./pyt.sh $M/pyfin.log $(cd $W; ls tests/graph/test_c*.py | tr '\n' ' ')
echo "ALL $(date -u +%T)" >> $L/final.log
