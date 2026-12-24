# 引き継ぎ書: クラウドでの段階 2(監査9回目の続き)の経過(2026-12-23)

`docs/handoff/2026-12-23-cloud.md` の「段階 2」を、クラウド(Ubuntu 24.04)で進めた記録です。
段階 1 の結果は `docs/handoff/2026-12-23-cloud-stage1.md`、解析器の状況は `docs/handoff/2026-12-13-c-audit9.md` にあります。

## 1. 一言でいうと

Maker Z の残りの項目は実装が終わり、統合ブランチ `cloud/audit9-stage2`(`0492e31a`)で、司令塔の測定では
**表の検査 9 項目・再測定・Checker 3 の攻撃がすべて基準どおりか、それ以上**です。
テスト全体は 5466 passed、153 skipped、56 failed、59 errors です(130 ファイル)。落ちているのは段階 1 と同じもの(PC にしか無いファイルを使う 49 failed・59 errors と、Windows 専用の 7 件)だけで、段階 2 の変更で落ちるようになったテストは 0 件です。
独立検証(Checker 4)の判定は **FAIL** です(§5)。再実測の退行は 0 件、段階 2 が新しく作った誤拒否も 0 件ですが、新しい攻撃で
「以前は一致し今は位置や文言が違う」退行 65 本と、仕様が実装済みと書く規則の中の不一致が見つかりました。Maker 3 人(Zc / Zd / Ze)に差し戻し、統合担当(Zi)が 1 本にまとめました(`095d7c22`)。司令塔の測定では表の検査・再測定・攻撃とも基準どおりで、Checker 4 の 7 集合の一致も増えています(§3)。さらにユーザの決定(構成名だけの三つ組は TargetMismatch)を入れた `62290dfb` を Checker 5 が検証し、判定は **2 回目も FAIL** でした(§5 の「独立検証 2 回目」)。再実測の数値はすべて再現し、Checker 4 の指摘はほぼ全部直っていましたが、新しい攻撃で、今回の変更が作った誤拒否 2 種類と、位置の退行 216 本(3 ターゲット合計)、実装済みと書いた規則の中の不一致が見つかりました。Maker 2 人(Zg / Zh)に差し戻しています。
**`feat/c-property-graph` への統合はしていません**(ユーザの了承が要ります)。

## 2. ブランチ

| ブランチ | 中身 |
|---|---|
| `cloud/env-setup` | 段階 1 の成果(環境の道具、`gnu_env.py`、POSIX のパスの 1 行) |
| `cloud/audit9-stage2` | **段階 2 の統合ブランチ。** `cloud/env-setup` + `tools/cloud/remeasure.py` + Maker Za + Maker Zb。検証の対象は `0492e31a` |
| `cloud/maker-za` / `cloud/maker-zb` | 各 Maker の作業ブランチ(すべて統合済み) |
| `cloud/maker-zc` / `-zd` / `-ze` | Checker 4 の差し戻しを受けた Maker の作業ブランチ(`cloud/maker-zi` で統合済み) |
| `cloud/maker-zi` | 上の 3 本の統合(競合の解消と、統合で見つけた順の規則。仕様 §12.22.19)。`cloud/audit9-stage2` に統合済み(`095d7c22`) |
| `cloud/maker-zf` | 構成名だけの三つ組を TargetMismatch にする(ユーザの決定)。統合済み(`62290dfb`) |
| `cloud/material-ck4` | Checker 4 の攻撃と道具(材料。コードではない) |
| `cloud/material-ck5` | Checker 5 の攻撃と道具(材料。`ck9j.tar.gz`) |
| `cloud/maker-zg` / `cloud/maker-zh` | Checker 5 の差し戻しを受けた Maker の作業ブランチ(作業中) |

`main` と `feat/c-property-graph` には触れていません。`GRAPH_SCHEMA_VERSION` は 20 → 23 です(Za + Zb で 21、差し戻しの統合で 23)。
`62290dfb` は Checker 5 が検証して FAIL(差し戻し中。次の検証の対象は差し戻しの統合後のコミット)。

## 3. 司令塔の測定(固定した detached worktree で、1 つずつ)

