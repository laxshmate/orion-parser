. /home/user/ckja1h/new8/lib.sh
export TREES="ckja1g ckja1f ckja1e ckja1d" J=2; export -f meas gen worp fix jv ora
g7(){ local b=out/$1_$2; [ -s $b.b ] || python $4$1.py $2 $3 $b.b; meas w $b.b; }
until grep -q "CHAINA DONE" $L/chain.log; do sleep 5; done
for k in 1 2 3 4; do s g26_$k g7 gen26 $k 2000 ""; s g25_$k g7 gen25 $k 2000 ""; done
for k in 5 6; do s g25_$k g7 gen25 $k 2500 ""; done
s g22_503 g7 gen22 503 2500 ../new7/
s g23_503 g7 gen23 503 1500 ../new7/
echo CHAINB DONE >> $L/chain.log
