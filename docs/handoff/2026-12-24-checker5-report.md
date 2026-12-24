# Checker 5 の報告(原文。2026-12-24、クラウド)

対象は `cloud/audit9-stage2` の `62290dfb`。検証役は司令塔・Maker と別のコンテキストの Checker(opus)で、固定した detached worktree と
専用の材料の写しを使いました。以下は Checker 5 の最終報告をそのまま載せたものです(見出しの段だけ 1 つ下げています)。
生成物は別ブランチ `cloud/material-ck5`(`ck9j.tar.gz`)にあります。報告の中のパスは検証時のものです。

---

## Checker 5 報告(対象 `62290dfb`、`/home/user/wt/ck5`、clang 18.1.8)

### 1. 判定: **FAIL**

Part 1 の数値はすべて再現し、Checker 4 の指摘もほぼ全部直っていました。しかし新しい攻撃で、FAIL の条件 3 つに当たるものが出ました。どれも 3 ターゲットで同じで、仕様 §12.22.14〜19 の「残る差」に載っていません。

1. **今回の変更が作った誤拒否が 2 種類**(以前の 3 コミット `0492e31a` `535cb9e5` `202a865` はすべて受理)
   - GNU モード: `typedef int T; [[deprecated]] typedef int T;` を `an attribute list cannot appear here` で拒否する。
   - 厳密モード: `#pragma clang diagnostic ignored "-Wpedantic"` の後の `printf("%p", p)` と、標準と型の違う `printf` / `snprintf` を自分で宣言したときの `%p` を拒否する。
2. **以前は一致していて今は一致しないもの**: 新しい変種のうち 216 本(重複なし、3 ターゲット合計)。例は `typedef static x y;`、`int x[u] __attribute__((aligned(u)));`、厳密モードの `int b = u; int c[-1]; int g();`。
   - 内訳は誤拒否 71 本と、両方が拒否して位置が違うもの 145 本。
   - 145 本のうち 70 本は、以前のコミットが文言まで clang と同じ誤りを出していた(先頭 22 文字の比較)。残り 75 本は以前の文言が違い、位置の一致が偶然だったものを含む。
3. **実装済みと書いた規則の中の不一致**: §12.22.16 の R1・R2・R3、§12.22.19 の `typedef requires a name` の位置(詳細は §3.2)。

**良かった点**
- 終わらない入力は 0。
- 空ポインタと比較(D1)、制御文の本体の宣言(D2)、ベクトルの定数式(F2)は、新しい攻撃でも誤拒否 0。
- コーパスと、コーパスを書き換えた 950 本でも誤拒否 0。

### 2. Part 1 の実測(自分で流した値)

| 項目 | 基準(主張) | 今回 | 差 |
|---|---|---|---|
| `check_c_pedantic` | 7,587 本・15,174 回で差 0 | 7587 / 15174、差 0 | 0 |
| 再測定(153 組。3 組は材料に無い) | 62,876 判定、退行 0・改善 12 | 62,607 → 62,619、退行 0・改善 12・clang の違い 0 | 0 |
| Checker 3 の攻撃 | xk 25・vf 31・ty 36・ty2 30・xa 24・pw 27/28 | 同じ(3 ターゲット × 2 モード。`pw22.c` だけ) | 0 |
| コーパス(297 本) | 厳密 93 / 93、GNU 295 / 295 | 3 ターゲットとも同じ。誤拒否 0、位置の一致 297 / 297 | 0 |
| `check_c_cases` | 172 / 46 | 172 / 46 | 0 |
| `check_c_target_builtins` | 差 0 | 71 本・142 回、差 0 | 0 |
| テスト(`test_c_audit9_z*`、`tests/languages/c`、`test_c_target_builtins`) | 既知のみ | 665 合格・8 スキップ・**3 失敗**(`test_cpp_api` 2、`test_cpp_std` 1。既知の Windows 専用) | 既知のみ |

**Checker 4 の 7 集合**(位置の一致、GNU / 厳密)

