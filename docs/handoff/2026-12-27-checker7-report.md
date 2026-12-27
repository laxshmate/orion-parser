# Checker 7 の報告(原文。見出しだけ 1 段下げた)

対象: `cloud/audit9-stage2` の `f02b674e`(コードは `efcee359`)。2026-12-27。

## Checker 7 の報告(対象 `f02b674e`、コードは `efcee359`。`/home/user/wt/ck7`、clang 18.1.8)

### 1. 判定: **FAIL**

再実測は申告どおりでした。Checker 6 の指摘も、「残る差」に書いて残した 1 形を除いて直っています。しかし新しい攻撃で、条件 (ii)(iii)(iv) を外れました。**Zk の直し自体が、GNU モードでも起きる誤拒否を新しく 3 系統作っています。**

| 条件 | 結果 |
|---|---|
| (i) 再実測が申告どおり | 満たす |
| (ii) `62290dfb` に対する退行 0 | **外れ**。新しい 8 集合(10,600 本)で、3 ターゲットとも GNU 474・厳密 568、計 1,042 判定 |
| (iii) 今回の変更が作った誤拒否 0 | **外れ**。上のうち 802 判定(GNU 364・厳密 438)。685 判定は `eb8f8583` では受理していた(Zk が作った) |
| (iv) 規則の中で「残る差」に無い不一致 0 | **外れ**(§5.3) |
| (v) 通常の解析の内部エラー 0 | 満たす(0)。ただし 60 秒で終わらない入力が見つかった(以前から。§6) |

na と nb は、最初の手書きの例で誤拒否を見つけた後、その周辺を狙って作りました。件数は全体の傾向を表しません。

### 2. 再実測

#### 2.1 Checker 6 の 15 集合・Checker 5 の 14 集合

**全集合・3 ターゲット・両モードで、退行 0、新しい誤拒否 0、内部エラー 0、時間切れ 0、`eb8f8583` に対する退行 0。**
数字は位置の一致で、GNU / 厳密。

| 集合 | 本数 | x86-64 | ARM(musleabi) | AArch64 | 誤拒否の残り(以前から) |
|---|---|---|---|---|---|
| oa | 2200 | 2132 / 2133 | 2132 / 2133 | 2132 / 2133 | 0 / 0 |
| ob | 900 | 852 / 848 | 852 / 848 | 852 / 848 | 0 / 0 |
| oc | 1500 | 1348 / 1353 | 1349 / 1354 | 1348 / 1353 | 0 / 0 |
| ou | 8000 | 7816 / 7821 | 7815 / 7821 | 7816 / 7821 | 0 / 0 |
| ov | 1500 | 1466 / 1469 | 1466 / 1469 | 1466 / 1469 | 0 / 0 |
| al | 1500 | 1490 / 1499 | 1484 / 1493 | 1490 / 1499 | 1 / 1 |
| pl | 1500 | 1286 / 1374 | 1286 / 1374 | 1286 / 1374 | 12 / 0 |
| af | 1300 | 1284 / 1272 | 1276 / 1265 | 1284 / 1272 | 1 / 1 |
| ax | 716 | 688 / 680 | 691 / 683 | 691 / 683 | 19 / 19 |
| fm | 2200 | 2136 / 2131 | 2126 / 2131 | 2123 / 2129 | 2 / 21 |
| fv | 900 | 900 / 900 | 900 / 900 | 900 / 900 | 0 / 0 |
| as2 | 1700 | 1679 / 1679 | 1678 / 1679 | 1672 / 1673 | 0 / 0 |
| st | 1700 | 1648 / 1646 | 1648 / 1646 | 1648 / 1646 | 0 / 0 |
| kr6 | 1500 | 1493 / 1493 | 1493 / 1493 | 1493 / 1493 | 0 / 0 |
| vb | 1200 | 1192 / 1184 | 1192 / 1184 | 1192 / 1184 | 0 / 0 |
| **Checker 6 計** | **28,316** | **27,410 / 27,482** | – | – | 35 / 42 |
| im | 1300 | 1248 / 1259 | 1245 / 1256 | 1248 / 1259 | 0 / 0 |
| od | 2000 | 1970 / 1969 | 1970 / 1970 | 1970 / 1969 | 0 / 0 |
| ty | 2000 | 1896 / 1969 | 同じ | 同じ | 0 / 0 |
| tys | 1977 | 1874 / 1874 | 同じ | 同じ | 0 / 0 |
| kn | 1500 | 1498 / 1498 | 同じ | 同じ | 0 / 0 |
| ct、ctb | 各 1500 | 1500 / 1500 | 同じ | 同じ | 0 / 0 |
| sc | 1300 | 1297 / 1298 | 同じ | 同じ | 0 / 0 |
| pt | 2400 | 2389 / 2388 | 同じ | 同じ | 0 / 0 |
| vk | 1300 | 1294 / 1277 | 1292 / 1277 | 1294 / 1277 | 0 / 0 |
| as | 1600 | 1590 / 1589 | 1585 / 1584 | 1586 / 1585 | 0 / 0 |
| vg | 900 | 897 / 898 | 同じ | 同じ | 0 / 0 |
| sh | 1507 | 1495 / 1499 | 同じ | 同じ | 0 / 0 |
| pg | 798 | 798 / 792 | 同じ | 同じ | 0 / 1 |
| **Checker 5 計** | **21,582** | **21,246 / 21,310** | – | – | 0 / 1 |

