. /home/user/ja1i-work/env.sh; cd $G
for f in b/u4.b b/u5.b b/mn2.b b/ja.b b/gen26_*.b b/gen25_*.b b/gen2[0123]_*.b b/gen1*.b b/[hptv]*.b b/n4.b b/mn3.b b/g3.b; do n=$(basename $f .b); [ -s base/$n.txt ] || { python ck/me.py -s 3 $f > base/$n.t 2>&1; cp out/$n.me.json base/; mv base/$n.t base/$n.txt; }; done
