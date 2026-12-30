. /home/user/ja1i-work/env.sh; cd $G; g=$1; shift; n=$1; shift
for k in "$@"; do [ -s b/${g}_$k.b ] || { [ $g = atk5 ] && python ck/atk5.py $k $n b/atk5_$k.b || bash gen.sh $g $k $n; }; python ck/me.py -s 0 b/${g}_$k.b; [ $g = atk1 ] && python ck/chkof.py b/${g}_$k.b; done; echo ATK DONE
