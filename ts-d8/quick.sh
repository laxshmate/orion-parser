# quick.sh TAG : the known cases, then all inputs of the checker that did not agree
cd /home/user/tsd8-work; . ./env.sh; python one.py c.txt T | paste - - | grep -v 'T=agree' | cut -c1-${W:-200}; [ -z "$1" ] && exit
nice python fuzz.py BAD $1 100000 2>&1 | grep -v SLOW;  nice python old.py res/BAD-$1.bad.jsonl > old/BAD-$1.old; tail -1 old/BAD-$1.old; grep REG old/BAD-$1.old | cut -c1-400 | head -${N:-20}
