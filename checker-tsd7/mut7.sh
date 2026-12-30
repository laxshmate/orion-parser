#!/bin/bash
# mut7.sh : one change of the implementation at a time; which group of check_ts_diag_variants.py finds it?
. /home/user/cktsd7/env.sh; M=/home/user/cktsd7/mut; mkdir -p $M; 
python - <<'P'
import json
R="reader.py"; S="reader_scanner.py"; Q="missing_parts.py"; P="pipeline.py"
m=[("args-end",R,'ARGUMENTS: frozenset({END, ")", ";"})','ARGUMENTS: frozenset({END, ")"})'),
("1135",R,"ARGUMENTS: 1135","ARGUMENTS: 1137"),("outer-lists",R,"            if lists & 1 and (self.starts_element(other, True) or self.ends_list(other)):\n                return True\n","            pass\n"),
("dot-newline",R,"if self.bits & NEW_LINE and self.tok in _WORDS and self.ahead(self.next_is_word_on_line):","if False:"),
("same-place",S,"if not errors or errors[-1][1] != start:","if True:"),("own-awaits",R,"OWN_AWAITS if flags & AWAITS and body","0 if flags & AWAITS and body"),
("ignored",Q,"if token.lexpos not in ignored:","if True:"),("empty-ignored",R,"self.ignored.append((self.start, self.end))","pass"),
("skipped",R,"self.skipped.append((reader.start, reader.end))","pass"),("enum-1357",R,"1357 if kind == ENUM_MEMBERS else 1005","1005"),
("taken-over",R,'if question == "parameter":','if question == "-":'),("no-arrows",R,"if at in self.no_arrows or at in self.known_no_arrows:","if at in self.no_arrows:"),
("heritage-1109",R,"HERITAGE_TYPES: 1109","HERITAGE_TYPES: 1128"),("1144",R,"generator, name, 1144)","generator, name, 1005)"),("jsx-17008",R,"self.report(17008, at, tag.end - at)","self.report(17002, at, tag.end - at)"),
("escaped-1260",S,"if self.bits & 6 and self.tok in KEYWORDS:","if False:"),("2809",R,"            self.error(2809)\n","            self.error(1005)\n"),("infer-bound",R,"if self.context & NO_CONDITIONAL or self.tok != \"?\":","if True:")]
json.dump(m,open("mut/list.json","w"))
P
for i in $(seq 0 17); do
  D=$M/T; rm -rf $D; mkdir -p $D/tools; cp -r /home/user/wt/cktsd7/src $D/src; mkdir $D/tools/conformance; cp /home/user/wt/cktsd7/tools/conformance/*.py /home/user/wt/cktsd7/tools/conformance/*.cjs /home/user/wt/cktsd7/tools/conformance/*.mjs /home/user/wt/cktsd7/tools/conformance/package*.json $D/tools/conformance/ 2>/dev/null; ln -s /home/user/wt/cktsd7/tools/conformance/node_modules $D/tools/conformance/node_modules
  n=$(python - $i <<'P'
import json,sys
n,f,a,b=json.load(open("mut/list.json"))[int(sys.argv[1])]; p="mut/T/src/orionparser/languages/typescript/"+f; s=open(p).read(); assert a in s,n; open(p,"w").write(s.replace(a,b,1)); print(n)
P
) || { echo "$i not applied"; continue; }
  for g in cut broken parameters empty missing stray arrows escapes tails names blocks early; do
    r=$(PYTHONPATH=$D/src nice python $D/tools/conformance/check_ts_diag_variants.py $g 2>&1); c=$?; if [ $c != 0 ]; then echo "$n: found by $g: $(echo "$r" | grep differences | cut -c1-150)"; break; fi; done
  [ $c = 0 ] && echo "$n: NOT FOUND in 12 groups"
done
rm -rf $M/T; echo done
