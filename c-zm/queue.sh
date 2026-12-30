#!/bin/bash
# queue.sh: one line of queue.txt at a time (heavy runs, never two at once)
cd /home/user/a9zl/mp10
while true; do
  l=$(head -1 queue.txt 2>/dev/null); [ -z "$l" ] && { sleep 5; continue; }
  [ "$l" = END ] && break
  echo "START $l $(date -u +%T)" >> queue.log; bash -c "$l" >> queue.log 2>&1; echo "END $l $(date -u +%T)" >> queue.log
  tail -n +2 queue.txt > queue.tmp; mv queue.tmp queue.txt
done
