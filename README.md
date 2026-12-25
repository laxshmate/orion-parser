# cloud/material-ckj1: Checker J1 の材料(コードではありません)

`cloud/six-langs` の `744733c1`(JavaScript の段階 J1: `.js` のモジュール判定と CommonJS の読み方)を検証した
Checker J1(2026-12-24、クラウド)が作った攻撃と道具です。判定は FAIL。
報告の原文は `cloud/six-langs` の `docs/handoff/2026-12-24-checker-j1-report.md` にあります。

`ckj1.tar.gz` を展開すると `ckj1/` ができます。中の `README.md` に道具の説明があります。

- 事例の生成(乱数の種は固定): `gen_detect.py`(構文の検出 6,449 例)、`gen_asi.py`(セミコロン省略 × 次の行 1,999 例)、
  `gen_kinds.py`(`package.json`・拡張子・リンク・パス 2,669 例)、`gen_cjs.py`、`gen_enc.py`、`gen_min.py`(報告 §4 の最小例)
- 比較: `run.py` `batch.cjs` `ana.py`(Node 24.20.0 に聞いて Orion と比べる)、`treecmp.py` `wrap_acorn.cjs`(木の比較)、
  `noexec.cjs` `filescmp.py` `projects.py`(実コードを実行せずに判定を聞く)、`fuzz.py` `perf.py` `entry.py` `api2.py` `rootpj.sh`
- 新旧比較: `make_explicit.py` `dump_explicit.py`
- `out/`: 全結果

道具には作った環境のパス(`/home/user/wt/ckj1`、`/home/user/ckj1`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: 作業用の一時フォルダ(`tmp/`)。

**2026-12-24 の作り直し**: `explicit.json`(Test262 のファイルの本文を含む一覧)を除きました。`make_explicit.py` と固定版の Test262 から作り直せます。このブランチは 2026-12-25 に作り直し、それより前のコミット(除いたファイルを含むもの)はブランチの履歴から消しました。
