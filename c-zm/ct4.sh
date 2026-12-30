#!/bin/bash
# ct4.sh MODE TEXT: ct2.py, short
cd /home/user/a9zl/mp10; timeout 100 ./zq ct2.py ${T:-/home/user/wt/zm} "$1" "$2" 2>/dev/null | grep "^ERR\|^  F\|^STOP\|^/tmp" | cut -c1-${W:-260}
