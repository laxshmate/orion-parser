# cloud/material-cktsd2: Checker TS-D2 の材料(コードではありません)

`cloud/six-langs` の `ea6c63fc`(TypeScript の診断の直しの差し戻し TS-D2)を検証した
Checker TS-D2(2026-12-25、クラウド)が作った攻撃と道具です。判定は FAIL。
報告の原文は `cloud/six-langs` の `docs/handoff/2026-12-25-checker-tsd2-report.md` にあります。

`cktsd2.tar.gz` を展開すると `cktsd2-new/` ができます。中の `README.md` に道具の説明があります。最初に `cd cktsd2-new && . ./env.sh`。

- 入力の生成: `gen.py`、`gen_b.py`(群 W1〜W8、H1・H2、J。乱数の種は固定)
- 正解役(TypeScript 5.9.3 / typescript-estree 8.75.0)と比較: `oracle.sh`、`run.sh`、`run.py`、`probe.py`(3 者を並べる・最小化)、`srv.py`、`osrv.cjs`、`yr.cjs`
- 集計: `rep.py`、`causes.py`(退行の原因の分類)、`crash.py`(例外)、`residual.py`、`tsd_lost.py`
- 時間: `perf.py`、`perf_long.py` と結果
- 手書きの例: `hand1.jsonl`〜`hand6.jsonl`、`old_found.jsonl`、`cli/`
- `cases/`(生成した入力)、`oracle/`(TypeScript の答え)、`out/`(Orion の答え。NEW = `ea6c63fc`、OLD = `744733c1`)、`part1/`(再実測の記録)

道具には作った環境のパス(`/home/user/wt/cktsd2`、`/home/user/cktsd2-new`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: `third_party/`(群 H3・T1・F1。公開プロジェクトと TypeScript のテストのファイルの本文を含む入力と、その答え)。
`gen_b.py` と固定版のコーパス(`tools/cloud/setup.sh jscorpus`)、TypeScript のアーカイブから作り直せます。
