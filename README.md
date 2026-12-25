# cloud/material-ck4: Checker 4 の材料(コードではありません)

`cloud/audit9-stage2` の `0492e31a` を検証した Checker 4(2026-12-23、クラウド)が作った攻撃と道具です。
判定は FAIL。報告の原文は `cloud/audit9-stage2` の `docs/handoff/2026-12-23-cloud-stage2.md` にあります。

`ck9i.tar.gz` を展開すると `ck9i/` ができます(`audit9-material` の `ck9f` `ck9g` `ck9h` と同じ並びに置く想定)。

- `scr/`: 変種の生成(`gen1.py` `gen2.py`)、判定(`jd.py`。文言つき)、集計(`sm.py`)、以前のコミットとの比較(`reg.py`)、最小化(`red.py`)、
  1 行の例を clang と Orion で比べる `q.py`、三つ組(`tri.py`)、`__has_*`(`has.py`)、入口とキャッシュ(`ent.py`)、コーパス(`corp.py` `knrconv.py`) ほか
- `gen/`: 変種の一覧(`*.lst`)と、退行・規則内の不一致の最小例(`reg_candidates.txt` `reg2.txt` `z1_probe.txt` `z2_probe.txt` `pre_probe.txt`)
- `att/`: 変種(約 10,700 本)と結果の jsonl
- `log/`: 測定の記録

道具には作った環境のパス(`/home/user/wt/ck4`、`/home/user/a9ck4`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: 以前のコミットの `src` の写し(`old/`)と、再測定の出力(`re/`)。

**2026-12-24 の作り直し**: コーパス(zlib ほか)のファイルを書き換えて作った入力(`att/knrconv/`)を除きました。道具と、`setup.sh corpus` で取り寄せるコーパスから作り直せます。このブランチは 2026-12-25 に作り直し、それより前のコミット(除いたファイルを含むもの)はブランチの履歴から消しました。
