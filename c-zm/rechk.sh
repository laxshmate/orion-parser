#!/bin/bash
# rechk.sh: the texts that disagreed so far, the hand-written ones, the minimal examples: REG only
cd /home/user/a9zl/mp10
for g in mA g21 g22 g23 g24 p11 p12 p13 p14 p15 s31 s32 $EXTRA; do ./zq zq.py ${g}r.txt > $g.r; echo "$g $(tail -n 1 $g.r)"; grep -A7 "REG" $g.r| grep -v "^--\|^agree" | cut -c1-650 | awk '/^X/{p=0} /REG/{p=1} p'; done
cat a.txt b.txt c.txt d.txt e.txt f.txt g1.txt i.txt j1.txt k.txt l.txt m1.txt n.txt o1.txt q1.txt r.txt s.txt t.txt u.txt v.txt x.txt y.txt z.txt > hand.txt; ./zq zq.py hand.txt -n > hand.r; echo "hand $(tail -n 1 hand.r)"
for f in fail ck6; do ./zq zq.py -b ../ck9l/gen/$f.txt; done
