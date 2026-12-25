# Checker 6 の報告(原文。2026-12-25、クラウド)

対象は `cloud/audit9-stage2` の `eb8f8583`(Checker 5 の差し戻し Zg・Zh と統合 Zj を取り込んだ版)。検証役は司令塔・Maker と別のコンテキストの Checker(opus)で、
固定した detached worktree と専用の材料の写しを使いました。以下は Checker 6 の最終報告をそのまま載せたものです(見出しの段だけ 1 つ下げています)。
生成物は別ブランチ `cloud/material-ck6`(`ck9k.tar.gz`)にあります。報告の中のパスは検証時のものです。

---

### Checker 6 報告(対象 `eb8f8583`、`/home/user/wt/ck6`、clang 18.1.8)

#### 1. 判定: **FAIL**

Part 1 では Maker の数値がすべて再現し、既存の 21 集合の退行は 0 でした。Checker 5 の指摘(退行の最小例、誤拒否、規則の漏れ)も、「残る差」に載っている 1 例を除いて直っていました。しかし新しい攻撃で、FAIL の条件 1〜4 のそれぞれに当たるものが出ました。

1. **今回の変更が作った誤拒否が 4 種類**(`62290dfb` は受理。r2・r5・r7 の例は 3 ターゲットで同じ)。
   - 厳密モード: 定義済みの列挙型の名前を属性の引数に書くと拒否する。例 `enum e { A = 8 }; int x __attribute__((aligned(sizeof(enum e))));`
   - **GNU モードでも**: `extern int g[]; int x __attribute__((aligned(__alignof__(g))));` を拒否する。
   - 厳密モード: `__extension__ int a[2] = (int[]){ 1, 2 };` を拒否する。
   - 警告の群を切っても、属性の引数の中の拡張を拒否する(`-Wgnu` など)。
2. **`62290dfb` で一致していて、今は一致しない入力**。x86-64 の新しい変種で 253 判定(誤拒否 152、位置の違い 101)。位置の違いのうち 90 は文言の先頭も clang と同じだった。
3. **実装済みと書く規則(§12.22.20 G2・G3、§12.22.21、§12.22.22 J2・J5・J6)の中の不一致**で「残る差」に無いものが 7 種類(§3.3)。
4. **通常の解析が内部エラーで落ちる入力**が 1 形(`__typeof__(y.m) x = { [0] = 1 };`)。以前の 4 版でも落ちるので、今回の変更によるものではない。

良かった点:
- 書式の検査(3,100 本)、`asm`(1,700 本)、文(1,700 本)、ほぼ正しいプログラム(1,200 本)は、3 ターゲットとも退行 0・新しい誤拒否 0。
- 型の配置は 4 つの三つ組とも全部一致。60 秒を超える入力は 0。

#### 2. Part 1 の実測

| 項目 | 主張(基準) | 今回 | 差 |
|---|---|---|---|
| `check_c_pedantic` | 9,300 本・18,600 回で差 0 | 9300 / 18600、差 0 | 0 |
| `check_c_cases` | 172 / 46 | 172 / 46 | 0 |
| `check_c_target_builtins` | 差 0 | 71 本・142 回、差 0 | 0 |
| 再測定(153 組、3 組は元ファイル無し) | 62,607 → 62,633、退行 0・改善 26 | 同じ。clang の違い 0 | 0 |
| Checker 3 の攻撃 | xk 25・vf 31・ty 36・ty2 30・xa 24・pw 27/28 | 同じ(3 ターゲット × 2 モード。外れは `pw22.c` だけ) | 0 |
| コーパス(297 本 × 3 ターゲット) | 誤拒否 0、位置 297 / 297 | GNU 295 / 295、厳密 93 / 93 を受理。位置 297 / 297 | 0 |
| テスト(`test_c_audit9_z*`、`tests/languages/c`、`tests/conformance`) | 既知の失敗だけ | 817 合格・8 スキップ・4 失敗(`test_cpp_api` 2、`test_cpp_std` 1、`test_c_pp_cases[pp]` 1) | 既知だけ |

`tests/graph/test_c_target_builtins*.py` というファイルは無く、実体は `tests/conformance/test_c_target_builtins.py` でした(上に含む)。

**Checker 4 の 7 集合**(位置の一致、`62290dfb` 相当 → 今回)。3 ターゲットとも退行 0、文言の退行 0、時間切れ 0。