| 集合 | 本数 | x86-64 | ARM | AArch64 | 0492e31a(x86-64) |
|---|---|---|---|---|---|
| kd | 1096 | 1096 / 1094 | 同じ | 同じ | 1007 / 1010 |
| kr | 1375 | 1375 / 1375 | 同じ | 同じ | 1374 / 1374 |
| kc | 936 | 931 / 932 | 同じ | 同じ | 916 / 923 |
| ii | 2215 | 2201 / 2208 | 同じ | 同じ | 1809 / 1854 |
| tp | 2515 | 2412 / 2357 | 同じ | 同じ | 2282 / 2196 |
| ve | 1240 | 1136 / 1127 | 同じ | 同じ | 1049 / 1048 |
| tg | 1208 | 1189 / 1194 | 1191 / 1197 | 1193 / 1199 | 1060 / 1065 |

- この 7 集合では退行 0、文言だけの退行 0、60 秒を超えるファイル 0。`535cb9e5` と `202a865` とは x86-64 だけ比べた(tg の `535cb9e5` は x86-64 と ARM)。
- `c_pedantic` の 5,739 本(Checker 4 と同じ一覧)を文言つきで比べた。位置の退行 0、文言の悪化 0、改善は GNU 32・厳密 213。文言の違いは GNU 508 → 476、厳密 1194 → 981。

**Checker 4 の指摘ごとの結果**

| 指摘 | 結果 |
|---|---|
| §3.2 の退行の最小例すべて(`reg_candidates` `reg2`、32 例 × 2 モード) | 全部一致。文言も、拡張の言い換え 2 件以外は同じ |
| Z1(46 例)・Z2(18 例) | 全部一致 |
| Z3(`static x 5;` など)・Z5(F1) | 直った |
| Z4 / F2(右辺値のベクトル) | 直った。新しい vk 1,300 本でも誤拒否 0 |
| F3(`__has_warning` の 8 個) | 厳密は直った。GNU は未定義(仕様に記載) |
| F4(`arm64` の `_Atomic`)、`ORION_C_TARGET=builtin:arm` だけの指定 | 直った |
| D1・D2・D3 | 直った |
| D4 | `for (typedef signed;;)`、`mode(word)`、無名の `_Atomic struct`、`"-W" "all"`(厳密)は直った。`_BitInt` は「残る差」 |
| `_Bool` の ext ベクトル | 直った |
| §3.5 の個別例 | asm の制約、レジスタ名、`int (*f)(a) { }`、`struct { auto; }`、`%p`、`strcmp`、`_Alignas` つき関数は直った。K&R の宣言の間の `#pragma` は「残る差」 |
| `f((void)0)` | 引数の型がプロトタイプの中で初めて現れたタグのときだけ受理してしまう |
| §3.6 `riscv64` / `i686` に組込みを名前で指定 | `TargetMismatch` になった |
| §3.6 置き場所の設定が別の構成でも使われる | 変わらず(仕様に記載) |

### 3. Part 2: 新しい攻撃

#### 3.1 本数と一致数(位置。GNU / 厳密)

| 集合 | 本数 | x86-64 | ARM | AArch64 | 退行(x86-64、GNU / 厳密) |
|---|---|---|---|---|---|
| im(暗黙の int・知らない型名) | 1300 | 1189 / 1219 | 1160 / 1198 | 1189 / 1219 | 14 / 16 |
| od(宣言子に誤りを 2〜3 個) | 2000 | 1743 / 1755 | 1745 / 1760 | 1743 / 1755 | 20 / 33 |
| ty(未宣言の名前と式。厳密は前置きの `int fn();` で意味なし) | 2000 | 1806 / – | 1806 / – | 1806 / – | 9 / – |
| tys(ty の厳密用) | 1977 | 1788 / 1801 | 同じ | 同じ | 9 / 5 |
| kn(K&R) | 1500 | 1488 / 1491 | 同じ | 同じ | 0 / 6 |
| ct(本体・ラベルの後の宣言) | 1500 | 1427 / 1475 | 同じ | 同じ | 2 / 2 |
| ctb(同じ宣言をブロックに入れた対) | 1500 | 1422 / 1474 | – | – | 0 / 0 |
| sc(有効範囲・`goto`・可変長配列・タグ) | 1300 | 1287 / 1290 | 同じ | 同じ | 0 / 0 |
| pt(空ポインタ・比較・`?:`) | 2400 | 2389 / 2388 | 同じ | 同じ | 0 / 0 |
| vk(ベクトルの定数式) | 1300 | 1294 / 1277 | 1292 / 1277 | 1294 / 1277 | 0 / 0 |
| as(asm・`_Atomic`・`_Alignas`・属性) | 1600 | 1365 / 1362 | 1361 / 1358 | 1365 / 1362 | 12 / 12 |
| vg(ほぼ正しいプログラム) | 900 | 897 / 898 | 同じ | 同じ | 0 / 0 |
| sh(typedef 名の再宣言・隠蔽) | 1507 | 1366 / 1497 | 同じ | 同じ | **86 / 0** |
| pg(`#pragma` で警告を切る) | 798 | 797 / 765 | 同じ | 同じ | 0 / **22** |

