cd /home/user/tsd8-work; while pgrep -f chA.sh >/dev/null; do sleep 5; done
bash bg1.sh s4 MINE f1 60000 >> chC.log 2>&1; CASES=$PWD/tmp/p7.B1.jsonl bash bg1.sh s4 FILE p7B1 1000000 >> chC.log 2>&1
