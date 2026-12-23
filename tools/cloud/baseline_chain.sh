#!/bin/bash
# The checks of the baseline table (docs/handoff/2026-12-23-cloud.md, section 5), one at a time and resumable:
# the same commands, in the same order, as Checker 3's chain (material: ck9h/chain.sh).
#
#     tools/cloud/baseline_chain.sh TREE LOGDIR [step ...]
#
# TREE    the worktree under test (its .venv is used; the material must point at it: fix_material_paths.py --repo / --remap)
# LOGDIR  one log per step (<step>.log, last line "exit N") and <step>.done; a finished step is skipped
# steps   cases pedantic dataflow dataflow_strict target_builtins corpus graph cache audit159 tgt   (default: all)
#
# audit159 and tgt run the harness copy Checker 3 used ($ORION_MATERIAL/ck9h/h); their results go to
# out/ cfg/ summary_cloud.txt tgt_*_cloud.jsonl there (summary_ck.txt is the PC's result).
set -uo pipefail
TREE="$(cd "$1" && pwd)"
LOG="$2"
shift 2
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$HERE/env.sh" "$TREE"
ORION_MATERIAL="${ORION_MATERIAL:-/home/user/a9}"
H="$ORION_MATERIAL/ck9h/h"
mkdir -p "$LOG"

run() {   # run STEP COMMAND...   (in the current directory)
    local step="$1"
    shift
    [ -f "$LOG/$step.done" ] && return 0
    echo "=== $step START $(date -u +%T)" >> "$LOG/chain.log"
    "$@" > "$LOG/$step.log" 2>&1
    local status=$?
    echo "exit $status" >> "$LOG/$step.log"
    echo "=== $step exit $status $(date -u +%T)" >> "$LOG/chain.log"
    touch "$LOG/$step.done"
}

step_cases()           { cd "$TREE" && run cases python tools/conformance/check_c_cases.py; }
step_pedantic()        { cd "$TREE" && run pedantic python tools/conformance/check_c_pedantic.py; }
step_dataflow()        { cd "$TREE" && run dataflow python tools/conformance/check_c_dataflow.py; }
step_dataflow_strict() { cd "$TREE" && run dataflow_strict python tools/conformance/check_c_dataflow.py --strict; }
step_target_builtins() { cd "$TREE" && run target_builtins python tools/conformance/check_c_target_builtins.py; }
step_corpus() {
    cd "$TREE" || return
    [ -f "$ORION_C_CORPUS/manifest.json" ] || run corpus_fetch python tools/conformance/fetch_c_corpus.py fetch
    run corpus_preprocess python tools/conformance/fetch_c_corpus.py preprocess
    run corpus_oracle python tools/conformance/fetch_c_corpus.py oracle
}
step_graph()           { cd "$TREE" && run graph python tools/conformance/check_c_graph.py; }
step_cache()           { cd "$TREE" && run cache python tools/conformance/check_c_cache.py; }
step_audit159() {
    cd "$H" || return
    mkdir -p out cfg
    JOBS=1 run audit159_run python run_all.py
    rm -f "$LOG/audit159_summary.done"
    run audit159_summary python summary.py
    cp "$LOG/audit159_summary.log" "$H/summary_cloud.txt"
}
step_tgt() {
    cd "$H" || return
    run tgt_arm   python tgt.py arm-linux-musleabi  tgt_arm_cloud.jsonl   cases/*.c
    run tgt_armhf python tgt.py arm-linux-gnueabihf tgt_armhf_cloud.jsonl cases/*.c
    run tgt_a64   python tgt.py aarch64-linux-gnu   tgt_a64_cloud.jsonl   cases/*.c
}

steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(cases pedantic dataflow dataflow_strict target_builtins corpus graph cache audit159 tgt)
for step in "${steps[@]}"; do
    "step_$step"
done
echo "CHAINDONE $(date -u +%T)" >> "$LOG/chain.log"
