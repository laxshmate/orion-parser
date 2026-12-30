. /home/user/ja1i-work/env.sh; cd $W
nice -n 10 python tools/conformance/check_java_names.py --jdk $ORION_JDK --all --work $G/jdk --state $G/jdk.state --jobs 1 > $L/jdk.txt 2>&1; echo "exit $?" >> $L/jdk.txt