sh と pg は、誤拒否を見つけた後にその周辺を狙って作った集合です。割合は全体の傾向を表しません。

**ほかの攻撃**
- **型の配置**: 4 つの三つ組で 606〜611 本ずつ(期待値は clang の IR)。一致は x86-64 598 / 608、ARM 2 種 602 / 611、AArch64 597 / 606。不一致は `ms_struct` と、`_Alignas` + `aligned` の `__int128` メンバ 1 形だけ。
- **壊れた入力**: 5,500 本 × 2 モード × 通常と寛容。最長 1.4 秒、時間・メモリ切れ 0。
- **深い入れ子・繰り返し**: 40 形 × 4 段階(最大 600)。最長 13.9 秒。
- **受理される例の軽い書き換え**: 8,000 本。
- **コーパスの書き換え**: x86-64 700 本、ARM 250 本。clang が受理したものは全部受理。不一致は厳密モードの `qualified void type` の見逃し 7 本だけ(「残る差」)。
- **三つ組**: 78 個 × 指定 5 通り = 390 行。
  - CLI 2 通り・API・`build_project` の採否の食い違いは 0。
  - 組込みが立った 34 個でマクロの差は 0。
  - 構成名だけの `arm` `aarch64` `x86_64` は、4 つの入口すべてで `TargetMismatch`。`arm` + `builtin:arm` も `TargetMismatch`(申告どおり)。
- **キャッシュ**: スキーマ 21 の版と同じフォルダを共有、10 通りの設定を 2 巡、スキーマを 22 に書き換えた項目。取り違え 0。
- **本体の宣言のグラフ**: clang も Orion も受理する 270 対で cfg・dfg を比べた。違いは 1 対だけで、`int x; int y;` の 2 つ目が本体の外になる正しい違い。
- **1 ファイル 1 プロセス**: 抜き取り 144 本で、使い回しの判定との違い 0。

#### 3.2 分類

**(1) 今回の変更による退行** → §4 に全部の形。

**(2) 実装済みと書く規則の中の不一致**(「残る差」に無い)

| 規則 | 例 | clang | Orion |
|---|---|---|---|
| R1 | `static extern x y;` | 1:8 `cannot combine with previous 'static'` | 1:15 `unknown type name 'x'` |
| R3(暗黙の int が先) | `_Thread_local static x;` | 1:22 暗黙の int | 1:1 `incompatible storage-class specifiers` |
| R3(型 → 属性 → 再宣言) | `int x; int x[-1];`(ブロック) | 大きさが負 | `redefinition of 'x'` |
| R3 | `int x; _Alignas(3) char x;` | 整列 | 再定義 |
| R2(足りないトークン) | `switch ((2.5 w)) ;`、`int *p; int k = (p 1);` | `expected ')'` | 条件・初期化子の型の誤り |
| R2 | `__builtin_choose_expr(y, *y, 2)` | `*y` の誤り | `requires a constant expression` |
| §12.22.19 | 厳密 `int typedef;` | 1:1 | 1:5(仕様は「`typedef` の位置」と書くが、clang は最初の指定子) |

- 本体でだけ外れる宣言は、ct と ctb の 3,000 組中 8 組(どれもラベル・`case` の後)。

**(3) 「残る差」に載っているもの**: `_BitInt`、`_Alignas` を初期化子の後に調べる件、不完全な型の検査、未知のレジスタ名と不完全型の順、`qualified void`、K&R の間の `#pragma`、`aligned(y.m)` など。

