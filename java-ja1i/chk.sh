# chk.sh OUTDIR NAME...: resumable
. /home/user/ja1i-work/env.sh; cd $G; d=$1; shift; mkdir -p $d
for n in "$@"; do [ -s $d/$n.txt ] || { J=1 python ck/me.py -s 0 b/$n.b > $d/$n.t 2>&1; cp out/$n.me.json $d/; mv $d/$n.t $d/$n.txt; }; done; echo "DONE $(date +%T)" >> $d/done
