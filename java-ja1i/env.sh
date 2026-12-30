. /home/user/wt/ja1i/tools/cloud/env.sh /home/user/wt/ja1i
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS
export G=/home/user/ja1i-work N=/home/user/ckja1h W=/home/user/wt/ja1i CKTREE=/home/user/wt/ja1i PYTHONDONTWRITEBYTECODE=1 TMPDIR=/home/user/ja1i-work/tmp L=/opt/orion-env/log/ja1i PYTHONPATH=/home/user/ja1i-work/ck
EXP=""; for p in api code tree util comp; do EXP="$EXP --add-exports jdk.compiler/com.sun.tools.javac.$p=ALL-UNNAMED"; done
jv(){ nice -n 15 $ORION_JDK/bin/java -Xss64m -Xmx2g -XX:+UseSerialGC $EXP -cp $N/cls "$@"; }
ora(){ jv CkAttr "$@"; }
worp(){ nice -n 15 $ORION_JDK/bin/java -Xss64m -Xmx2g -XX:+UseSerialGC $EXP -cp $N/new/cls2:$N/cls CkWP2 "$@"; }