**(4) 以前からあるもの** → §5、§7。

### 4. 退行の一覧(最小例。3 ターゲットとも同じ)

「以前」は、clang と位置が一致していたコミット。3 = 3 つとも、2 = `535cb9e5` と `202a865`、1 = `0492e31a` だけ。

| 最小例 | モード | clang | Orion | 以前 |
|---|---|---|---|---|
| **`typedef int T; [[]] typedef int T;`**(ブロックの中、`[[deprecated]]`、`vector_size` の typedef も) | GNU | **受理** | 1:16 `an attribute list cannot appear here` | 3 |
| **`typedef int T; void f(void) { [[]] int T; }`** | GNU | **受理** | 同上 | 3 |
| **`#pragma clang diagnostic ignored "-Wpedantic"` + `printf("%p", p)`**(`GCC diagnostic` も) | 厳密 | **受理** | `format specifies type 'void *'…` | 3 |
| **`void printf(const char *, ...);` などで `printf("%p", p)`**(`int const`、`char *` の引数、`long snprintf(…)` も) | 厳密 | **受理** | 同上 | 3 |
| `int b = u; int c[-1]; int g();`(`int h(void) { return u; } int c[-1]; int g();` も) | 厳密 | 1:9 `u` | 1:18 `c` の大きさ | 3 |
| `int f(a) char *a[u]; { return ""; } int g();` | 厳密 | `u` | `return` の型 | 3 |
| `typedef static x y;` `static extern x y;`(引数・メンバ・`for` も。`static static x y;` は厳密) | 両方 | 2 つ目の記憶域クラス | `unknown type name 'x'` | 3 |
| `_Thread_local static x;`、`_Thread_local static s(int z) {…}` | 両方 | 暗黙の int | 記憶域クラス | 2 |
| `int x[u] __attribute__((aligned(u)));` | 両方 | 1:7 の `u` | 1:33 の `u` | 3 |
| `struct q x[u] 5;`、`void x[u] 5;` | 両方 | `u` | 不完全な要素型 | 3 |
| `struct w { __attribute__((aligned(3))) int x[u] __asm__("l"); };` | 両方 | `u` | 整列 | 3 |
| `struct w { int x(void)(void) };` | 厳密 | 関数を返す関数 | `expected ';'` | 3 |
| `int x[2](void) b;` | 両方 | 関数の配列 | `expected ';'` | 2 |
| `struct w { int x() __attribute__((aligned(5))); };`、`struct w { int x() = 1; };` | 厳密 | プロトタイプ無し | 整列 / 関数のメンバ | 3 |
| `_Alignas(3) int x[u] b;`、`_Atomic(int[2]) x[u]`(`;` 無し) | 両方 | `u` | 整列 / `_Atomic` | 3 |
| ブロックの `_Alignas(u) int x() __attribute__((section(1))) = 1 { }` | 厳密 | `u` | `section` の引数 | 3 |
| `typedef struct s { int x[-1]; };` | 厳密 | 1:26 大きさが負 | 1:1 `typedef requires a name` | 3 |
| `int typedef;` | 厳密 | 1:1 | 1:5 | 3 |
| `struct s { int m; }; int ar[3]; … int k[(struct s){ .m = ar }];` | 両方 | `ar` の変換 | 配列の大きさの型 | 3 |
| `goto *(2.5 w);`(GNU)、`switch ((2.5 w)) ;`、構造体 `sv` の `if ((sv 1)) ;`(両方) | – | `expected ')'` | 型の誤り | 3 |
| `int x __asm__("l") ];`、`union r x = u = ;` | 両方 | 構文の誤り | 1 つ前の位置 / 不完全型 | 3 |
| `__asm__("" : : "m"(1), "@"(i));`、`"=r"(i.m), "=@"(i)` | 両方 | 1 つ目の被演算子 | 2 つ目の制約 | 3 |
| `int f(a) struct q -> z;` | 両方 | 1:19 | 1:18 | 2 |
| `int f(a) const x(const void) int;` | 両方 | 暗黙の int | `void` の修飾 | 2 |
| `int f(a) int (*x)(a) __attribute__((aligned(5)));`、`int f(a) struct t3 { int a[]; } x(int a[-1]);` | 両方 | 先の誤り | 後の誤り | 1 |
| `int g(auto enum q [2]);` | GNU | 1:7 | 1:19 | 3 |
| `goto L; if (n) _Alignas(3) int x;`(両方)、`L: __attribute__((aligned(3))) int x;`(厳密) | – | 整列 / ラベルの拡張 | 未定義ラベル / 整列 | 3(位置の一致は偶然) |
| ARM: `__int128 5;` | 厳密 | 1:10 | 1:1 | 3(位置の一致は偶然) |

