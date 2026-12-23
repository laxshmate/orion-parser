# audit9-material: C 監査9回目の材料(コードではありません)

`maker-z-audit9` の作業を別の環境(クラウドなど)で続けるための材料です。
元は作業していた PC の `C:/tmp` にありました。出力・キャッシュ・pickle は除き、ソースと一覧だけを入れています。
PC のユーザ名を含むパスは `Users/USER` に置き換えています。

| ファイル | 展開すると | 中身 |
|---|---|---|
| `audit9.tar.gz` | `orion-c-audit9/` | 監査9回目の監査役の報告(`REPORT_auditor.md`)、159 本(`cases/`)、比べる道具(`one_file.py` `run_all.py` `summary.py` `cfgcmp.py` `dfgcmp.py` `tgt.py` `quick.sh`) |
| `checkers.tar.gz` | `ck9f/` `ck9g/` `ck9h/` | Checker 1〜3 の攻撃(`att/`)、再測定の一覧と基準の結果(`ck9h/re/`)、道具(`recmp.py` ほか) |
| `makers.tar.gz` | `mj9/` … `mz9/` | 各 Maker の変種と生成スクリプト。Z の行列は `mz9/m1`〜`m5` |
| `target-profile/` | — | 手元の検証で使っていた GNU の設定 `gnu-11.4-glibc-2.35` の控え(下記) |

`target-profile/` の中身(`orion-parser target make` を WSL の Ubuntu 22.04.4 で実行して作ったもの):

- `profile.json`: 設定の本体(GCC 11.4.0 の定義済みマクロ、ヘッダーの探索順、`__has_attribute` などの値)
- `sysroot.sha256.gz`: 写し取ったヘッダー 5,149 本の SHA-256 の一覧(ヘッダー本体は入れていません)
- `wsl-packages.txt`: そのときの WSL に入っていた開発用パッケージと版(gcc-11 11.4.0-1ubuntu1~22.04、libc6-dev 2.35-0ubuntu3.8、linux-libc-dev 5.15.0-119.129 ほか)

別の環境で作った設定が同じものか、この 3 つと比べて確かめます。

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
