. /home/user/wt/ckja1h/tools/cloud/env.sh /home/user/wt/ckja1h
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS
export OLDE=/home/user/wt/ckja1e PYTHONDONTWRITEBYTECODE=1 TMPDIR=/home/user/ckja1h/new8/tmp L=/home/user/ckja1h/new8/log N=/home/user/ckja1h W=/home/user/wt/ckja1h OLD=/home/user/wt/ckja1c OLDD=/home/user/wt/ckja1d PYTHONPATH=/home/user/ckja1h/new8:/home/user/ckja1h:/home/user/ckja1h/new
EXP=""; for p in api code tree util comp; do EXP="$EXP --add-exports jdk.compiler/com.sun.tools.javac.$p=ALL-UNNAMED"; done
jv(){ nice -n 3 $ORION_JDK/bin/java -Xss64m -Xmx2g -XX:+UseSerialGC $EXP -cp $N/cls "$@"; }
ora(){ jv CkAttr "$@"; }
fix(){ jv CkFix "$@" 2>/dev/null; }
worp(){ nice -n 3 $ORION_JDK/bin/java -Xss64m -Xmx2g -XX:+UseSerialGC $EXP -cp $N/new/cls2:$N/cls CkWP2 "$@"; }
wor(){ jv CkWorld "$@"; }
hand(){ python $N/mk.py $1.txt out/$1.b; ora out/$1.b out/$1.o; python ck.py out/$1.b out/$1.o -j 1 -n 60; }
export PYTHONPATH=/home/user/ckja1h/new8:/home/user/ckja1h/new7:/home/user/ckja1h/new6:/home/user/ckja1h:/home/user/ckja1h/new
