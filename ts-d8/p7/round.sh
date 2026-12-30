# round.sh TAG : all generators of the maker before, with a new seed -> ../tmp/p7.TAG.jsonl
cd /home/user/tsd8-work/p7; . ../env.sh; cd /home/user/tsd8-work/p7; N=$1; q=Q$1; S=tsd8-$1
SEED=$S PRE=$q python gen7.py > /dev/null; python g8.py $S-u ${q}U; python g9.py $S-a ${q}X; python g9.py $S-b ${q}Y
python cm.py cm-$S 6000 cases/${q}V.jsonl; python cutr.py ct-$S 6000 cases/${q}Z.jsonl >/dev/null; python lexs.py lx-$S 12000 cases/${q}O.jsonl; python jx.py jx-$S 10000 cases/${q}P.jsonl; python soup.py tk-$S 10000 cases/${q}T.jsonl; python tplg.py tp-$S 3000 cases/${q}Q.jsonl
python acc.py ak-$S 10000 cases/${q}R.jsonl; python numg.py n-$S 2000 cases/${q}W.jsonl; python decg.py de-$S 6000 cases/${q}N.jsonl
wc -l cases/$q?.jsonl | tail -20; cat cases/$q?.jsonl > ../tmp/p7.$N.jsonl; rm cases/$q?.jsonl
