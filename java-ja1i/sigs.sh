. /home/user/ja1i-work/env.sh; cd $G; mkdir -p sig
cat /home/user/ja1h-work/bundles.txt /home/user/ja1h-work/bundles2.txt | sort -u | while read g k f; do n=$(basename $f .b); [ -s sig/$g.$n ] || FILTER=1 nice -n 10 python ck/sigi.py $f sig/$g.$n -j 1; done; echo DONE > sig/done