- 仕様の表との違いは oa +1、ou +19 / +10、ov +2 / +2 です。どれも良い方向でした。
- clang の値は Checker 5・6 の記録を使い、25 本に 1 本を流し直しました(10,346 判定、違い 0)。
- ou・ax・ctb の ARM と AArch64 は以前の記録が無いので、clang から全部流しました。

#### 2.2 表の検査

| 項目 | 結果 |
|---|---|
| `check_c_pedantic` | 10,341 本・20,682 回、差 0 |
| `check_c_variants --cases` | 24 本、差 0 |
| `check_c_variants` zlib(`--pairs none --max-flips 4`) | 15 本・75 構成、差 0(一致 63、clang も同じ位置で拒否 12) |
| `check_c_variants` の全構成・組み合わせ | **終わっていない**。`adler32.c` の 40 構成だけで止め、上の幅を絞った形に切り替えた |
| `check_c_variants` vscode-triview-samples | **測っていない**(材料の manifest に元ファイルが 0 本) |

### 3. Checker 6 の指摘(1 件ずつ)

最小例 73 行 = 146 判定(`gen/ck6.txt`)を 3 ターゲットで流し、どれも 144 が一致しました。外れの 2 判定は下の「残した 1 形」です。

| 指摘 | 結果 |
|---|---|
| 誤拒否: 列挙型の名前を属性の引数に | 最小例は直った。**同名の typedef があると残る**(§5.1 の E) |
| 誤拒否: `__alignof__(g)`、`_Alignof(int[])`、柔軟配列 | 直った |
| 誤拒否: `__extension__` と複合リテラル | 直った |
| 誤拒否: 警告の群を切った後の属性の引数、`error "-Wpedantic"` | 直った |
| 関数型の整列(`vector_size(__alignof__(vf) * 2)`) | 直った |
| 位置の退行の表(§4 の全行) | 直った |
| 規則の中の不一致: G2-1、J2、J5、仮引数の `5`、asm、`__extension__` の範囲 | 直った(6 種類) |
| 規則の中の不一致: `aligned(*x), aligned(08)` + 構文の誤り | 直っていない(下) |
| 内部エラー(`__typeof__(y.m) x = { [0] = 1 };` ほか) | 直った。似た形を手書きの約 40 例と集合 nc で試して 0 |
| `switch` の `default` の重なり | 直った |

- Checker 6 の `r1`〜`r19` も 3 ターゲットで流し、`62290dfb` に対する退行は 0 でした。
- **残した 1 形の記述は正しい**です。仕様 §12.22.23 の「残る差」に `*x` → `08` と書かれ、実測も clang 1:37 `*x`、Orion 1:51 `08` でした。

### 4. 新しい攻撃

自分で生成した 8 集合・10,600 本(`scr/g7.py`、種 7701)と、手書き約 560 行です。
生成した集合の退行と新しい誤拒否の件数は、**3 ターゲットとも集合ごとに同じ**でした。「退行」は `62290dfb` で一致していて今は不一致のものです。