| 対象 | 表の検査 9 項目 | 再測定(153 組・62,876 判定) | Checker 3 の攻撃 | テスト全体 |
|---|---|---|---|---|
| 202a865 + 1 行 | 手元と一致(段階 1) | 一致 62,607。Checker 3 の結果と比べて退行 0・改善 0・clang の判定の違い 0 | — | 5211 passed, 147 skipped, 56 failed, 59 errors |
| 統合前(前回の Z の修正 18577fe + 1 行。`41c898d5`) | 同じ値 | 退行 0・改善 0 | — | 5211 passed, 147 skipped, 58 failed, 59 errors |
| 途中の統合(Za 2 回目 + Zb。`e845c842`) | 同じ値(pedantic は 5,306 本で差 0) | 退行 0・改善 0 | xk 25、vf 31、ty 36、ty2 30、xa 24、pw 27 | 5421 passed, 153 skipped, 59 failed, 59 errors |
| **最終の統合(`0492e31a`)** | **同じ値**(cases 172 / 46、pedantic 5,739 本・11,478 回で差 0、graph 0、dataflow 0 / 0、cache 0、target_builtins 0、159 本は 158 / 1、tgt は px02 / px08 / px23 / px24 だけ) | **退行 0・改善 0** | **xk 25 / 25、vf 31 / 31、ty 36 / 36、ty2 30 / 30、xa 24 / 24、pw 27 / 28**(3 ターゲット × 2 モードとも。残りは `pw22.c`) | 5466 passed、153 skipped、56 failed、59 errors(既知の 115 件だけ) |
| **差し戻しの統合(`095d7c22`)** | **同じ値**(cases 172 / 46、pedantic 7,587 本・15,174 回で差 0、graph 0、dataflow 0 / 0、cache 0、target_builtins 0、159 本は 158 / 1、tgt は px02 / px08 / px23 / px24 だけ) | **退行 0・改善 12**(一致 62,607 → 62,619) | 同じ(xk 25、vf 31、ty 36、ty2 30、xa 24、pw 27 / 28) | (測っていない。下の `62290dfb` で測る) |
| **Zf を入れた最終(`62290dfb`)** | **同じ値**(cases 172 / 46、pedantic 7,587 本・15,174 回で差 0、graph 0、dataflow 0 / 0、cache 0、target_builtins 0、159 本は 158 / 1、tgt は 3 構成とも 155 本 OK で残りは px02 / px08 / px23 / px24) | (測っていない。`095d7c22` との `src` の差は `targets.py` と `builtin_triples.py` の例外の削除だけ) | (同左) | 5630 passed、153 skipped、56 failed、59 errors(135 ファイル。既知の 115 件だけ) |

- 再測定は `tools/cloud/remeasure.py`。比べる相手は材料に入っている Checker 3 の結果(`ck9h/re/*.jsonl`、202a865 時点)です。
  **Windows 版と Linux 版の clang 18.1.8 の判定は、62,876 判定すべてで同じでした。** 156 組のうち 3 組(`ck2vr__CK_*`、1,512 本)は、
  元ファイル(PC の `C:/tmp/ck9`、`C:/tmp/ck9lm`)が材料に無く、測れていません。
- テスト全体の失敗と error のうち、115 件は段階 1 と同じもの(PC にしか無いファイル 108 件、Windows 専用 7 件)です。
- `tests/languages/python/test_scaling.py`(処理時間の比を測るテスト)は不安定です。Python の解析器を変えていない 202a865 でも 2 回に 1 回落ちます。
- `check_c_variants` は回していません(手元でも終わっていません。316 構成まで差 0)。

### テスト全体で見つかった退行(どれも直して最終の統合に入っている)

| 見つけた所 | 内容 | 原因 |
|---|---|---|
| 統合前(`41c898d5`) | `tests/graph/test_c_audit6_pp.py::test_strict_mode_defines_what_clang_defines`。前の宣言の未宣言の名前より、後ろの `_Static_assert` の条件の未宣言の名前を先に報告する | **前回の Z の修正 18577fe**(手元では全体のテストに通していなかった)。規則を「遅延した typo 訂正は同じ完全式の中だけ」に直した |
| 途中の統合(`e845c842`) | `tests/graph/test_c_audit8_literals.py::test_int128_typedef_names_are_not_predeclared_on_arm`。`__int128_t x;`(ARM)を「知らない型名」でなく「暗黙の int」と報告する | Maker Za の 1 回目の変更(位置は同じ 1:1 で文言だけ違うため、位置だけ比べる変種では見つからなかった) |

司令塔の切り分けの誤りが 1 つありました: 2 件目を「Za と Zb の統合で生じた」と判断しましたが、Za が作業中の worktree(未コミットの修正入り)を
測ったための誤りで、実際は Za 単独の退行でした。**測定は固定したコミットの worktree だけで行う**こと。

