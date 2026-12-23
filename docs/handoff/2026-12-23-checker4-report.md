# Checker 4 の報告(原文。2026-12-23、クラウド)

対象は `cloud/audit9-stage2` の `0492e31a`。検証役は司令塔・Maker と別のコンテキストの Checker(opus)で、固定した detached worktree と
専用の材料の写しを使いました。以下は Checker 4 の最終報告をそのまま載せたものです(見出しの段だけ 1 つ下げています)。
生成物は別ブランチ `cloud/material-ck4`(`ck9i.tar.gz`)にあります。報告の中のパスは検証時のものです。

---

## Checker 4 報告(対象 0492e31a、`/home/user/wt/ck4`、clang 18.1.8)

### 1. 判定: **FAIL**

- Part 1 の退行は **0 件**(再測定 62,876 判定、`check_c_pedantic` 11,478 実行)。段階 2 が新しく作った誤拒否も、見つけた範囲では **0 件**。
- 落ちた理由は 2 つ。どちらも「§12.22.14 / §12.22.15 が実装済みと書く規則の中の不一致」で、「残る差」にも引き継ぎ書 §5 にも載っていない。
  1. **以前は clang と一致し、今は一致しないもの**: 新しい変種 9,377 本のうち 65 本(kd 11、ii 46、tp 8)。最小の例は `static x : 3;` と `typedef int f(a) int a; { return 0; }`。
  2. **規則どおりに動かない既存の不一致**: Z1・Z2・Z4・Z5 と `__has_warning` の表。誤拒否を含む。
- 全体としては大きく改善している(x86-64 GNU、直す前 → 後): K&R の宣言の並び 609 → 1007 / 1096、再宣言 1323 → 1374 / 1375、呼び出し 736 → 916 / 936。
- 別に、以前からある重大な問題を 3 つ見つけた(§3 の D1〜D3)。D1 は厳密モードの実コードの誤拒否、D3 は解析が終わらなくなる入力。

「以前」の判定は、`git archive` で 202a865 と `cloud/env-setup`(18577fe + 1 行)の `src` を `ck9i/old/` に取り出して測った。worktree の checkout はしていない。

### 2. Part 1 の実測

| 項目 | 基準 | 今回 | 差 |
|---|---|---|---|
| 攻撃 xk(3 ターゲットとも) | x86: GNU 18 / 厳密 19 / 25 | 25 / 25、25 / 25 | 改善 |
| vf | 前回の表に無し | 31 / 31 | – |
| ty・ty2・xa | 以前に退行あり | 36 / 36・30 / 30・24 / 24 | 0 |
| pw | – | 27 / 28(`pw22.c`: 昇格した `-Wsign-conversion`、既知) | 既知の 1 本 |
| 三つ組の行列 `tm.py`(18 行) | – | CLI / API / build_project は全行で一致。採否もマクロの差と合う | 0 |
| `check_c_cases` | 172 / 46 | match 172、clang-rejects 46 | 0 |
| `check_c_pedantic` | 差 0 | 5739 本、11478 実行、差 0 | 0 |
| `check_c_target_builtins` | 0 | 71 本、142 実行、差 0 | 0 |
| `tgt.py`(3 ターゲット) | 各 155 OK | 各 155 OK(残りは px02 / px08 / px23 / px24) | 0 |
| 再測定(153 組) | 一致 62,607 / 62,876 | 62,607。退行 0、改善 0、clang の違い 0 | 0 |
| `gen_c_builtin_triples --check`、`gen_c_clang_predefined --check` | – | どちらも up to date | 0 |

### 3. Part 2: 新しい攻撃

#### 3.1 本数と一致数(位置と受理の比較)

| 組(内容) | 本数 | x86-64 GNU / 厳密 | ARM(musleabi) | AArch64 | 直す前(18577fe + 1 行、x86-64) |
|---|---|---|---|---|---|
| kd(K&R の宣言の並び、乱数) | 1096 | 1007 / 1010 | 1005 / 1007 | 1007 / 1010 | 609 / 715 |
| kr(プロトタイプと K&R) | 1375 | 1374 / 1374 | 同じ | 同じ | 1323 / 1339 |
| kc(呼び出し・関数ポインタ・ライブラリ関数) | 936 | 916 / 923 | 914 / 923 | 916 / 923 | 736 / 760 |
| ii(暗黙の int / 知らない型名) | 2215 | 1809 / 1854 | 同じ | 同じ | 1710 / 1764 |
| tp(未宣言の名前、乱数の式) | 2515 | 2282 / 2196 | 同じ | 同じ | 2207 / 2148 |
| ve(ベクトルの成分・不完全な戻り値) | 1240 | 1049 / 1048 | 同じ | 同じ | 913 / 937 |
| tg(ターゲット依存) | 1208 | 1060 / 1065 | 1000 / 1006 | 1025 / 1031 | 同じ(退行 0) |