| 集合 | 本数 | GNU | 厳密 |
|---|---|---|---|
| kd | 1096 | 1096 → 1096 | 1094 → 1095 |
| kr | 1375 | 1375 → 1375 | 1375 → 1375 |
| kc | 936 | 931 → 931 | 932 → 932 |
| ii | 2215 | 2201 → 2208 | 2208 → 2212 |
| tp | 2515 | 2412 → 2458 | 2357 → 2397 |
| ve | 1240 | 1136 → 1184 | 1127 → 1175 |
| tg(x86-64 / ARM / AArch64) | 1208 | 1189 / 1191 / 1193(変化なし) | 1194 / 1197 / 1199(変化なし) |

誤拒否は tg だけにある(GNU 9 / 5 / 5、厳密 3 / 0 / 1)。退行が 0 なので、どれも以前から一致していない入力。

**Checker 5 の 14 集合**(同じ見方)。3 ターゲットとも退行 0、文言の退行 0、新しい誤拒否 0、時間切れ 0、内部エラー 0。

| 集合 | 本数 | x86-64 GNU | x86-64 厳密 | ARM(今回、GNU / 厳密) | AArch64(今回) |
|---|---|---|---|---|---|
| im | 1300 | 1189 → 1248 | 1219 → 1259 | 1245 / 1256 | 1248 / 1259 |
| od | 2000 | 1743 → 1955 | 1755 → 1956 | 1955 / 1957 | 1955 / 1956 |
| ty | 2000 | 1806 → 1886 | 1969 → 1969 | 同じ | 同じ |
| tys | 1977 | 1788 → 1864 | 1801 → 1868 | 同じ | 同じ |
| kn | 1500 | 1488 → 1498 | 1491 → 1498 | 同じ | 同じ |
| ct | 1500 | 1427 → 1500 | 1475 → 1500 | 同じ | 同じ |
| ctb | 1500 | 1422 → 1500 | 1474 → 1500 | 測っていない | 測っていない |
| sc | 1300 | 1287 → 1297 | 1290 → 1298 | 同じ | 同じ |
| pt | 2400 | 2389 → 2389 | 2388 → 2388 | 同じ | 同じ |
| vk | 1300 | 1294 → 1294 | 1277 → 1277 | 1292 / 1277 | 1294 / 1277 |
| as | 1600 | 1365 → 1587 | 1362 → 1584 | 1582 / 1579 | 1583 / 1580 |
| vg | 900 | 897 → 897 | 898 → 898 | 同じ | 同じ |
| sh | 1507 | 1366 → 1495 | 1497 → 1499 | 同じ | 同じ |
| pg | 798 | 797 → 798 | 765 → 792 | 同じ | 同じ |

この 14 集合では、clang と `62290dfb` の判定は Checker 5 の記録を使い、Orion だけを全部流しました。clang は 25 本に 1 本を流し直し、違い 0 でした。

**Checker 5 の指摘ごとの結果**(3 ターゲット × 2 モード。最小例の一覧の結果は 3 ターゲットで同じ)

| 指摘 | 結果 |
|---|---|
| §4 の退行の最小例(`reg5.txt`、47 例 = 94 判定) | 93 判定が一致。残り 1 は厳密の `enum { X = (int){3} " };`(「残る差」にある) |
| `[[ ]]` の誤拒否(`p_att.txt`、76 判定) | 直った(全部一致) |
| 厳密の `%p` の誤拒否(`p_fmt.txt`、80 判定) | 直った(全部一致) |
| §3.2 の R1・R2・R3、`typedef requires a name` | 直った |
| 後ろの `int g();` で未宣言の名前が消える件 | 直った |
| §5 `aligned` の引数の誤拒否(列挙子、`(int)4`、`?:`、`sizeof(void *)`) | 直った。ただし同じ所に新しい誤拒否(§4) |
| §5 文字列の初期化、`1 << 33`、`%{`、`typedef _Float16;`、ARM の `__int128;`、`__extension__` の範囲、600 項のベクトル | 直った |
| §5 `ms_struct` の配置 | 直った |
| 乱数の退行 43 判定 | 42 が一致(主張どおり) |
| §7 の誤受理のうち `int x[2](void)` の typedef、`enum q a;` | 直った |
| §7 の誤受理のうち `_Generic` の変数の初期化子、`(int)vv()`、`(int[2])y`、`(&vf)->m`、`(int[]){ (void)0 }`、`_Atomic void *`、`_Alignas` つきビットフィールド、`sizeof` にビットフィールド | 直っていない(範囲外、以前から) |
| `_BitInt`、K&R の宣言の間の `#pragma pack` | 「残る差」のまま |