### Checker 4 の 7 集合(司令塔の測定。`tools/cloud/attacks.sh`、判定は `ck9i/scr/jd.py`、`095d7c22`)

位置が clang と一致した本数(GNU / 厳密)。x86-64 の値で、ARM と AArch64 は tg 以外同じです(tg は ARM 1191 / 1197、AArch64 1193 / 1199)。
Maker Zi の申告と全部同じ値でした。60 秒を超えたファイルは 0 本です。

| 集合 | 本数 | `0492e31a`(Checker 4) | `095d7c22` | 位置は同じで文言が違う | 誤拒否 | 誤受理 |
|---|---|---|---|---|---|---|
| kd(K&R の宣言の並び) | 1,096 | 1007 / 1010 | 1096 / 1094 | 141 / 183 | 0 / 0 | 0 / 0 |
| kr(再宣言) | 1,375 | 1374 / 1374 | 1375 / 1375 | 0 / 21 | 0 / 0 | 0 / 0 |
| kc(呼び出し) | 936 | 916 / 923 | 931 / 932 | 62 / 63 | 0 / 0 | 5 / 4 |
| ii(暗黙の int) | 2,215 | 1809 / 1854 | 2201 / 2208 | 309 / 334 | 0 / 0 | 11 / 4 |
| tp(typo) | 2,515 | 2282 / 2196 | 2412 / 2357 | 176 / 718 | 0 / 0 | 7 / 7 |
| ve(ベクトル) | 1,240 | 1049 / 1048 | 1136 / 1127 | 354 / 358 | 0 / 0 | 37 / 40 |
| tg(ターゲット) | 1,208 | 1060 / 1065 | 1189 / 1194 | 613 / 604 | 9 / 3 | 8 / 8 |

- 「文言が違う」は生の文字列の比較で、言い換え(`GNU extension (…) outside GNU mode` など)を含みます。
- tg の誤拒否(x86-64 で GNU 9・厳密 3)は残っています(Maker Zd の申告では `_BitInt` など)。
- 再測定の改善 12 判定は、`a02.c`・`a12.c`・`a16.c` の 3 ターゲット分です。

## 4. Maker がしたこと(数値は Maker の測定。上の表が司令塔の測り直し)

### Maker Za(構文側。仕様 §12.22.14 の Z1〜Z6)

- **Z1**(前回の 18577fe の規則を直したもの): 遅延した typo 訂正で報告が後ろへずれるのは、同じ完全式の中だけ。
- **Z2〜Z4**: K&R の引数の宣言は関数自身の Sema より先に、書かれた順に処理する。暗黙の int は宣言子の中の誤りの後、その宣言子の Sema の前。
  定数式の中の ext ベクトルの成分(vf10 / vf11)。
- **Z5**: プロトタイプの後の K&R の定義を clang と同じに合併する(修飾子だけの違いは GNU の拡張として受理、厳密モードは `promoted type …`)。
  **誤拒否の修正**です: `int f(const char *); int f(a) char *a; {…}` を以前は拒否していました(変種 2,613 本で、誤拒否は GNU 110 本 → 0 本、厳密 10 本 → 0 本)。
- **Z6**: 定義の戻り値が不完全な型なら `incomplete result type`。
- 変種の一致数(3 ターゲットとも同じ): 1,045 本で GNU 1027 / 厳密 1027、2,613 本で 2608 / 2605、typo の 1,071 本で 1071 / 1071。
  `tests/conformance/c_pedantic/w9z_*.c` が 1,547 本増えて 5,739 本に。
- 残る差は仕様 §12.22.14 の「残る差」に列挙(K&R と未定義のタグ、`const void` を返す定義、`const x 5;` の文言 など)。

### Maker Zb(ターゲット側。仕様 §12.22.15、§3.1、§12.19 R9)

- **三つ組**: 組込みの設定が三つ組の代わりに立つのは、clang の定義済みマクロ(11 個の `-std` すべて)と基本の型の配置がその設定のものと同じときだけ。
  表は `tools/conformance/gen_c_builtin_triples.py` が clang 18.1.8 から作る(`src/orionparser/languages/c/builtin_triples.py`。実行時に clang は不要)。
  `arm-none-eabi`、`arm-linux-androideabi`、`*-apple-*`、`*-w64-mingw32` などは TargetMismatch になった。
- **glibc / musl の違い**: `__NO_MATH_ERRNO__` だけが違う三つ組(`x86_64-linux-gnu`、`aarch64-linux-gnu`、`arm-linux-gnueabi`、`arm-linux-musleabihf` など)は、
  その差分を当てて GNU・厳密とも clang と差 0 にした(以前は 1 個違っていた)。
