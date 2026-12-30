# self.sh SEED : G groups, N inputs; then the oracle for those that differ
cd /home/user/tsd8-work; . ./env.sh
for g in ${G:-T O V R Y W H Q L}; do [ -f tmp/$1.$g.jsonl ] || python mk.py $g $1 ${N:-5000} > tmp/$1.$g.jsonl; echo "== $g"; nice python ../wt/tsd8/tools/conformance/check_ts_two_parsers.py --cases tmp/$1.$g.jsonl --show ${S:-2} --different tmp/$1.$g.diff 2>&1 | cut -c1-${W:-330} | grep -v "^{('" ; done > self.$1.txt
cat tmp/$1.*.diff > tmp/$1.all; rm -f res/FILE-$1.*; CASES=tmp/$1.all python fuzz.py FILE $1 100000