#### 3. Part 2: 新しい攻撃

##### 3.1 集合ごとの表(x86-64。GNU / 厳密)

「退行」は `62290dfb` では一致、今は不一致。「古い版だけ」は `62290dfb` でも不一致だが、それより前の 3 版のどれかで一致していたもの。

| 集合 | 本数 | 位置の一致 | 退行 | うち新しい誤拒否 | 誤拒否の合計 | 古い版だけ |
|---|---|---|---|---|---|---|
| oa(宣言子に誤り 2 個) | 2200 | 2060 / 2012 | 4 / 4 | 0 / 0 | 1 / 0 | 16 / 16 |
| ob(誤り 3〜4 個) | 900 | 796 / 755 | 6 / 5 | 0 / 0 | 0 / 0 | 7 / 7 |
| oc(型名・仮引数・式の中) | 1500 | 1193 / 1182 | 8 / 10 | 0 / 0 | 3 / 3 | 24 / 23 |
| ou(誤りの組の全ペアから抽出) | 8000 | 7523 / 7437 | 20 / 20 | 0 / 0 | 4 / 0 | 20 / 32 |
| ov(同、別の抽出) | 1500 | 1400 / 1376 | 3 / 2 | 0 / 0 | 2 / 0 | 3 / 5 |
| al(`aligned`・`vector_size` の引数 × 観測) | 1500 | 1490 / 1496 | 0 / 2 | 0 / 0 | 1 / 2 | 0 / 0 |
| pl(`[[ ]]`・属性・`__extension__` の置き場所) | 1500 | 1280 / 1370 | 2 / 0 | 0 / 0 | 12 / 0 | 2 / 1 |
| af(属性の引数の中の型名と拡張) | 1300 | 1244 / 1074 | **20 / 144** | **13 / 138** | 14 / 162 | 0 / 1 |
| ax(属性の引数の式 179 種) | 716 | 687 / 680 | 1 / 0 | 1 / 0 | 20 / 19 | 0 / 0 |
| fm(書式 × pragma × 自前の宣言) | 2200 | 2136 / 2131 | 0 / 0 | 0 / 0 | 2 / 21 | 0 / 1 |
| fv(正しい書式の使い方) | 900 | 900 / 900 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| as2(asm) | 1700 | 1679 / 1679 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| st(文・ラベル・`case`) | 1700 | 1646 / 1645 | 0 / 0 | 0 / 0 | 0 / 0 | 1 / 0 |
| kr6(K&R) | 1500 | 1492 / 1492 | 1 / 1 | 0 / 0 | 0 / 0 | 1 / 1 |
| vb(ほぼ正しいプログラム) | 1200 | 1192 / 1184 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| **計** | **28,316** | **26,718 / 26,413** | **65 / 188** | **14 / 138** | 59 / 207 | 74 / 87 |

- **ARM と AArch64** は ou と ax を除く 19,600 本ずつ。退行はどちらも 44 / 168、新しい誤拒否は 13 / 138 で、集合ごとの数も x86-64 と同じ。位置の一致は ARM 18,479 / 18,284、AArch64 18,488 / 18,288。
- af は、最初の誤拒否を見つけた後にその周辺を狙って作った集合です。割合は全体の傾向を表しません。
- 内部エラーは x86-64 で oa 1 / 1、ou 2 / 2(§5 の 1 形)。ARM と AArch64 でも oa に 1 / 1。時間切れは 0。

##### 3.2 ほかの攻撃

