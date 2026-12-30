. /home/user/ckja1h/new8/env.sh; cd $N/new8
s(){ n=$1; shift; [ -e $L/$n.done ] && return; echo "$n START $(date +%T)" >> $L/chain.log; "$@" > $L/$n.txt 2>&1; echo "$n exit $? $(date +%T)" >> $L/chain.log; touch $L/$n.done; }
J=${J:-2}
# meas KIND(w|s) BUNDLE: new tree against javac, regression against the 3 old trees; all regressions as json lines in reg/
meas(){ local f=$2 b=out/_m$$ nm=$(basename $2 .b); mkdir -p reg; if [ $1 = s ]; then ora $f $b.o 2>&1 | grep -v '^.at' | head -5; nice -n 3 python ../ck.py $f $b.o -n ${SHOW:-5} -j $J; else worp run $f $b.o 2>&1 | head -5; nice -n 3 python ../ckw.py $f $b.o -n ${SHOW:-5} -j $J; fi
 nice -n 3 python ../new/dump.py $f $b.n -j $J; for t in ${TREES:-ckja1g ckja1f ckja1e ckja1d ckja1c}; do CKTREE=/home/user/wt/$t nice -n 3 python ../new/dump.py $f $b.d -j $J; echo "-- against $t"; nice -n 3 python ../new6/reg6.py $b.o $b.n $b.d $f $t reg/$nm.json; done; rm -f $b.*; }
gen(){ local b=out/$1_$2; [ -s ${b}.b ] || { python ${GP:-../new6/}$1.py $2 $3 $b.raw; worp fix $b.raw $b.b 2>&1 | grep "^{"; rm $b.raw; }; meas ${K:-w} $b.b; }
