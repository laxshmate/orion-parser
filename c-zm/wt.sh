#!/bin/bash
# wt.sh: wait (up to 595 s) until the final measurement or a round says something new
cd /home/user/a9zl/mp10; S(){ cat r4[4-9].log /opt/orion-env/log/zm/final.log fin/*.sum 2>/dev/null | md5sum; }; a=$(S); for i in $(seq 59); do sleep 10; [ "$(S)" != "$a" ] && break; done
date +%T; tail -qn 2 r4[4-9].log 2>/dev/null; tail -n 1 /opt/orion-env/log/zm/final.log; tail -n 1 /opt/orion-env/log/zm/att/progress.log