- 厳密モードの `int b = u; …; int g();` の形は、**後ろのどこかにプロトタイプ無しの宣言があるだけで、最初の未宣言の名前が報告されなくなります**。形が広いので、直す優先度が高いと考えます。
- 乱数で壊した入力では、別に 43 判定の退行(seed 1 が 16、seed 2 が 27)。`f(* S * struct)`、`__asm__(` の書きかけ、`_Alignas(` の書きかけなど。全件は最小化していません。

### 5. 誤拒否と、終わらない入力

**今回の変更によるもの**: §4 の太字の 2 種類(4 行)。別に、本体やラベルの後の `[[]] int T;` でも同じ誤拒否がある(sh の 92 本中 24 本。以前は文法が受けず拒否していた所)。

**以前からのもの**

| 例 | モード |
|---|---|
| **`aligned` の引数が数値の直書きでないとき、型の大きさが不明になる**: `struct z { int a; } __attribute__((aligned(sizeof(void *)))); int k[sizeof(struct z)];`(列挙子 `aligned(N)`、`(int)4`、`1 ? 8 : 4` も。`_Static_assert` と `case` でも) | 両方 |
| `char s[] = __extension__ "x";`、`_Generic(0, int: "x", …)`、`__builtin_choose_expr(1, "x", 0)` | 両方 |
| `int a __attribute__((aligned(1 << 33)));` | 両方 |
| `__asm__("%{" : :);`(x86-64、AArch64 で確認) | 両方 |
| `typedef _Float16;`、ARM の `__int128;` | GNU |
| `ms_struct` の配置(配置の誤拒否の大半) | 両方 |
| `__extension__` を付けた関数定義の中の拡張(`void *` への変換、`p + 1`、`case 1 ... 2`、`a ?: 1`、長さ 0 の配列)、`__extension__ _Static_assert(1.0, "")` | 厳密 |
| 600 項のベクトルの和(深さの限界と見られる) | 両方 |

GNU モードで `__has_warning`、`#elifdef`、`__FILE_NAME__` などを拒否するのは、GCC 11 を正解役にした決定によるもので数えていません。

**終わらない入力**: 0。最長は `(f == (void *)0) && …` を 600 個つないだもの(寛容な解析 13.9 秒)と、`1 ? u : …` 600 段(12.5 秒)。どちらも終わります。

### 6. 仕様の記述と実態の食い違い

- §12.22.19「`typedef requires a name` は `typedef` の位置」: clang は宣言の最初の指定子の位置。
- §12.22.16 R1「その場で」: それより前の指定子どうしの衝突が先、という条件が抜けている。実装も同じように外れる。
- §12.22.16 R3 の順(型 → 属性 → 再宣言): 実装は再宣言を先に出す形がある。
- §12.22.17 の `-Wformat-pedantic`: `-Wpedantic` に含まれること、標準と型の違う宣言は対象外であることが、実装にも記述にも無い。`const char *const s = "%p"; printf(s, p);` と `&"x%p"[1]` は見逃す。
- 「`0492e31a` で一致していて今は不一致のファイルは 0 本」は、**7 集合の中では正しい**。新しい入力では成り立たない。
- 数値が再現しなかったものは無い。

