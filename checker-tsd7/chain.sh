#!/bin/bash
# chain.sh N "G S" ... : one after another, resumable
. /home/user/cktsd7/env.sh; N=$1; shift
for p in "$@"; do set -- $p; nice python fuzz.py $1 $2 $N; done