- **名前で指定した組込みとの組み合わせ**: 上の kd〜ve から 8 本に 1 本(1,172 本)を 4 組で測った。x86-64 と判定が違うものは 0。
  - `arm-linux-gnueabihf` + `builtin:arm-hf`、`arm-linux-musleabi` + `builtin:arm`、`aarch64-linux-gnu` + `builtin:aarch64`、`x86_64-linux-musl` + `builtin:x86_64`
- **コーパスの関数を K&R 形式に書き換えた実コード**: 91 本、1,679 定義、x86-64 と ARM。GNU は 91 / 91。厳密は 82 / 91 で、残り 9 本は D1。
- **手書きの K&R の基本形**: 67 本 × 2 モードで、不一致は宣言の間の `#pragma` の 1 本だけ(既知)。

#### 3.2 分類 a: 段階 2 による退行

どれも 202a865 と 18577fe + 1 行の両方で clang と一致し、今は不一致。両方とも拒否するが、位置と文言が違う。とくに書いたもの以外は両モードで起きる。

| 最小例 | clang | Orion |
|---|---|---|
| `static x : 3;` `const x : 3;`(ブロックの中も) | 1:8 `type specifier missing` | 1:10 `unexpected ':'` |
| `_Atomic x __asm__("l") y;`(ブロックの `const x __asm__("l") y;` も) | 1:9 `type specifier missing` | 1:24 `unexpected 'y'` |
| `typedef int f(a) int a; { return 0; }` | 1:18 `function definition declared 'typedef'` | 1:15 `a parameter list without types…` |
| `void h(void) { static x(a) int a; { } }` | 1:23 暗黙の int | 1:16 `function declared in block scope cannot have 'static'…` |
| `auto x(a) int a; { }` | 1:6 暗黙の int | 1:1 `illegal storage class on function` |
| `static f() int a; { return 0; }`(厳密だけ) | 1:8 暗黙の int | 1:9 `-Wstrict-prototypes` |
| `int x; enum { A = __builtin_add_overflow(1, 1, &x), B = uu(x) };` | 1:19 定数式でない | 1:57 `uu` の未宣言の呼び出し |

- 1 行目は、Z3 自身の「名前の後が `( [ ) ; , = { :` か asm なら暗黙の int」という規則に反する。
- 該当ファイルは `reg.py -q kd ii tp` で出る。tp の残り 7 本は、縮めた形では以前から不一致のもの(下の b)で、以前の一致は偶然と見ている。独立した退行と確認したのは `tp0421.c` だけ。

#### 3.3 分類 b: 実装済みと書いてある規則の中の不一致(以前から)

**Z2(引数の宣言の誤りは書かれた順、関数の Sema より先)**
- `int f(a) _Alignas(8) int a; int a[u]; { }`: clang 1:10 / Orion 1:35。`aligned(3)` や `int a[2][];` の後の `int b[u];` も同じ。
- `int f(a) int a[1.5]; int a;`(本体なし): 1:16 / 1:26。
- `register int f(a) int a, a; { return 0; }`: 1:26 / 1:1。
- `int f(a)` で入力が終わる: 1:9 `expected function body…` / 2:1 `unexpected end of file`。

**Z1(未宣言の名前の順)**
- `void h(void) { switch (1.5) { case u: ; } }`: 1:16 / 1:36(前の完全式の誤りを、後ろの名前が追い越す)。
- `int g(int,int); int x; void h(void) { g(w, x.m); }`: 1:46 / 1:42。
- `void h(void) { goto *u; }`(厳密): 1:21 の拡張 / 1:22 の `u`。
- `int a __attribute__((aligned(({ 1; })))) = v;`: 1:30 / 1:44。
- `int x; void h(void) { __builtin_choose_expr(x, u, 1); }`: 1:45 / 1:48。

**§12.22.15(`arm64` は `builtin:aarch64` の立つ形)**
- `arm64-linux-gnu` で `struct s { char a[16]; }; _Static_assert(_Alignof(_Atomic struct s) == 16, "");` を Orion が拒否する(tg 1,208 本中、`aarch64` と違う判定は 8)。`src/orionparser/graph/c_decls.py` の 584 行が `startswith("arm")` で 32 ビット ARM と扱うため。

#### 3.4 誤拒否(clang は受理、Orion は拒否)

段階 2 由来は 0 件。以下はすべて以前から。

