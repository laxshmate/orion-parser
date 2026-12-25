# cloud/material-ckja1: Checker JA1 の材料(コードではありません)

`cloud/six-langs` の `5c0d094a`(Java の段階 JA1: 宣言のノードと 1 ファイルの名前解決)を検証した
Checker JA1(2026-12-25、クラウド)が作った攻撃と道具です。判定は FAIL。
報告の原文は `cloud/six-langs` の `docs/handoff/2026-12-25-checker-ja1-report.md` にあります。

`ckja1.tar.gz` を展開すると `ckja1/` ができます。中の `README.md` に道具の説明があります。最初に `cd ckja1 && . ./env.sh`。

- 独立の正解役(javac を属性づけまで進めて `Trees.getElement`・フラグ・定数の値を聞く): `src/CkAttr.java`
- 突き合わせ: `ck.py`、集計 `agg.py`
- 入力の生成: `gen1.py`〜`gen4.py`、`gen3b.py`、`gen8.py`、`uni.py`、手書き `hand1.txt`〜`hand13.txt`(`mk.py` で束にする)
- 検査の検査(わざと間違えたグラフ 46 種): `badgraph.py`
- 深い入力・壊した入力・決まった出力: `deep.py`、`corrupt.py`、`det.py`
- JA1 の前(`e8fd05c9`)との比較: `pd.py`、`pdiff.py`
- 実行して確かめた例: `run/Sup.java`、`run/Tv.java`
- `out/`(生成した入力と答え)、`log/`(結果)

FAIL の理由の再実行(報告 §9): N = 6(F1)、9・10(F2・F3)、3・7・8(F4・F5)で
`python mk.py handN.txt out/hN.b; ora out/hN.b out/hN.o; python ck.py out/hN.b out/hN.o`

道具には作った環境のパス(`/home/user/wt/ckja1`、`/home/user/ckja1`)が直に書いてあります。使う前に書き換えてください。
入れていないもの: JDK のソースの写し(`jdk_derived/`)、コンパイルした `.class`。
JDK のソースは固定版の JDK(`$ORION_JDK/lib/src.zip`)から展開し直せます(`jdk.sh` の先頭の説明)。
`log/` には JDK のファイル名・位置・識別子の名前が出ますが、ソースの本文は入っていません。
