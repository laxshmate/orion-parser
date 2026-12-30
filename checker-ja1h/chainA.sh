. /home/user/ckja1h/new8/lib.sh
export TREES="ckja1g ckja1f ckja1e ckja1d" J=2; export -f meas gen worp fix jv ora
g7(){ local b=out/$1_$2; [ -s $b.b ] || python $4$1.py $2 $3 $b.b; meas w $b.b; }
s g22_501 g7 gen22 501 2500 ../new7/
s g23_501 g7 gen23 501 1500 ../new7/
s g19_501 g7 gen19 501 1500 ../new6/
GP=../new6/ s g18_501 gen gen18 501 350
GP=../new6/ s g20_501 gen gen20 501 350
s g21_501 g7 gen21 501 1500 /home/user/ja1g-work/ck/
s g22_502 g7 gen22 502 2500 ../new7/
s g23_502 g7 gen23 502 1500 ../new7/
s g19_502 g7 gen19 502 1500 ../new6/
GP=../new6/ s g18_502 gen gen18 502 350
GP=../new6/ s g20_502 gen gen20 502 350
s g21_502 g7 gen21 502 1500 /home/user/ja1g-work/ck/
echo CHAINA DONE >> $L/chain.log
