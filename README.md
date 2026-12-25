# cloud/material-ck6: Checker 6 の材料(コードではありません)

`cloud/audit9-stage2` の `eb8f8583` を検証した Checker 6(2026-12-25、クラウド)が作った攻撃と道具です。判定は FAIL。
報告の原文は `cloud/audit9-stage2` の `docs/handoff/2026-12-25-checker6-report.md` にあります。

`ck9k.tar.gz` を展開すると `ck9k/` と `ck9j/p1/`(Part 1 の再実測の結果)ができます。`ck9k/README.md` に道具の説明があります。
材料の本体(`audit9-material` の `ck9a`〜`ck9i`、`cloud/material-ck5` の `ck9j`)と同じフォルダに置いて使います。

- `ck9k/scr/`: 14 集合の再実測 `fa.py`、7 集合の比較 `cmp7.py`、判定 `j6.py`、分類 `sm6.py`、集計 `sum6.py`、
  1 行の例を以前の 4 版と比べる `cmpr.sh` / `q6.py`、生成器 `g_od.py` `g_ou.py` `g_al.py` `g_af.py` `g_fm.py` `g_mi.py` `lay6.py`、
  乱数・寛容な解析・キャッシュ・深い入れ子・入口の比較 `fz6.py` `soft6.py` `cm6.py` `scale6.py` `ent6.py`
- `ck9k/gen/`: 新しい 15 集合(28,316 本)と、最小例 `r1.txt`〜`r19.txt`
  (誤拒否は `r2.txt` `r5.txt` `r7.txt`、位置の退行は `r1.txt` `r3.txt` `r4.txt` `r10.txt` `r12.txt`〜`r15.txt`)
- `ck9k/att/`(判定の jsonl)、`ck9k/log/`

道具には作った環境のパス(`/home/user/wt/ck6`、`/home/user/a9ck6`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: `ck9k/corpus_derived/`(コーパスのソースを書き換えて作った入力。zlib・lua・c-testsuite 由来)。
コーパス(`tools/cloud/setup.sh corpus`)と `ck9k/scr` の道具から作り直せます。