- **`__has_*` の表の欠け(誤拒否の修正)**: 厳密モードで `#if __has_builtin(acosf)` などを clang は受理し、以前の Orion は拒否していた。
  原因は、表の候補を clang の実行ファイルの文字列だけから集めていたこと(Windows 版では多くの名前が別の文字列の末尾にまとめられて見つからない)。
  候補に LLVM 18.1.8 の定義ファイルなどを足して作り直した(builtin 1240 → 1446 など。既存の名前の値の変化は 0 個)。乱数の名前での比較は 13 種類 × 3 ターゲットで不一致 0。
- `--target` のヘルプは同梱の一覧から作る(`builtin:arm-hf` も出る)。
- 残る差: `__has_*` の表は `-std=c17` の答えだけ(c89 / c99 / c2x / gnu の版の厳密モードでは `__has_feature` 14 個、`__is_identifier` 2〜11 個などが違う)。

## 5. 独立検証(Checker 4。opus、固定した worktree `0492e31a`、専用の材料の写し)

**判定は FAIL。** 報告の原文は `docs/handoff/2026-12-23-checker4-report.md`、生成物は別ブランチ `cloud/material-ck4` にあります。要点:

- **再実測(Part 1)は司令塔の測定と同じ**: 攻撃 6 組、三つ組の行列、`check_c_cases` / `check_c_pedantic` / `check_c_target_builtins`、`tgt.py`、
  再測定 62,876 判定(退行 0・改善 0・clang の違い 0)、2 つの生成器の `--check`。
- **新しい攻撃 9,377 本**(K&R の宣言の並び kd 1,096、プロトタイプと K&R kr 1,375、呼び出し kc 936、暗黙の int ii 2,215、未宣言の名前 tp 2,515、
  ベクトル ve 1,240、ターゲット tg 1,208。ほかに三つ組 1,574 個、`__has_*` の名前 約 25,000 個、入口とキャッシュ 504 行、コーパス)。
  一致は大きく増えた(x86-64 GNU、直す前 → 後: kd 609 → 1007、kr 1323 → 1374、kc 736 → 916、ve 913 → 1049)。
- **FAIL の理由 1(段階 2 による退行)**: 以前は clang と一致し、今は位置・文言が違うものが 65 本(kd 11、ii 46、tp 8)。どれも両方が拒否する入力。
  最小例は `static x : 3;`、`typedef int f(a) int a; { return 0; }` など 7 形。文言だけの退行が別に 31 件。
- **FAIL の理由 2(実装済みと書いた規則の中の不一致。以前から)**: Z1(未宣言の名前の順)5 形、Z2(K&R の引数の宣言の順)4 形、
  Z3(`static x 5;` を「知らない型名」でなく暗黙の int と報告。278 本)、Z4(右辺値のベクトルの成分の誤拒否。GNU 42・厳密 33 本)、
  Z5(`int f();` を挟んだ形の誤拒否 1 形)、`__has_warning` の名前 8 個、`arm64-…` の綴りで `_Atomic` の整列を 32 ビット ARM と扱う。
- **以前からある重い問題(段階 2 の範囲外)**:
  - **D1**: 厳密モードで `関数ポインタ == (void *)0` を拒否する。コーパスで clang が受理する 93 本中 9 本(minizip `ioapi.c`、Lua の 8 本)が落ちる。
  - **D2**: `if (1) int x;` など、文の本体としての宣言を clang 18 は受理し、Orion は拒否する。
  - **D3**: 解析が終わらずメモリを使い続ける入力がある(`int a[sizeof((int[4]){ [1 ... 2] = 1 })];` など。1 本で 2.2 GB まで確認)。
- **文言まで比べた結果**: 位置が同じで文言が違うものは、既存の `c_pedantic` で GNU 508 / 厳密 1,194 件、新しい変種で 1,537 / 2,503 件。
  大半は言い回しの違いだが、`check_c_pedantic` は文言を比べないので「正しい場所の別の誤り」は差 0 のまま通る。
- コーパス(297 本)の GNU モードの誤拒否は 3 ターゲットとも 0。三つ組は 1,574 個中、組込みが立った 550 個のうち 547 個でマクロの差 0(残り 3 個は構成名だけの例外)。

### 差し戻し(作業中)

