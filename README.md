# cloud/material-ck5: Checker 5 の材料(コードではありません)

`cloud/audit9-stage2` の `62290dfb` を検証した Checker 5(2026-12-24、クラウド)が作った攻撃と道具です。
判定は FAIL。報告の原文は `cloud/audit9-stage2` の `docs/handoff/2026-12-24-checker5-report.md` にあります。

`ck9j.tar.gz` を展開すると `ck9j/` ができます(`audit9-material` の `ck9f` `ck9g` `ck9h`、`cloud/material-ck4` の `ck9i` と同じ並びに置く想定)。
中の `README.md` に道具の説明があります。

- `scr/`: Part 1 の再実測(`part1.sh`。再開可)、判定(`j5.py` `w5.py`)、1 行の例を clang・Orion・以前の 3 版で比べる `q5.py`、
  分類(`sm5.py`)、Checker 4 の 7 集合の比較(`cmp4.py`)、生成器(`gen5.py`〜`gen8.py` `lay.py`)、
  壊れた入力(`fz.py` `fzreg.py`)、書き換え(`soft.py` `cm.py`)、深い入れ子(`scale.py`)、三つ組(`tr5.py`)、キャッシュ(`ca5.py`)
- `gen/`: 変種と、退行の最小例(`reg5.txt`)、誤拒否の例(`p_att.txt` `p_fmt.txt`)、ほかの探り(`p_*.txt`)
- `att/`: 結果の jsonl、`p1/`: Part 1 の結果、`log/`: 測定の記録、`fz/`: 壊れた入力

道具には作った環境のパス(`/home/user/wt/ck5`、`/home/user/a9ck5`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: 以前のコミットの `src` の写し(`old/`。`0492e31a` `535cb9e5` `202a865` の `git archive` で作れます)。

**2026-12-24 の作り直し**: コーパス(zlib ほか)のファイルを書き換えて作った入力(`cm/`)を除きました。道具と、`setup.sh corpus` で取り寄せるコーパスから作り直せます。このブランチは 2026-12-25 に作り直し、それより前のコミット(除いたファイルを含むもの)はブランチの履歴から消しました。
