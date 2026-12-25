# cloud/material-ckj2: Checker J2 の材料(コードではありません)

`cloud/six-langs` の `d76e067a`(JavaScript の段階 J2: 名前解決)を検証した
Checker J2(2026-12-24、クラウド)が作った攻撃と道具です。判定は FAIL。
報告の原文は `cloud/six-langs` の `docs/handoff/2026-12-24-checker-j2-report.md` にあります。

`ckj2.tar.gz` を展開すると `ckj2/` ができます。中の `README.md` に道具の説明があります。最初に `. ckj2/env.sh`。

- 差の再現: `hand.py`(手書き 146 例)、`show.py`(1 例ずつ)
- 値の乱択(実行して、どの束縛が読まれた / 書かれたかを観測する): `vf.sh` `one.py`
- `eval` の範囲: `scoped_eval.py`、import / export: `modfuzz.py`
- 検査の検査(わざと間違えたグラフ 47 種): `ck_mut.py`
- 「一番内側のスコープで決める」の独立の判定: `nesting.py` `nesting.cjs`
- 属性の照合: `attrs.py`、実コード: `real_cases.py` `real.sh`、深さ・位置・決まった出力・大きいファイル: `robust.py` `bigq.sh`
- `state/`: 結果

道具には作った環境のパス(`/home/user/wt/ckj2`、`/home/user/ckj2`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: 作業用のフォルダ(`run/`、83 MB。道具で作り直せます)。

**2026-12-24 の作り直し**: `real-deps.json` `real-last.json` `real-proj.json`(公開プロジェクトと `node_modules` のファイルの本文を含む一覧)、`sample262.json`(Test262 の本文を含む一覧)、`state/*.in.json` を除きました。`real_cases.py` などの道具と固定版の材料から作り直せます。このブランチは 2026-12-25 に作り直し、それより前のコミット(除いたファイルを含むもの)はブランチの履歴から消しました。