| Maker | 担当 | ブランチ |
|---|---|---|
| Zc | 構文側: 段階 2 の退行 65 本と文言の退行、Z1・Z2・Z3・Z5 の不一致 | `cloud/maker-zc` |
| Zd | D1(関数ポインタと null の比較)、D2(文の本体としての宣言)、D3(終わらない入力)、Z4(右辺値のベクトルの成分) | `cloud/maker-zd` |
| Ze | `__has_warning` の名前、`arm64` などの綴りと環境変数の直接参照、名前で指定した組込みと未知の構成の三つ組 | `cloud/maker-ze` |

3 人とも、位置だけでなく文言も比べること、`tests/graph` 全部と `tests/languages/c` を流すことを受け入れ基準にしています。

### 差し戻しの結果(Maker の自己申告。司令塔はまだ測り直していない)

3 人とも完了し、ブランチを push しました: `cloud/maker-zc`(`3b5fbc09`)、`cloud/maker-zd`(`325b7e10`)、`cloud/maker-ze`(`e7ccd7c3`)。
どれも「Checker 4 の 7 集合で、以前一致して今は不一致のものは 0 本」「落ちたテストは既知のものだけ」という申告です。

| Maker | 主な結果(変更前 → 変更後、x86-64、GNU / 厳密) | 残したもの |
|---|---|---|
| Zc(仕様 §12.22.16) | kd 1007 / 1010 → 1096 / 1094、ii 1809 / 1854 → 2142 / 2152、tp 2282 / 2196 → 2409 / 2343、kc 916 / 923 → 931 / 932。Checker 4 の退行の例 32 個は 3 ターゲット × 2 モードで位置も文言も一致。`check_c_pedantic` は 6,776 本で差 0 | `if (1) static x y;`(Zd の文法と合わせて直る見込み)、不完全な型の検査、配列の境界と属性の引数の式の誤りの順、K&R の宣言の間の `#pragma`、`f((void)0)` の 1 例。自作の変種で 1 本悪化(`_Alignas(__builtin_offsetof(…)) int a = …;`) |
| Zd(仕様 §12.22.17) | 厳密モードのコーパス 84 → 93 / 93(`関数ポインタ == (void *)0`)。制御文の本体の宣言 2,785 本は 1114 / 1218 → 2785 / 2785。60 秒を超えるファイル 5 / 19 → 0。ve 1049 / 1048 → 1127 / 1118。`check_c_pedantic` は 6,550 本で差 0 | `_BitInt`、列挙型のベクトル、引数の `mode` 属性の `sizeof`、番号で結んだ asm の右辺値、レジスタ名の報告の順など 7 形 |
| Ze(仕様 §12.22.18) | 厳密モードの `__has_warning` の差 8 → 0(1,031 個、3 ターゲット)。構成を読む所を `targets.target_arch()` 1 つにした(10 か所)。`arm64-linux-gnu` の食い違い 4 本 → 0、`linux-arm64-gnu` の tg 941 → 1025、`ORION_C_TARGET=builtin:arm` だけの指定の tg 986 → 1000 | GNU モードの `__has_warning`(仕様 §3.1 の決定どおり未定義)。判断待ちの 2 点は動作を変えていない |

統合: Zc と Zd は 6 ファイルで競合します(`pipeline.py` 8 か所、`declarations.py` 3、`c_builder.py`・`c_decls.py`・`c_types.py`・仕様書が各 1)。
同じ領域(型指定子の無い宣言子の報告の順、制御文の本体の宣言)を別々の方法で直しているので、統合担当の Maker Zi(opus、worktree `/home/user/wt/zi`、
ブランチ `cloud/maker-zi`、材料 `/home/user/a9zi`)に、両方の規則を生かす形で統合させています。受け入れ基準は「3 人のどれかの最終版で一致していたファイルは
統合後も一致」「3 人のテストと変種が全部通る」「表の検査が基準どおり」です。`GRAPH_SCHEMA_VERSION` は 23 にします。

Maker の作業で分かった道具の注意: Zd と Ze が自分の測定を `pkill -f`(名前の一致)で止めています。エージェントには PID で止めさせること。

### 統合(Maker Zi)と Zf の結果(Maker の自己申告。司令塔の測り直しは §3)