| 集合(GNU / 厳密) | 本数 | 一致 | 退行 | うち新しい誤拒否 | `eb8f8583` で一致していたもの |
|---|---|---|---|---|---|
| na(`)` で終わる指定子 + 属性) | 1500 | 1076 / 1089 | **394 / 377** | **359 / 319** | 394 / 377 |
| nb(属性の引数のタグ・同名 typedef・pragma) | 1100 | 1005 / 853 | **4 / 118** | **3 / 117** | 59 / 51 |
| nc(`typeof` × 初期化子) | 1100 | 998 / 1002 | 0 / 0 | 0 / 0 | 0 / 0 |
| nd(K4 の段の誤り 2 つ) | 1800 | 1695 / 1695 | 7 / 8 | 0 / 0 | 4 / 5 |
| ne(型名の中の属性、K5) | 1300 | 1035 / 1031 | **44 / 46** | 2 / 2 | 44 / 45 |
| nf(仮引数・K&R + 構文の誤り、K6) | 1200 | 1037 / 1037 | 5 / 6 | 0 / 0 | 5 / 6 |
| ng(メンバ、K7) | 1200 | 1090 / 1085 | 13 / 12 | 0 / 0 | 5 / 5 |
| nh(`[[`・マクロ・ラベル・switch・asm) | 1400 | 1294 / 1309 | 7 / 1 | 0 / 0 | 0 / 1 |
| **計** | **10,600** | **9,230 / 9,101** | **474 / 568** | **364 / 438** | 511 / 490 |

- 内部エラーは 0 です。
- 時間切れは nc と nh に 1 / 1 ずつあります(§6。`62290dfb` でも同じ)。

### 5. FAIL の理由(最小例)

`gen/fail.txt` に集めました。x86-64・ARM・AArch64 で同じ結果です(`regparm` の文言だけがターゲットで違います)。

#### 5.1 今回の変更が作った誤拒否(clang は受理)

| | 最小例 | モード | Orion | `62290dfb` | `eb8f8583` |
|---|---|---|---|---|---|
| **A** | `int k = sizeof(__typeof__(int) __attribute__((unused)));` | 両方 | 1:32 `expected ')'` | OK | OK |
| A | `int f(int *p) { return *(__typeof__(*p) __attribute__((may_alias)) *)p; }`(実際のコードで使われる形) | 両方 | `expected ')'` | OK | OK |
| A | `sizeof(_Atomic(int) __attribute__((unused)))`。キャスト・`_Generic`・`va_arg`・`_Alignas( )`・`_Atomic( )`・`__typeof__( )` の中でも | 両方 | `expected ')'` | OK | OK |
| A | `int x __attribute__((aligned(_Alignof(_Atomic(long) __attribute__((unused))))));` | 厳密 | `'_Alignof' applied to an expression` | OK | OK |
| **B** | `int f(__typeof__(int) __attribute__((unused)) (x));`(`(*cb)(int)`、`[2]`、`(void)` でも) | 両方 | 1:47 `expected ')'` | OK | OK |
| **C** | `struct s { __typeof__(int) __attribute__((packed)) : 2; int b; };` | 両方 | `expected ';' at end of declaration list` | OK | OK |
| **D** | `enum t { A }; int f(struct t { int a; } *x, struct t *y);` | 両方 | `use of 't' with tag type that does not match…` | OK | OK |
| D | `struct t { int b; }; int f(x, y) enum t { A } x; enum t y; { return y; }` | 両方 | 同じ | OK | OK |
| **E** | **`typedef enum e { A = 8 } e; int x __attribute__((aligned(sizeof(enum e))));`**(よくある書き方。`alloc_size` `vector_size` `nonnull` `alloc_align` でも) | 厳密 | 1:70 `forward reference to an 'enum' type` | OK | 拒否(Checker 6 の指摘の直し残り) |
| **F** | `enum b { B = 8 }; int x __attribute__((aligned(_Generic("struct b", char *: 8))));` | 両方 | 1:58 タグの不一致(**文字列の中身**をタグと読む) | 拒否(1:69) | OK |

