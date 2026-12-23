# audit9-material: C 監査9回目の材料(コードではありません)

`maker-z-audit9` の作業を別の環境(クラウドなど)で続けるための材料です。
元は作業していた PC の `C:/tmp` にありました。出力・キャッシュ・pickle は除き、ソースと一覧だけを入れています。
PC のユーザ名を含むパスは `Users/USER` に置き換えています。

| ファイル | 展開すると | 中身 |
|---|---|---|
| `audit9.tar.gz` | `orion-c-audit9/` | 監査9回目の監査役の報告(`REPORT_auditor.md`)、159 本(`cases/`)、比べる道具(`one_file.py` `run_all.py` `summary.py` `cfgcmp.py` `dfgcmp.py` `tgt.py` `quick.sh`) |
| `checkers.tar.gz` | `ck9f/` `ck9g/` `ck9h/` | Checker 1〜3 の攻撃(`att/`)、再測定の一覧と基準の結果(`ck9h/re/`)、道具(`recmp.py` ほか) |
| `makers.tar.gz` | `mj9/` … `mz9/` | 各 Maker の変種と生成スクリプト。Z の行列は `mz9/m1`〜`m5` |

展開の例:

```bash
mkdir -p /tmp/a9 && cd /tmp/a9
git -C <リポジトリ> show origin/audit9-material:audit9.tar.gz   | tar -xz
git -C <リポジトリ> show origin/audit9-material:checkers.tar.gz | tar -xz
git -C <リポジトリ> show origin/audit9-material:makers.tar.gz   | tar -xz
```

道具と一覧(`*.lst`)には Windows の絶対パス(`C:/tmp/...`、`C:/tmp/orion-wt-bf178c2` など)が直に書いてあります。
使う前に、展開先とリポジトリの場所に書き換えてください。
使い方と注意は `maker-z-audit9` ブランチの `docs/handoff/2026-12-23-cloud.md` にあります。
