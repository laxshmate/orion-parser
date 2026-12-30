. /home/user/ja1i-work/env.sh; cd $G; mkdir -p new; export J=2
g(){ n=$1_$2; [ -s new/$n.txt ] && return; if [ ! -s b/$n.b ]; then (cd ck; if [ $4 = fix ]; then python $1.py $2 $3 ../tmp/$n.raw && worp fix ../tmp/$n.raw ../b/$n.b 2>&1 | cut -c1-300; rm -f ../tmp/$n.raw; else python $1.py $2 $3 ../b/$n.b $5; fi); fi
 python ck/me.py -s 0 b/$n.b > new/$n.t 2>&1; cp out/$n.me.json new/; mv new/$n.t new/$n.txt; }
for k in 1 2; do g gen24 70$k 1500 no a; g gen24 71$k 1500 no b; g gen26 70$k 2500 fix; g gen25 70$k 2500 fix; g gen23 70$k 2000 no; g gen22 70$k 2000 no; g gen21 70$k 2000 no; g gen19 70$k 2000 no; g gen18 70$k 800 fix; g gen20 70$k 600 fix; g atk5 70$k 3000 no; g atk4 70$k 2000 fix; g atk1 70$k 10000 fix; done
for k in 3 4; do g gen24 70$k 1500 no a; g gen24 71$k 1500 no b; g gen26 70$k 2500 fix; g gen25 70$k 2500 fix; g gen22 70$k 2000 no; g gen23 70$k 2000 no; g gen21 70$k 2000 no; done
echo ALLDONE $(date) > new/done