原因の見当(コードを読んだだけで、直して確かめてはいません):
- **A**: `pipeline.py` の `type_name_chunk_read` が、`)` で終われば配列か引数の並びと決めている。`__typeof__( )` `_Atomic( )` の `)` を区別しない。
- **B**: 同じ `pipeline.py` の、`previous == ")"` を足した条件(`attributes_end_declarator` を呼ぶ所)。
- **C**: 同じく `token.type == ":"` で `previous` が `)` の条件。
- **D**: `c_decls.py` の `wrong_tags`。プロトタイプの中で定義されたタグを知らない。
- **E と F**: `c_attributes.py` の、元のテキストを正規表現で探す所。E は `if tag not in names` が、typedef と同じ名前のタグを外す。

#### 5.2 位置の退行と誤受理

どれも `62290dfb` は clang と一致していました。最後の列は `eb8f8583` でも一致していたかどうかです。

| 最小例 | モード | clang | Orion | `eb8f8583` |
|---|---|---|---|---|
| `_Atomic(int (* __attribute__((regparm(9))))(void)) k;`(`deprecated(1)`、`regparm()` でも) | 両方 | 1:31 `regparm` | **受理** | 一致 |
| `int f(int a[_Alignof(int (* __attribute__((aligned(u))))(void))]);` | 両方 | 1:52 `u` | **受理** | 一致 |
| `int (*x)(void, int) __attribute__((regparm(9)));` | 両方 | 1:14 `void` | 1:36 `regparm` | 一致 |
| `struct s { int m; }; int f(__attribute__((aligned(u))) enum s x);` | 両方 | 1:51 `u` | 1:56 タグの不一致 | 一致 |
| `int f(__attribute__((aligned(u))) _Alignas(int(void)) int x);` | 厳密 | 1:30 `u` | 1:44 | 一致 |
| `_Alignas(int (int, void) __attribute__((aligned(8)))) int k;` | 両方 | 1:24 `void` | GNU 1:26、厳密 1:10 | 一致 |
| `int f((*x) __attribute__((unused)) [2]);` | 両方 | 1:9 型指定子が無い | 1:36 | 一致 |
| `struct z { int (*f)(const * = 1); };` | 両方 | 1:29 | 1:32 | 一致 |
| `_Alignas(int * __attribute__((regparm(9))) [-1]) int k;` | 両方 | 1:31 | 1:45 | 不一致 |
| `int y; void x[], __attribute__((aligned(y.m))) z;` | 両方 | 1:14 | 1:42 | 不一致 |
| `struct z { int m(void) : 2; int *x : 1; };`、`struct z { int m(void) : 3.5; };` | 両方 | 1:16 `m` の型 | 後ろの誤り | 不一致 |
| `struct z { int a : (1 = 1), __attribute__((aligned(sizeof(struct q)))) : 4; };` | 両方 | 1:23 | 1:52 | 不一致 |
| `int f(enum { Q = 1 / 0 } x[2][] __attribute__((aligned(sizeof(struct q)))));` | 両方 | 1:18 | 1:56 | 不一致 |
| `[[deprecated]] int; [[deprecated int y;` | GNU | 1:1 | 1:33 | 不一致 |

#### 5.3 実装済みと書く規則の中の不一致(「残る差」に無い。`62290dfb` でも不一致)

| 規則 | 最小例 | clang | Orion |
|---|---|---|---|
| K4-1(書かれた順) | `struct s { int m; }; __attribute__((aligned(u))) enum s x;`(メンバでも) | 1:45 `u` | 1:50 タグの不一致 |
| K4-1(仮引数) | `int f(enum { Q = 1 / 0 } x __attribute__((aligned(u))));` | 1:18 タグの本体 | 1:51 `u` |
| K3(`typeof` の式を調べる) | `struct s { int w : 3; } sv; __typeof__(sv.w) x;`、`__typeof__(__real__ sv) x;`、`__typeof__(int[1 / 0]) x;` | 拒否 | 受理 |
| K5(型名の中の属性) | `int k = sizeof(int (* __attribute__((aligned(u))))(void));`(`regparm(9)`、`deprecated(1)` でも) | 拒否 | 受理 |
| K7(幅の式と宣言子) | `int y; struct z { int m[y.m] : y.m; };` | 1:26 大きさの式 | 1:33 幅の式(`eb8f8583` は一致) |
| K10(asm のメモリ入力) | `extern int g[]; void h(void) { __asm__("" : : "im"(g)); }`(`"mi"` でも。`"m"` `"rm"` は一致) | 不完全型 | 受理 |

