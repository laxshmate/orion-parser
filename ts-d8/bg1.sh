cd /home/user/tsd8-work; . ./env.sh; export TREE=$PWD/$1; shift
while [ $# -gt 0 ]; do nice python fuzz.py $1 $2 $3; [ -f res/$1-$2.sum.json ] && python old.py res/$1-$2.bad.jsonl > old/$1-$2.old && echo "old $1 $2 $(tail -1 old/$1-$2.old)"; shift 3; done
