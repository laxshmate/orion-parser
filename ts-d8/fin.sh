#!/bin/bash
# all other checks; one at a time, resumable
set -uo pipefail
W=/home/user/wt/tsd8; L=/opt/orion-env/log/tsd8/final
. $W/tools/cloud/env.sh $W; cd $W; export PYTHONDONTWRITEBYTECODE=1
C=$ORION_LANG/cases; S=$L/state; mkdir -p $S $L/tmp; export TMPDIR=$L/tmp
run() { local step="$1"; shift; [ -e "$L/$step.done" ] && return 0
  echo "=== $step START $(date +%T)" >> $L/run.log; nice -n 10 "$@" > "$L/$step.log" 2>&1; local rc=$?
  echo "exit $rc" >> "$L/$step.log"; echo "=== $step exit $rc $(date +%T)" >> $L/run.log; touch "$L/$step.done"; }
run access      python tools/conformance/check_ts_access_trivia.py $ORION_TS_TGZ
run nsawait     python tools/conformance/check_ts_namespace_await.py $ORION_TS_TGZ
run stmtstarts  python tools/conformance/check_ts_statement_starts.py $ORION_TS_TGZ
run typelist    python tools/conformance/check_ts_type_list_starts.py $ORION_TS_TGZ
run mk_kinds    python tools/conformance/check_js_module_kind.py kinds
run mk_forms    python tools/conformance/check_js_module_kind.py forms
run mk_pairs1   python tools/conformance/check_js_module_kind.py pairs --seed 1 --state $S/pairs1.jsonl
run mk_lines    python tools/conformance/check_js_module_kind.py lines
run mk_detect   python tools/conformance/check_js_module_kind.py detect
run mk_packages python tools/conformance/check_js_module_kind.py packages
run scopes      python tools/conformance/check_js_scopes.py
run js_mutations python tools/conformance/check_js_mutations.py
run ts_lib      python tools/conformance/check_ts_ast.py $C/ts-lib.json --state $S/ts-lib.jsonl
run ts_compiler python tools/conformance/check_ts_ast.py $C/ts-compiler.json --state $S/ts-compiler.jsonl --chunk 10
run ts_conf     python tools/conformance/check_ts_ast.py $C/ts-conformance.json --state $S/ts-conformance.jsonl
run ts_ctests   python tools/conformance/check_ts_ast.py $C/ts-compiler-tests.json --state $S/ts-compiler-tests.jsonl
run js_acorn    python tools/conformance/check_js_ast.py $C/js-acorn.json --state $S/js-acorn.jsonl
run js_test262  python tools/conformance/check_js_ast.py $C/js-test262.json --state $S/js-test262.jsonl
run names_t262   python tools/conformance/check_js_names.py $C/js-test262.json --state $S/names-test262.jsonl --jobs 2
run names_t262_report python tools/conformance/check_js_names.py --report $S/names-test262.jsonl
run js_accept   python tools/conformance/check_js_exponentiation.py $ORION_TEST262_TGZ . --variants --mismatch-report $L/js_accept_mismatch.json
echo "RUN DONE $(date +%T)" >> $L/run.log