仕様で直すべき記述は次のとおりです。
- §12.22.23 の「新しい誤拒否 0」「合わないもの 0」は、挙げた組の中だけの値です。
- K1 の「定義済みの列挙型の名前は前方参照ではない」は、同名の typedef があると成り立ちません。
- K5 の「配列か引数の並びで終わる型名の後に属性は書けず」は仕様としては正しく、実装が広すぎます。

### 6. 範囲外の所見(以前から。FAIL の理由には入れていない)

1. **60 秒で終わらない入力**(両モード。`62290dfb` と `202a865` でも同じ)。clang は全部拒否する。
   - `int x[][0] = { 1 };`、`struct e {}; struct e x[] = { 1 };`、`typedef int A[0]; A x[] = { 1, 2 };`、`int x[][-1] = { u };`
   - 要素の大きさが 0 か負の、長さの無い配列に、波括弧の無い初期化子があるときに起きる。`{ {}, {} }` は正常に受理する。
   - 60 秒まで測ったのは集合の 2 形だけ。上の形は 6〜12 秒で打ち切っているので、無限に回るかどうかは推定。
2. 誤拒否:
   - `struct t { int b; }; int f(enum t { A } x, int y[sizeof(enum t)]);`(両モード)
   - `__typeof__(int[]) x = { [3] = 1 };` の後の `sizeof x`(両モード)
   - `aligned(sizeof(struct {}) + 8)`(「残る差」のタグの定義と同じ種類)
3. 誤受理:
   - `aligned(sizeof(int 4))`、`aligned((int 4)8)`(型名の後の余分な語)
   - `enum e { A = 8, B = sizeof(enum e) };`
   - `__asm__("" : : "m"(f))`(関数)
   - ラベルの後が文のときの属性の引数(`L: __attribute__((unused(1))) ;`)
4. 位置: 2 つ目の宣言子の前の属性の引数が、1 つ目の宣言子の誤りより先に出る(`int a[-1], __attribute__((aligned(u))) c;`)。変数・typedef・メンバ・ブロックで同じ。

### 7. 測れなかったもの・限界

- `check_c_variants` の全構成と triview-samples(§2.2)。
- テスト全体、`check_c_cases`、再測定 153 組、Checker 3・4 の攻撃、型の配置、乱数で壊した入力、寛容な解析、入口とキャッシュは流していません。
- 手書きの例(`h1`〜`h6`)は x86-64 だけです。`fail.txt` と `ck6.txt` は 3 ターゲットで流しました。
- 位置だけの比較なので、以前の一致が偶然のものも退行に数えています。不一致の全件は分類していません。
- nd の clang が受理する例は 10 / 8 本だけで、受理側の確認は na・nb と手書きに頼っています。
- `/home/user/wt/ck7` は変更していません(`git status` は空、HEAD は `f02b674e`)。`orion-jammy` は動いたままです。

### 8. 生成物(`/home/user/a9ck7/ck9l/`、185 MB)

- `README.md`: 道具の説明
- `gen/`: `fail.txt`(FAIL の最小例)、`ck6.txt`(Checker 6 の指摘)、`na.txt`〜`nh.txt`、`h1.txt`〜`h6.txt`
- `scr/`: `f7.py`(再実測)、`g7.py`(生成器)、`j7.py`(判定)、`s7.py`(分類)、`q7.py`(手書きの例)、`hang.py`
- `att/`: `R_*`(再実測)、`N_*`(新しい集合)
- `log/`: `f7.log`、`j7x.log`、`j7o.log`、`j7arm.log`、`fail_*.log`、`pedantic.log`、`varcases.log`、`variants_b.log`

```bash
. /home/user/wt/ck7/tools/cloud/env.sh /home/user/wt/ck7; cd /home/user/a9ck7/ck9l/scr
python q7.py ../gen/fail.txt                     # FAIL の最小例(第 2 引数で三つ組)
python s7.py 'N_na_x86*' reg                     # 退行の分類
```