| 記号 | 内容 | 分類 |
|---|---|---|
| F1 | GNU: `int f(const int (*)[2]); int f(); int f(a) int (*a)[2]; { return 0; }`(kr で唯一の誤拒否)。間に `int f();` があると clang は受理する。Z5 | b |
| F2 | 右辺値のベクトルの成分。土台が `!` `<` `==` `&&` `?:` `__extension__` `_Generic` `__builtin_choose_expr` `<< 33`。例 `static int a = ((I4)1 < 2).x;`。Z4 は「右辺値なら定数」と書いている。ve で GNU 42・厳密 33 本(float の成分を含む。float は既知) | b |
| F3 | 厳密: `__has_warning` の表に 8 個の名前が無い(3 ターゲットとも): `-W#warnings` `-W#pragma-messages` `-WCL4` `-WCFString-literal` `-WIndependentClass-attribute` `-WNSObject-attribute` `-Warc-performSelector-leaks` `-Wdeprecated-objc-pointer-introspection-performSelector`。§12.22.15 は「足した」と書く | b |
| F4 | 上の `arm64` の `_Atomic` | b |
| **D1** | **厳密: `関数ポインタ == NULL`**(`int (*f)(void); int g(void) { return f == (void *)0; }`)。コーパスで clang が受理する 93 本中 **9 本**が落ちた(minizip `ioapi.c`、Lua の 8 本)。3 ターゲットとも | d |
| **D2** | **`if (1) int x;`**: clang 18 は両モードで受理する。`else` `while` `do` `for` `switch` の本体、`_Static_assert`、`typedef` も同じ。Orion は拒否 | d |
| D4 | GNU: `_BitInt(12) a;`、`for (typedef signed;;) ;`。両モード: 型名の中の `mode(word)`、無名の `_Atomic struct { … }` の整列、`__has_warning("-W" "all")`(文字列の連結は厳密だけ) | d |
| – | `_Bool` の ext ベクトル | c |

**D3(d): 解析が終わらない。** メモリを使い続ける(1 本で 2.2 GB まで確認)。ファイル有効範囲の配列の境界、`_Alignas`、`typeof` に、拡張を含む複合リテラルがある形で起きる。
- 例: `int a[sizeof((int[4]){ [1 ... 2] = 1 })];`(厳密)、`_Alignas((int){({ 1; })}) int a;`(両モード)。
- tp では GNU 5・厳密 19 本。1 つ目の例は 202a865 でも起きる。止まっていた場所は `pipeline.py` の `tokens_for_parse`(2103 行)。

コーパス(zlib、c-testsuite、Lua、SQLite の 297 本)の GNU モードの誤拒否は、3 ターゲットとも 0 / 295。

#### 3.5 そのほかの不一致(d、以前から。両方拒否または誤受理)

- `f((void)0)` を受理する。
- `int f(int (*a)(int x, int x));` を受理する。
- `_Alignas(8) int f(a) int a; {…}` を受理する。
- `int strcmp(); int strcmp(a) char *a; {…}` を受理する(GNU)。
- x86-64 / ARM / AArch64 で、未知の asm の制約と、レジスタ変数の未知のレジスタ名を受理する(tg の誤受理の大半)。
- K&R の並びを持つ、関数定義でない宣言子(`int (*f)(a) { }`)と、構造体のメンバの記憶域クラス(`struct { auto; }`)の位置。
- 厳密モードの `-Wformat-pedantic`(`shell.c`)。

#### 3.6 三つ組と入口

- **三つ組 1,574 個**(系統的 + 乱数)× 9 つの `-std` × 2 モード。`#ifdef` の探りを clang と Orion の両方に前処理させて比べた。
  - 組込みが立ったのは 550 個で、547 個は差 0。残り 3 個は構成名だけの `arm` `aarch64` `x86_64`(仕様の「未決定」、c)。
  - 拒否は 1,024 個。うち 900 個はマクロが違う、122 個は clang も拒否、2 個はマクロが同じ(`arm64v8-…`。安全側)。
- **CLI / API / build_project とキャッシュ**: 三つ組 21 × 指定 6 × 置き場所 2 × 2 巡 = 504 行で、食い違い 0。キャッシュの取り違え 0。
- **`riscv64` と `i686`**: 組込みを名前で指定すると、どれでも通る。構成を知らないので照合しない(d)。
- **置き場所の GNU の設定**: `x86_64-linux-musl` `x86_64-apple-darwin` のほか、`riscv64-linux-gnu` と `i686-linux-gnu` でも黙って x86-64 として使う。既知の点だが、**構成が違う三つ組にも及ぶ**ことは仕様に無い。
- **`ORION_C_TARGET=builtin:arm` だけの指定**: 幅 0 のビットフィールドの整列と `_Atomic` の整列が x86-64 のままになる。`c_constant.py` 192 行と `c_decls.py` 584 行が環境変数を直接読むため。`targets.py` の説明「ARM throughout」と違う(d)。