- **型の配置**(期待値は clang の IR、4 つの三つ組で 887〜891 本): GNU・厳密とも全部一致(Checker 5 とは別の種)。
- **コーパスの書き換え**(500 本): clang が受理したもの(GNU 423、厳密 394)は全部受理。厳密の不一致 5 本は `qualified void type`(「残る差」)。
- **受理される例の書き換え**(2,500 本): 位置の一致 2462 / 2461、退行 0。
- **壊れた入力**(2,200 本 × 2 モード): 退行 GNU 3・厳密 1(§4)。通常の解析の内部エラー 0、最長 0.5 秒。寛容な解析の内部エラー 27 判定(以前からの種類)。
- **深い入れ子・繰り返し**(40 形 × 4 段階): 時間切れ 0。最長 13.5 秒(`(f == (void *)0) &&` を 600 個、寛容)。
- **入口・三つ組・キャッシュ**: CLI 2 通り(`--strict`)・API・`build_project` を 55 組で比べて食い違い 0。`arm-linux-musleabi` + `builtin:x86_64` は 4 つとも拒否。スキーマ 21・23・26 の版で同じフォルダを共有して 2 巡、取り違え 0。
- **正しい手書きの例**(h_valid・r6・r16): 新しい誤拒否は `__extension__` と複合リテラルの 1 種類だけ。

##### 3.3 分類

**(1) 今回の変更による退行** → §4。

**(2) 実装済みと書く規則の中の不一致**(「残る差」に無い。どれも `62290dfb` でも不一致)

| 規則 | 例 | clang | Orion |
|---|---|---|---|
| G2-1(属性の引数と指定子の衝突は書かれた順) | `__attribute__((aligned(u))) static extern int x;`、`… int char x;`、`… struct { int a[-1]; } x;` | 1:24 の `u` | 後ろの指定子の衝突・メンバの誤り |
| J2(`_Alignas( )` の式の誤りは指定子を読む所) | `_Alignas(y.m) static extern int x;`、`_Alignas(sizeof(struct q)) u x;` | `_Alignas` の中 | 指定子の衝突・`unknown type name 'u'` |
| J5(`vector_size`・`mode` は型の誤りの後) | `int x[2][] __attribute__((vector_size(3)));`、`void x[2] __attribute__((mode(ZZ)));` | 不完全な要素の型 | 属性 |
| G2-1(仮引数) | `int f(int x(int, void) 5)[2];` | `'void' must be the first…` | `unexpected '5'` |
| §12.22.21 asm(不完全型の被演算子) | `__asm__("" : : "m"(*(char (*)[])p));` | `dereference of pointer to incomplete type` | 受理 |
| J6(`__extension__` の範囲) | 厳密 `__extension__ int x __attribute__((aligned(0b1000)));;` | 1:54 余分な `;` | 1:44 2 進数の拡張 |
| J3 / G3 | `int a __attribute__((aligned(*x), aligned(08))) 5;`(`int x;` の後) | `*x` | `08` |

`default` の重なりが後ろの文の誤りより先になる件(`switch (n) { default: ; default: ; int x[-1]; }`)は、G4 の文が「それより前の文の誤りより後」とだけ書いているため、この表に入れていません。

**(3) 「残る差」に載っているもの**(多い形): `_Alignas(struct q)`、名前の無い宣言・構文の誤りの前の属性の引数、`*qp` の位置、`x(void)[2]` の後の `vector_size` / `mode`、昇格した `-Wformat` の警告、`goto` の無い 4 つ目の `:`、`"=m"(x) : "0"(1)`、`for` の中の関数の宣言。

**(4) 以前からあるもの** → §5、§7。

#### 4. 退行の一覧(最小例)

表の「以前」は一致していた版。4 = `62290dfb` `0492e31a` `535cb9e5` `202a865` の全部。

**誤拒否(clang は受理)**

| 最小例 | モード | Orion | 以前 |
|---|---|---|---|
| **`enum e { A = 8 }; int x __attribute__((aligned(sizeof(enum e))));`**(`(enum e)8`、`_Alignof(enum e)`、`enum e *`。メンバ・typedef・仮引数・ブロック、`vector_size` `alloc_size` `format` `nonnull` でも) | 厳密 | `forward reference to an 'enum' type` | 4 |
| **`extern int g[]; int x __attribute__((aligned(__alignof__(g))));`**(`_Alignof(int[])`、`typedef int A[]` の `_Alignof(A)`、柔軟配列 `__alignof__(p->a)`) | **両方** | `invalid application of 'alignof' to an incomplete type 'int[]'` | 4 |
| **`__extension__ int a[2] = (int[]){ 1, 2 };`**(`int a[]`、`char a[]`、`__extension__` の関数・文の式の中、`#pragma … ignored "-Wgnu"` / `"-Wgnu-compound-literal-initializer"` の後) | 厳密 | `initialization of an array of type … from a compound literal` | 4 |
| `#pragma clang diagnostic ignored "-Wgnu"` + `aligned(0b1000)`、`aligned(_Alignof(g))`、`aligned(sizeof(int[0]) + 8)`(個別の群 `-Wgnu-binary-literal` などでも) | 厳密 | 拡張の誤り | 4 |
| `#pragma clang diagnostic error "-Wpedantic"` + `int g; … aligned(_Alignof(g))` | GNU | 拡張の誤り | 4 |
| `void vf(void); typedef int V __attribute__((vector_size(__alignof__(vf) * 2)));` | GNU | `vector size not an integral multiple` | 4 |

