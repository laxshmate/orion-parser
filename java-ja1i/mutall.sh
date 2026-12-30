. /home/user/ja1i-work/env.sh; cd $W; nice -n 5 python tools/conformance/check_java_mutations.py --jdk $ORION_JDK > $L/mut.txt 2>&1; echo "exit $?" >> $L/mut.txt