- **Zi**(`cloud/maker-zi`、`28fdb7cc`。仕様 §12.22.19): 競合 6 ファイル・15 か所を、両方の規則を残す形で解消。7 集合 × 3 ターゲット × 2 モードで
  「3 人のどれかの最終版で一致していて統合後に外れたもの」は 0 本。統合で見つけて直した順の規則が 6 種類(`for` の宣言の誤りは文を読み終えてから、
  `do` の本体の宣言の順、条件の未宣言の名前が本体の宣言子より先、など)。Zc の回避策 `implicit_body` は不要になり削除。
  集合の外の自作の変種で「1 人の版では合い、統合後は合わない」形が 6 つ残り、§12.22.19 の「残る差」に記載
  (例: `_Alignas(1) int a = vf();`、`for (_Alignas(16) int x(int, int)->y;;)`)。テスト `tests/graph/test_c_audit9_zi.py`(439 例 × 3 ターゲット)。
- **Zf**(`cloud/maker-zf`、`a9121e6d`): 生成器の `KEPT` の表と `targets.triple_entry` の分岐を削除。1,574 個の三つ組の表で、変更前後に違うのは
  `arm` / `aarch64` / `x86_64` の 3 行だけ(どれも TargetMismatch)。既存のテスト 5 ファイルの構成名だけの三つ組を正式な三つ組に書き換え(期待値は変更なし)、
  例外そのものを確かめていた `test_c_audit9_zb.py` の 1 テストを削除、1 テストの期待を「拒否」に変更。
  **副作用**: `ORION_C_TARGET=builtin:arm` + `ORION_CLANG_TARGET=arm` も TargetMismatch になりました(以前は通った)。ARM の名前指定は三つ組のマクロまで
  見る規則のためで、`builtin:aarch64` + `aarch64`、`builtin:x86_64` + `x86_64` は以前どおり通ります(§6 の 3 と同じ非対称)。

### 独立検証 2 回目(Checker 5。opus、固定した worktree `62290dfb`、専用の材料の写し)

判定は **FAIL**。報告の原文は `docs/handoff/2026-12-24-checker5-report.md`、生成物は `cloud/material-ck5` にあります。要点だけ写します(数値は Checker 5 の測定)。

- **再実測は全部再現**: `check_c_pedantic` 7,587 本・15,174 回で差 0、再測定は退行 0・改善 12、Checker 3 の攻撃は同じ、コーパス 297 本は誤拒否 0、
  Checker 4 の 7 集合は司令塔の値(§3)と同じで退行 0。Checker 4 の指摘は、仕様の「残る差」に書いたものと `f((void)0)` の 1 形を除いて直っている。
- **FAIL の理由 1: 今回の変更が作った誤拒否 2 種類**(以前の 3 コミットは受理)。
  GNU モードの `typedef int T; [[deprecated]] typedef int T;`(`an attribute list cannot appear here`)と、
  厳密モードの `%p`(`#pragma clang diagnostic ignored "-Wpedantic"` の後、または標準と型の違う `printf` / `snprintf` を自分で宣言したとき)。
- **FAIL の理由 2: 位置の退行 216 本**(新しい変種 約 21,600 本 × 3 ターゲットのうち、重複なし)。誤拒否 71 本、両方が拒否して位置が違うもの 145 本
  (うち 70 本は以前のコミットが文言まで clang と同じ)。形が広いのは、厳密モードで後ろにプロトタイプ無しの宣言があると最初の未宣言の名前が報告されなくなる件
  (`int b = u; int c[-1]; int g();`)。
- **FAIL の理由 3: 実装済みと書いた規則の中の不一致**: §12.22.16 の R1(`static extern x y;`)、R2(足りないトークンより型の誤りが先)、
  R3(暗黙の int と記憶域クラスの順、型 → 属性 → 再宣言の順)、§12.22.19 の `typedef requires a name` の位置。
- **良かった点**: 終わらない入力 0。空ポインタの比較・制御文の本体の宣言・ベクトルの定数式は新しい攻撃でも誤拒否 0。コーパスの書き換え 950 本でも誤拒否 0。
  三つ組 78 個 × 5 通りで入口の食い違い 0、キャッシュの取り違え 0。
- **以前からの問題**(範囲外): `aligned` の引数が数値の直書きでないと型の大きさが不明になる誤拒否(実コードにある書き方)、
  寛容な解析が壊れた入力で内部エラーになる(約 65 判定)、誤受理 10 形ほど、未定義ラベルの報告の順。

### 2 回目の差し戻し(作業中)

- **Maker Zg**(opus、worktree `/home/user/wt/zg`、ブランチ `cloud/maker-zg`、材料 `/home/user/a9zg`): 宣言の誤りの順と構文側。
  `[[ ]]` の誤拒否、R1・R2・R3、`typedef requires a name` の位置、配列の大きさの未宣言の名前と属性・不完全型の順、
  プロトタイプ無しの宣言が前の誤りを隠す件、K&R・ラベル・`goto` の順、壊れた入力の退行 43 判定。