**位置の退行(両方が拒否)**

| 最小例 | モード | clang | Orion | 以前 |
|---|---|---|---|---|
| `_Alignas(3) int x __attribute__((vector_size()));`(`mode(ZZ), vector_size()`、`ext_vector_type()`、メンバも) | 両方 | 引数の数 | `_Alignas` / `mode` の値 | 4 |
| `__attribute__((vector_size())) char x[-1];`、`x[*qp]` | 両方 | 引数の数 | 配列の大きさ | 4 |
| `int x[-1] __attribute__((regparm(9)));`、`__attribute__((regparm(9))) int x[-1];`、`_Alignas(3) int x __attribute__((regparm(9)));`、`… int *x __attribute__((vector_size(16)));` | 両方 | `regparm` | 大きさ・整列・要素の型 | 4 |
| `int f(a) __attribute__((aligned(3))) _Noreturn int a; { return 0; }` | 両方 | `_Noreturn` | `aligned` | 4 |
| `int f(a) _Atomic(int[2]) a; int x[-1];` | 両方 | `_Atomic` | `x` の大きさ | 1(`62290dfb`) |
| `struct w { int *x __attribute__((aligned(3))) : 2; };` | 両方 | `aligned` | ビットフィールドの型 | 4 |
| `struct w { __attribute__((mode(3))) int x(int a = 1); };`、`struct w { __attribute__((mode())) int x __asm__; };` | 両方 | `mode` の引数 | 後ろの構文の誤り | 4 |
| `struct w { int x[-1] __asm__; };`、`struct w { int x(...) __asm__; };` | 両方 | 宣言子の型 | `__asm__` の構文 | 1(`x(...)` の形は `62290dfb` だけ) |
| `struct s { int m; }; void h(void) { enum s *x __asm__(""); }` | 厳密 | 1:37 タグの種類の不一致 | 1:42 前方参照の拡張 | 4 |
| `struct s { int m; }; int f(enum s x[*u]) int a; { }` | GNU | タグの不一致 | `u` | 確認していない |
| `int f(__attribute__((deprecated(1))) int x[y.m]);`、`int f(__attribute__((aligned(u))) char a[y.m]);` | 両方 | 属性の引数 | 配列の大きさ | 4(前者)、1(後者) |
| `int f(int x(int, void) = 1);`、`… : 2);`、`struct w { int f(int x[1.5] { }); };` | 両方 | 仮引数の宣言子 | 構文の誤り | 4 |
| `int x[sizeof(__attribute__((aligned(u))) int[-1])];` | 両方 | `u` | 大きさ | 4 |
| `__typeof__(unsigned __attribute__((regparm(9)))) x[-1];` | 両方 | `regparm` | `x` の大きさ | 1 |
| `__builtin_va_arg(u, int __attribute__((vector_size(3))))` | 両方 | 1:55 型の側 | `u` | 1 |
| `int k = _Alignof(int (void)(void) __attribute__((aligned);`、`__typeof__(int[-1]) x __attribute__((aligned;` | 両方 | 先の誤り | 閉じない属性 | 4 |
| `_Alignas(int(void)) int x[2] = 0;`(`x[1 / 0]`、`= sizeof(struct q)`、再定義でも) | GNU | 初期化子・大きさ・再定義 | `less than minimum alignment`(誤り) | 4 |
| `#define AL(n) __attribute__((aligned(n)))` + `int x AL(4 8);`(マクロの引数の中の余分な語全般) | 両方 | 2:12 | 2:10 | 4 |
| `typedef int T; [[deprecated]] T; __declspec(align(8)) int x;`、`[[fallthrough]] T;` | GNU | 1:16 `an attribute list cannot appear here` | 後ろの誤り | 1 |
| `struct z { … __attribute__((aligned((enum e)8))) short f; }; enum { Q = 1 / 0 };` の形 | 厳密 | 後ろの誤り | 列挙型の拡張 | 4 |
| `int a, [ [ x ] ;`、`([[`(乱数から) | GNU | 1:8 `only allows consecutive left square brackets` | `expected ']'` | 未確認(`62290dfb` は一致) |
| `int x; int a __attribute__((aligned(*x), aligned(08) ; ))`(乱数から) | 両方 | `*x` | `08` | 未確認(`62290dfb` は一致) |

