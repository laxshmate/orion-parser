. /home/user/ja1i-work/env.sh; cd $W; a=(); while read -r l; do a+=(--mutation "$l"); done < ${1:-$G/mut/names.txt}
nice -n 5 python tools/conformance/check_java_mutations.py --jdk $ORION_JDK "${a[@]}" > $G/mut/run.txt 2>&1; echo "exit $?" >> $G/mut/run.txt
