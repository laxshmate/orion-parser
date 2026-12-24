# cloud/material-ckv0: Checker V0 の材料(コードではありません)

`cloud/six-langs` の `e8fd05c9`(Java の段階 V0: AST の全ノードの位置の付与)を検証した
Checker V0(2026-12-24、クラウド)が作った攻撃と道具です。判定は PASS。
報告の原文は `cloud/six-langs` の `docs/handoff/2026-12-24-checker-v0-report.md` にあります。

`ckv0.tar.gz` を展開すると `ckv0/` ができます。中の `README.md` に道具の説明があります。最初に `cd ckv0 && . ./env.sh`。

- 独立の正解役(`com.sun.source` の公開 API だけ): `CkOracle.java` `CountOracle.java` `EP.java`
- 独立の突き合わせ: `ck.py` `run_cases.py`(範囲の文字列を切り出して解析し直す、括弧や `;`、親子の包含、`loc`、文書コメント、javac との多重集合の比較)、`extra.py`
- 入力の生成: `gen.py`(4,800 本)、`special.py`(手書き 539 例)、`deep.py`(深い・長い入力)、`corrupt.py`(壊した入力を作る道具)
- 括弧つきの変数と `++` / `--`: `targets.py`(4,762 例)、V0 の前との比較: `oldnew.sh` `cmp.py`
- Maker の検査にかける: `maker_on.py`、API と CLI: `apps.sh` `guitest.py`
- `gen/`(生成した入力)、`log/`(結果)

道具には作った環境のパス(`/home/user/wt/ckv0`、`/home/user/ckv0`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: JDK のソースの写し(`src/`、`work/`)と、JDK のソースを壊して作った入力(`gen/broken/`)。
どちらも固定版の JDK(`$ORION_JDK/lib/src.zip`)と道具(`corrupt.py`)から作り直せます。