- 「以前」の版の数は、手書きの最小例か、その元になった変種の判定で確かめたものです。
- `int a, [ [ x ] ;` に近い `a[[0]` は G の「残る差」に載っていますが、`62290dfb` では合っていたので退行に数えました。
- 文言の先頭 22 文字まで同じだったものは、位置の違い 101 判定(x86-64)のうち 90。残り 11 は位置の一致が偶然だったものを含みます。

#### 5. 誤拒否と、終わらない入力・例外

**今回の変更によるもの**: §4 の前半の 6 行(まとめると 4 種類 + pragma の `error` + 関数型の整列)。

**以前からのもの**

| 例 | モード |
|---|---|
| `_Alignof(int[])`、`_Alignas(_Alignof(int[]))`(通常の式) | 両方 |
| `_Alignof(int(void))` を 4 と見ない(`_Alignas(int(void)) int x;` を拒否) | GNU |
| `aligned(sizeof(struct { char c[16]; }))`、`sizeof(enum { ZQ })`(「残る差」) | 両方 |
| `aligned(sizeof(__func__))`、`sizeof(__real__ cd)`、`sizeof(x += d)`、`sizeof(__builtin_va_arg(va, double))` | 両方 |
| `int x __attribute__((vector_size(16))) = { 1, 2 };`(**ブロックの中でも**。「残る差」はファイル有効範囲だけと書く) | 厳密 |
| `_Alignas(__attribute__((aligned(3))) int) int x;` | 両方 |
| `[[deprecated]] asm("");`(文) | GNU |
| `int k = sizeof(int * [[]]);` | GNU |
| `-Weverything` か `-Wunknown-pragmas` を切った後の余分な `#pragma … pop`、`-Wunknown-warning-option` を切った後の知らない群 | 厳密 |
| `#pragma … ignored "-Wimplicit-function-declaration"` + `foo(1); (*foo)(1);` | 両方 |
| `ignored "-Weverything"` の後の `struct { int a };`、`ignored "-Wgnu-zero-variadic-macro-arguments"` の後の `, ##__VA_ARGS__` | 厳密 |

GNU モードの `__has_warning` `#elifdef` は、GCC 11 を正解役にした決定によるもので数えていません。

**終わらない入力**: 0。

**例外**: 通常の解析で `TypeError: unhashable type: 'dict'`。最小例 `int y; __typeof__(y.m) x = { [0] = 1 };`(`__typeof__(*y)`、`{ .a = 1 }`、ブロックでも。両モード)。以前の 4 版でも同じ。

#### 6. 仕様の記述と実態の食い違い

- §12.22.21「引数を整数定数式として評価する」: 列挙型の名前、不完全な配列の整列、関数型の整列の扱いが clang と違う(§4)。どれも「残る差」に無い。
- §12.22.21「`__extension__` で始まる宣言は Extension を黙らせる」: 複合リテラルでの配列の初期化は黙らない(§4)。
- §12.22.20 G2-1「書かれた順」: 属性の引数と、後ろの指定子の衝突の順は、実装が逆(§3.3)。
- §12.22.20 G2: 型属性の `regparm` と、`vector_size` の引数の数の誤りが、2 の「型」と 3 の「属性」のどちらに入るかが書かれていない。clang ではどちらも宣言子の型の検査より先。
- §12.22.22「誤拒否: 厳密モードのファイル有効範囲の…」: ブロックの中でも起きる。
- 「一致していて外れたものは 0、新しい誤拒否 0」は、**21 集合の中では正しい**。新しい入力では成り立たない。
- 数値が悪い方に再現しなかったものは無い。

#### 7. 範囲外で見つけた問題(以前から。重さの順)

