#!/bin/bash
# look.sh SET..: recheck the disagreements of SET.out with the tree as it is now; REG in full
cd /home/user/a9zl/mp10; for g in "$@"; do ./zq disag.py $g.txt $g.out > ${g}r.txt; ./zq zq.py ${g}r.txt > $g.r; echo "$g $(tail -n 1 $g.r)"; grep -A7 "REG" $g.r| grep -v "^--\|^agree" | sed 's/struct s { int m.*int g1(int); //' | cut -c1-700 | awk '/^X/{p=0} /REG/{p=1} p'; done
