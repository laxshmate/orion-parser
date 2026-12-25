# cloud/material-cktsd: Checker TS-D の材料(コードではありません)

`cloud/six-langs` の `329504b8`(TypeScript 5.9.3 との診断の差 4 形の直し TS-D)を検証した
Checker TS-D(2026-12-24、クラウド)が作った攻撃と道具です。判定は FAIL。
報告の原文は `cloud/six-langs` の `docs/handoff/2026-12-24-checker-tsd-report.md` にあります。

`cktsd.tar.gz` を展開すると `cktsd/` ができます。中の `README.md` に道具の説明があります。

- 生成: `gen.py` `gen2.py` `gen3.py` `corpus_cases.py`(攻撃用の例 55,004。うち `await /正規表現/` の系統 24,209)
- 正解役と比較: `oracle.cjs`(TypeScript 5.9.3 の `parseDiagnostics` と typescript-estree の木)、`orion.py` `orion_many.py` `run.sh`
- 集計: `report.py` `q.py` `summary.txt`、時間: `perf.py`、再実測: `part1.sh` `part1/`
- `cases/`(例)、`out/`(変更後 `.NEW`、変更前 `.OLD` の結果)、`cli/`(CLI で落ちる例)

道具には作った環境のパス(`/home/user/wt/cktsd`、`/home/user/cktsd`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: 正解役の出力(`oracle/`、227 MB。`oracle.cjs` で作り直せます)。

**2026-12-24 の作り直し**: `cases/` のうち、TypeScript のテスト(`AC-*` `RJ-*` `R-ts-*`)、公開プロジェクトのファイル(`P` `G3`)、それらを壊して作った入力(`F`)の本文を含む一覧を除きました。`corpus_cases.py` `gen3.py` などの道具と固定版の材料から作り直せます。自分で生成した例(`A` `B1`〜`B7` `C1` `C2` `D` `E1` `E2` `G1` `G2`)は残しています。このブランチは 2026-12-25 に作り直し、それより前のコミット(除いたファイルを含むもの)はブランチの履歴から消しました。