1. 通常の解析の内部エラー(§5)。
2. 寛容な解析の内部エラー: 2,200 本 × 2 モード中 27 判定(`TypeError` 16、`indirect goto` の `ValueError` 8、`'YaccSymbol' … lexpos` 3)。
3. `_Alignof(int[])` と `_Alignof(int(void))` の誤拒否(属性の外でも)。
4. 誤受理: Checker 5 の §7 に加えて、`int __extension__ x;`、`int x __extension__ [2];`、`enum e { __attribute__(()) A };`、`struct s { int a __attribute__((aligned(8))) : 3; };`、`([[,]] int)1`、`int x __attribute__((address_space(-1)));`、`sizeof(int __attribute__((regparm(9))))`、`_Alignof(int * __attribute__((section(1))))`、ARM の `aligned(sizeof(__int128))`、`p != &sv` のような条件式の中の `void *` と `int` の演算、属性の引数の中の `"\e"` と `int (*)()`(厳密)。
5. `case` が `switch` の外にある誤りを、その式の誤りより先に出す(`case y.m: ;`。st で最多)。
6. `void h(void) { int x; _Alignas(8) int x; }` は clang では `_Alignas must be specified on definition`、Orion は再定義。
7. `62290dfb` より前の版では一致していて、`62290dfb` からずっと合わないもの: x86-64 で 74 / 87 判定。例 `_Noreturn int x[1 / 0];`、`struct w { restrict int x["a"]; };`、`__typeof__(int[-1]) x[u];`。
8. 既定の CLI(寛容)は、意味の誤りだけのファイルを何も言わずに終了コード 0 で終える。`--strict` では API と一致する。以前からの動作で、判定には入れていない。

#### 8. 測れなかったもの・限界

- テスト全体、`check_c_variants`、`run_all.py` は流していない。
- ou(8,000 本)と ax(716 本)は x86-64 だけ。ctb の ARM・AArch64 も測っていない(Checker 5 の基準も無い)。
- コーパスと例の書き換え、乱数、深い入れ子は x86-64 だけ。
- 14 集合の clang と `62290dfb` の値は、Checker 5 の記録を使った(clang は 25 本に 1 本を再確認)。7 集合の以前の値は `095d7c22` の司令塔の記録。
- 新しい集合では、不一致のものだけを以前の 4 版で判定した。`62290dfb` の一致数そのもの(改善の数)は出していない。
- 位置だけの比較なので、以前の一致が偶然のものも退行に数えている。
- 不一致の全件(x86-64 で 3,501 判定)を 1 本ずつは分類していない。退行と誤拒否を優先し、残りは多い形から見た。
- as2 は知らないレジスタ名と制約の誤りが多く、受理される例は 82 本(x86-64)。asm の受理側は手書きの約 25 例で補った。
- 自分の測定は 2 本まで。短い手書きの例は、それと重ねて流した。

#### 9. 生成物(`/home/user/a9ck6/ck9k/`、159 MB)

- `README.md`: 道具の説明
- `scr/`: `fa.py`(14 集合)、`cmp7.py`(7 集合の比較)、`j6.py`(判定)、`sm6.py`(分類)、`sum6.py`(§3.1 の表)、`cmpr.sh` / `q6.py`(1 行の例を以前の 4 版と比べる)、生成器 `g_od.py` `g_ou.py` `g_al.py` `g_af.py` `g_fm.py` `g_mi.py` `lay6.py`、`fz6.py` `soft6.py` `cm6.py` `scale6.py` `ent6.py`、`part1a.sh` `part1b.sh`
- `gen/`: 集合と、最小例 `r1.txt`〜`r19.txt`(誤拒否は `r2.txt` `r5.txt` `r7.txt`、位置の退行は `r1.txt` `r3.txt` `r4.txt` `r10.txt` `r12.txt` `r13.txt` `r14.txt` `r15.txt`)
- `att/`(判定の jsonl)、`log/`
- `corpus_derived/`: コーパス由来の生成物(保存の対象から除くもの)
- Part 1 のほかの結果は `/home/user/a9ck6/ck9j/p1/`

```bash
cd /home/user/a9ck6/ck9k/scr
bash cmpr.sh r2                       # 列挙型の誤拒否(REG FR の行)
bash cmpr.sh r5 aarch64-linux-gnu     # 属性の引数の誤拒否、ほかのターゲット
bash cmpr.sh r7                       # __extension__ と複合リテラル
bash cmpr.sh r10                      # 位置の退行
. /home/user/wt/ck6/tools/cloud/env.sh /home/user/wt/ck6; python sum6.py; python sm6.py ou reg
```

リポジトリは変更していません(`git status` は空、HEAD は `eb8f8583`)。
