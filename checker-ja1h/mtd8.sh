. /home/user/ckja1h/new8/env.sh; cd /home/user/ckja1h/new8
BS="out/gen25_1.b out/gen25_5.b out/gen26_1.b out/gen22_502.b out/gen19_501.b"
sed 's/from mymut7 import N,B; import mymut2/from mymut8 import N as N8,B; import mymut2,mymut7; N=N8+mymut7.N/' ../new7/mtx7.py > mtx8.py
for f in $BS; do b=out/_q$(basename $f .b); worp run $f $b.o 2>/dev/null; python ../new/dump.py $f $b.n -j 2; done
grep '^MISSED' log/mymut8.txt | sed 's/^MISSED *//; s/ ([0-9.]* s)$//' | while read -r n; do d=$(python mtx8.py "$n"); echo "## $n"; for f in $BS; do b=out/_q$(basename $f .b); CKTREE=$d python ../new/dump.py $f out/_qe -j 2; cmp -s $b.n out/_qe && continue; echo "   $(basename $f): $(python ../new6/reg6.py $b.o out/_qe $b.n $f mut /dev/null | head -1 | cut -c1-300)"; done; done; rm -rf m out/_q*; echo MTDDONE
