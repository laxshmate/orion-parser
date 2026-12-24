#!/bin/bash
# The Checkers' attack sets against one tree, one run at a time and resumable (both judges skip the files they have).
#
#     tools/cloud/attacks.sh TREE OUTDIR [ck3] [ck4]
#
# ck3  Checker 3's sets (material ck9h/att: xk vf ty ty2 xa pw), judged by ck9h/vr2.py  -> OUTDIR/ck3/<set>_<triple>.jsonl
# ck4  Checker 4's sets (material ck9i/gen/<set>.lst: kd kr kc ii tp ve tg), judged by ck9i/scr/jd.py (which keeps the
#      messages; 60 s per file)                                                         -> OUTDIR/ck4/<set>_<triple>.jsonl
# Three targets, GNU and strict.  The material ($ORION_MATERIAL, default /home/user/a9) must point at TREE
# (fix_material_paths.py --remap).  Then:  python tools/cloud/attacks_summary.py OUTDIR
set -uo pipefail
TREE="$(cd "$1" && pwd)"
OUT="$2"
shift 2
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$HERE/env.sh" "$TREE"
M="${ORION_MATERIAL:-/home/user/a9}"
TRIPLES="x86_64-linux-gnu arm-linux-musleabi aarch64-linux-gnu"
[ $# -eq 0 ] && set -- ck3 ck4
mkdir -p "$OUT/ck3" "$OUT/ck4"
for part in "$@"; do
    for triple in $TRIPLES; do
        if [ "$part" = ck3 ]; then
            for s in xk vf ty ty2 xa pw; do
                python "$M/ck9h/vr2.py" "$TREE" "$triple" "$OUT/ck3/${s}_$triple.jsonl" "$M"/ck9h/att/$s/*.c 2>> "$OUT/ck3/err.log"
                echo "ck3 $s $triple exit $? $(date -u +%T)" >> "$OUT/progress.log"
            done
        else
            for s in kd kr kc ii tp ve tg; do
                TMO=60 python "$M/ck9i/scr/jd.py" "$TREE" "$triple" "$OUT/ck4/${s}_$triple.jsonl" "@$M/ck9i/gen/$s.lst" 2>> "$OUT/ck4/err.log"
                echo "ck4 $s $triple exit $? $(date -u +%T)" >> "$OUT/progress.log"
            done
        fi
    done
done
echo "ATTACKS DONE $* $(date -u +%T)" >> "$OUT/progress.log"