**文言**(im・od・ty・kn・ct・sc・pt・vk・as の 9 集合、x86-64、位置が同じ所): 違いは 3,363 判定。拡張の言い換え 931、構文の誤りの言い換え 1,211、その他 1,221。その他の多い方から約 90 種類を見ると、ほとんどは型の綴りや補足の有無。「別の誤り」と読めるものは数十判定:
- `x` + `#pragma pack` の行(`unknown type name` / 暗黙の int)
- ポインタの `+=`(`not assignable` / `invalid operands`)
- ベクトルの `_Static_assert`
- `extern int x;` の再宣言

### 7. 範囲外で見つけた問題(以前から。重さの順)

1. `aligned` の引数による誤拒否(§5 の先頭。実コードにある書き方)。
2. **寛容な解析が内部エラーで落ちる**: 壊れた入力 5,500 本 × 2 モード中、約 65 判定。
   - `TypeError: unhashable type: 'dict'` が大半。ほかに `'YaccSymbol' object has no attribute 'lexpos'`、`'CGrammar' object has no attribute …`、`indirect goto …` の `ValueError`。
   - 例は `fz/f1_317.c` `fz/f1_33.c` `fz/f1_557.c`。3 つとも以前の 3 コミットでも落ちる。
3. 誤受理: `static int k = _Generic(1, int: nv, default: 0);`(`nv` は変数)、`(int)vv()`(`void` のキャスト)、`(int[2])y`、`(&vf)->m`、`(int[]){ (void)0 }`、`int x[2](void)` の型の再定義、`enum q a;`(GNU、未完成の列挙型)、`_Atomic void *a;`、`_Alignas` つきのビットフィールド、`sizeof` にビットフィールド。
4. 未定義ラベルを、関数の中の後ろの誤りより先に報告する(`goto L; int x[-1];`)。clang は関数の終わりで報告する。
5. `asm goto` で `:` が足りない誤りより、制約の誤りが先に出る。
6. clang が拒否する三つ組でも、組込みを名前で指定すると通る(`aarch64_32-linux-gnu`、`X86_64-linux-gnu`)。

### 8. 測れなかったもの・限界

- テスト全体、`check_c_variants`、159 本の `run_all.py` は流していない。
- 再測定の 3 組(`ck2vr__CK_*`)は元ファイルが材料に無い。
- 退行かどうかは、不一致になったものだけを以前の 3 コミットで測って決めた。
- 位置だけの比較なので、以前の一致が偶然のものも退行に数えている(文言まで同じだったのは誤拒否を含めて 141 / 216 本)。
- 新しい変種(im〜pg)は、置き場所を空にして同梱の組込み(musl)で測った。Checker 4 の集合は既定の置き場所(x86-64 は GNU の設定)で測った。
- 不一致の全件を 1 本ずつ分類してはいない。多い形と退行を優先して縮めた。
- `__has_*` の大量の名前の比較は Checker 4 の結果に任せ、今回は 8 個の名前と文字列の連結だけ確かめた。
- 自分の測定を 2〜3 本並行して流した。

### 9. 生成物(`/home/user/a9ck5/ck9j/`、161 MB)

- `README.md`: 道具の説明
- `scr/`: `part1.sh`(Part 1、再開可)、`j5.py`(判定)、`q5.py`(1 行の例を以前の 3 版と比べる)、`sm5.py`(分類)、`cmp4.py`(7 集合の比較)、生成器 `gen5.py`〜`gen8.py` `lay.py`、`fz.py` `fzreg.py` `soft.py` `cm.py` `scale.py` `tr5.py` `ca5.py`
- `gen/reg5.txt`: 退行の最小例の多く。誤拒否は `gen/p_att.txt`(属性)と `gen/p_fmt.txt`(`printf`)、ほかの例は `gen/p_*.txt`
- `att/`(結果の jsonl)、`p1/`(Part 1)、`log/`(`reg5_*.log`、`p_*.log` ほか)、`fz/`(壊れた入力)、`old/`(以前の `src`)

```bash
. /home/user/wt/ck5/tools/cloud/env.sh /home/user/wt/ck5; cd /home/user/a9ck5/ck9j/scr
python q5.py < ../gen/reg5.txt    # 位置の退行
python q5.py < ../gen/p_att.txt   # [[ ]] の誤拒否
python q5.py < ../gen/p_fmt.txt   # printf の誤拒否
```

リポジトリは変更していません(`git status` は空、HEAD は `62290dfb`)。