- **Maker Zh**(opus、worktree `/home/user/wt/zh`、ブランチ `cloud/maker-zh`、材料 `/home/user/a9zh`): 検査側。
  `%p` の誤拒否(`-Wformat-pedantic` を `-Wpedantic` の一部として扱う、標準と違う宣言は対象外)、asm の被演算子の順、
  以前からの `aligned` の引数の誤拒否。
- どちらも出発点は `cloud/audit9-stage2` の先頭。受け入れ基準は「`62290dfb` で一致していて後で不一致になるファイルが、Checker 4 の 7 集合と
  Checker 5 の 14 集合で 0 本」「Checker 5 の退行の最小例(`gen/reg5.txt` `p_att.txt` `p_fmt.txt`)が一致」「表の検査とテストが基準どおり」。

### 2 回目の差し戻しの結果(Maker の自己申告。司令塔はまだ測り直していない)

- **Zh**(`cloud/maker-zh`、`e59884ba`、17 コミット。仕様 §12.22.21。`GRAPH_SCHEMA_VERSION` 25): 基準 A〜F を満たしたという申告。
  - `%p`: `-Wformat-pedantic` を `-Wpedantic` のグループに入れた。対象は、最初の宣言の型が組込みと両立する `printf` / `scanf` の仲間だけ。
    `gnu_printf` の属性は clang と同じく捨てる。書式の文字列は `const char *const`、`&"…"[n]`、`format_arg`、定数条件の `?:` をたどる。
  - asm: 検査をパーサからグラフの段へ移し、clang の順(出力 → 入力 → 破壊リスト → テンプレート → 結ばれた組 → 名前)にした。`%{` `%}` を受理。
  - 以前からの誤拒否: `aligned` / `vector_size` の引数を整数定数式として評価、`__extension__`・`_Generic`・`__builtin_choose_expr` の中の文字列での初期化、
    `__extension__` を付けた宣言・関数定義の中の拡張、`typedef _Float16;`、`ms_struct` の配置、600 項のベクトルの和。
  - 21 集合 × 3 ターゲット × 2 モードで、`62290dfb` からの位置の退行 0、文言だけの退行 0、新しい誤拒否 0、時間切れ 0。
    一致が増えた集合(x86-64、GNU / 厳密): as 1365→1441 / 1362→1438、ty 1806→1846、tys 1788→1824 / 1801→1834、tp 2412→2434 / 2357→2377、
    ve 1136→1165 / 1127→1156、pg 797→798 / 765→773、im +2 / +2。型の配置は 4 つの三つ組とも全部一致(x86-64 598→608 / 608)。
  - `check_c_cases` 172 / 46、`check_c_pedantic` 7,992 本・15,984 回で差 0、`check_c_target_builtins` 差 0、Checker 3 の攻撃は同じ、再測定は退行 0・改善 12、
    コーパス 297 本で誤拒否 0。テスト `tests/graph/test_c_audit9_zh.py`(1,118 例 + ターゲット別 84 例)、`w9zh_*.c` 405 本。
  - 直せなかった例: 属性の引数の中のタグ定義(`aligned(sizeof(struct q { int a; }))`。誤拒否 2 形、以前から)、破壊リストとの衝突(8 形)、
    x86-64 の被演算子の大きさ(5 形)、閉じない asm の順、`#pragma` で上げた `-Wformat` の一部、`struct s { __extension__ _Static_assert(…); };` の受理。
  - 注意: 集合の測定は最終より前のコード(`c474ba28` 以後)を含む。その後の `src` の変更 3 つ(`ms_struct` の `va_list`、ラベル付きの `asm goto`、
    `#pragma … error` の `-Wformat`)に当たる集合(配置と pg)は測り直したという申告。
  - Zg との重なり: `pipeline.py`、`c_builder.py`、`c_checks.py`、`c_decls.py`、`model.py`、仕様の 6 ファイルで競合する(Zh が Zg の途中の版 `e3c1a7e9` と試した結果)。
- **Zg**: 作業中。

## 6. ユーザの判断が要ること