#### 3.7 `__has_*`(厳密、名前は clang のヘッダ・コーパス・glibc から集めた約 25,000 個)

- c17 × 3 ターゲット: builtin 25,020、constexpr 24,838、identifier 25,002、attribute 13,903、feature 1,257、extension 1,311、c_attribute 1,181 で差 0。warning は 1,031 個中 8 個(F3)。`__is_target_arch(arm64v8)` は AArch64 で違う(c)。
- ほかの版(x86-64)で違ったのは仕様の「残る差」と同じ種類だけ:
  - feature: c89 / c94 / c99 / gnu89 / gnu99 で 8 個。
  - identifier: c89 で 2 個、c2x で 10 個、gnu の版で 2〜11 個。
  - builtin: gnu の版で 3 個。

### 4. 文言まで比べた結果

位置が同じで文言が違うものの大半は、厳密モードの「GNU extension (…) outside GNU mode」「unexpected 'x'」のような書き方の違い。

| 対象(x86-64) | 同じ位置で拒否 | 文言が違う |
|---|---|---|
| `c_pedantic` 全部 GNU / 厳密 | 3597 / 4713 | 508 / 1194 |
| うち `w9z_*.c`(1547 本) | – | 66 / 294 |
| 新しい kd〜ve | 7154 / 7506 | 1537 / 2503 |

「正しい場所の、別の誤り」と読めるもの:
- **`static x 5;` `const x->y;` `x sizeof;`**: clang は `unknown type name 'x'`、Orion(GNU)は暗黙の int。ii で 278 本。直す前から同じだが、Z3 の規則と合わない(b)。
- 段階 2 で文言だけ退行したもの(GNU と厳密の合計): kd 30 件(例: K&R の `[[x]]` が、厳密で `[[]] attributes are a C23 extension` から `an attribute list cannot appear here` に変わった)、ii 1 件(`extern x = 1;`)。
- `w9z` の中: `w9z_im_n060i.c`(暗黙の int / 再定義)、`w9z_kr_k003t.c`(invalid vector element type / only applies to typedefs)、`w9z_kr_k116i.c`、`w9z_mx_045.c`、`w9z_mx_198.c`。
- `check_c_pedantic` は文言を比べないので、これらは差 0 のまま通る。

### 5. 測れなかったもの・やらなかったこと

- 再測定の 3 組(`ck2vr__CK_*`): 元ファイルが材料に無い。
- `pytest` 全体、`check_c_variants`、159 本の `run_all.py`: 指示により未実施。
- 三つ組の型の配置は、マクロ(`__SIZEOF_*__` など)でしか見ていない。
- `__has_*` の c17 以外の版は x86-64 だけ。GNU モードは GCC の前処理が正解役なので対象外。
- ii・tp・ve の不一致は、代表例を縮めて確認した。全件を 1 本ずつは分類していない。

### 6. 生成物と再実行(`/home/user/a9ck4/ck9i/`、132 MB)

- `scr/`: `part1.sh`(Part 1 全部、再開可)、`gen1.py` `gen2.py`(変種の生成)、`jd.py`(判定、文言つき)、`runsets.sh` `runold.sh`、`sm.py`(集計)、`reg.py`(以前との比較)、`red.py`(最小化)、`q.py`(1 行の例を clang・今・以前で比べる)、`tri.py`、`has.py`、`ent.py`、`corp.py`、`knrconv.py`、`msgp.py`
- `att/`(変種と結果の jsonl)、`gen/`(一覧と手書きの例)、`re/full/`(再測定)、`log/`、`old/`(以前の `src`)、`red_*.json`
- 退行の最小例: `gen/reg_candidates.txt`、`gen/reg2.txt`。規則内の不一致: `gen/z1_probe.txt`、`gen/z2_probe.txt`、`gen/pre_probe.txt`。結果は `log/` の `regcand.txt` `reg2.txt` `z1_probe.txt` `z2_probe.txt` `z4_probe.txt` `pre_probe.txt`

```bash
cd /home/user/wt/ck4 && . tools/cloud/env.sh; I=/home/user/a9ck4/ck9i
python $I/scr/q.py x86_64-linux-gnu < $I/gen/reg_candidates.txt   # 退行の確認
python $I/scr/reg.py -q kd kr kc ii tp ve                         # 以前との比較
python $I/scr/sm.py $I/att/kd_*.jsonl -v                          # 不一致の一覧
```

リポジトリは変更していない(`git status` は空、HEAD は 0492e31a)。`vr2.py` の clang のキャッシュだけは、道具の作りにより `/home/user/a9ck4/ck9h/` に書かれた。