1. **`feat/c-property-graph` への統合。** Checker の合格が出てから、了承をお願いします(今は 2 回目の FAIL で、差し戻し中です)。
2. **構成名だけの三つ組**(`ORION_CLANG_TARGET=arm` / `aarch64` / `x86_64`)。clang のマクロは組込みの設定と 13〜15 個違いますが、既存のテスト
   (`test_c_audit9_l`、`test_c_audit8_h`、`test_c_audit7_constants`)が使っているので、今は例外として以前どおり組込みで受けています。
   規則どおり TargetMismatch にする(テストは正式な三つ組に書き換える)か、例外のまま残すか。
   → **決定(ユーザ、2026-12-24): 規則どおり TargetMismatch にする。** Maker Zf(worktree `/home/user/wt/zf`、ブランチ `cloud/maker-zf`)が実装中。
3. **名前で指定した組込みの意味が、構成で違う**(以前から)。ARM は三つ組のマクロまで見る、x86-64 / AArch64 は構成しか見ない。
4. **置き場所にある利用者の設定は、三つ組の OS と libc を見ない**(以前から)。x86-64 Linux の GCC の設定があると、`x86_64-apple-darwin` でも
   `x86_64-linux-musl` でも黙ってそれを使います。
5. **`-std=c17` 以外の厳密モードの `__has_*`** を合わせるか(版ごとの差分を表に持たせれば直せる、という Maker Zb の見立て)。
6. **位置だけの比較の限界。** `check_c_pedantic` と変種の比較は (行, 桁) だけを見るので、同じ位置で別の誤りを出しても差になりません。
   文言まで比べる検査に広げるかどうか(今回の退行の 1 件はこれで見逃されていました)。
7. **合格の条件。** Checker は毎回新しい変種を作り、「以前は位置が一致していて今は違う」ものが 1 本でもあれば FAIL にしています
   (以前の一致が偶然のものも数える。Checker 5 の 216 本のうち、以前の文言まで clang と同じだったのは 141 本)。誤りの順を合わせる規則を増やすたびに、
   新しい変種で別の順の違いが見つかる形が 2 回続きました。今の条件のまま合格まで差し戻しを続けるか、条件を
   「誤拒否 0、決めた集合の中の退行 0、残りは一覧にして数値で報告」に変えるか。
   → **決定(ユーザ、2026-12-24): 条件は変えない。** 誤りの位置の不一致を諦めない。今の条件のまま差し戻しを続ける。
8. **以前からの問題のうち、今回直すもの。** `aligned` の引数の誤拒否は 2 回目の差し戻しに入れました。寛容な解析の内部エラーと誤受理 10 形は
   入れていません(監査10回目の対象にする想定)。
9. 段階 1 から残っているもの: PC にしか無いファイル(テスト 176 件分、再測定 3 組分、`check_c_graph` の 2 コーパス分)、Windows 専用のテスト 9 件の扱い、
   「完成」の条件。

## 7. 次にやること

1. **Maker Zg / Zh** の報告を待ち、司令塔が統合して固定したコミットで測り直す(表の検査、再測定、攻撃 = `tools/cloud/attacks.sh`、テスト全体)。
   競合が大きければ統合担当の Maker に任せる。
2. **Checker 6**(opus、新しい worktree と材料の写し)で検証。FAIL なら差し戻し、PASS なら次へ。
3. ユーザの了承を得て `cloud/audit9-stage2` を `feat/c-property-graph` へ統合。
4. 監査10回目(新しい独立監査役。対象は統合後のコミット)。

## 8. クラウドでの進め方の覚え書き

- マシンが再起動されると Docker デーモンとコンテナが止まります。`tools/cloud/setup.sh llvm gnu python target` で元に戻ります(確認済み)。
- Maker / Checker ごとに worktree と材料の写しを作ります(材料の道具は worktree の場所を直に書いているため):
  `git worktree add -b <ブランチ> /home/user/wt/<名前> <出発点>`(Checker は `--detach <コミット>`)、`(cd /home/user/wt/<名前> && tools/cloud/setup.sh python)`、
  `ORION_MATERIAL=/home/user/a9<名前> ORION_TEST_TREE=/home/user/wt/<名前> tools/cloud/setup.sh material`。
- 司令塔の測定は、固定したコミットの detached worktree で行い、材料(`/home/user/a9`)は `fix_material_paths.py --remap` でその worktree に向けます。
  Maker が作業中の worktree は測らない(§3 の誤りの原因)。
- 所要時間の目安(4 コア): 表の検査 30〜60 分、テスト全体 70〜100 分、再測定 40〜70 分(初回は clang の結果のキャッシュが無いので長い)。
  Maker や Checker と並行すると 1.5〜2 倍かかります。
- Maker には、変更に関わるテストファイルだけでなく `tests/graph` 全部と `tests/languages/c` を流させること(今回、流す一覧に無いファイルの退行を 2 件見逃しました)。
