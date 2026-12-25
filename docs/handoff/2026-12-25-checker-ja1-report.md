# Checker JA1 の報告(原文。2026-12-25、クラウド)

対象は `cloud/six-langs` の `5c0d094a`(Java の段階 JA1: 宣言のノードと 1 ファイルの名前解決、Checker V0 の指摘の直しを取り込んだ直後)。
検証役は司令塔・Maker と別のコンテキストの Checker(opus)で、固定した detached worktree を使いました。
以下は Checker JA1 の最終報告をそのまま載せたものです(見出しの段だけ 1 つ下げています)。
生成物は別ブランチ `cloud/material-ckja1`(`ckja1.tar.gz`)にあります。報告の中のパスは検証時のものです。

---

## Checker JA1 報告(対象 `5c0d094a`)

### 1. 判定: **FAIL**

javac が受理するプログラムで、名前を**違う宣言**に結ぶ形が 3 系統、**宣言の属性**が javac と違う形が 2 系統見つかった。どれも短い例で再現する。

- **F1**: `J.super.q`。`J` が「外側のクラス」で、しかも内側のクラスが**同じ単純名の別のインターフェース**を実装しているとき。フィールドは別のクラスの変数に、`super` は内側のクラスに結ぶ。実行しても違う値になる。
- **F2**: 総称メソッドの中の局所 record / interface / enum と、static な部分での型の名前 `T`。javac は外側のメンバ型 `T` に結ぶ。グラフはメソッドの型変数に結ぶ。
- **F3**: 局所の総称クラスの中の、入れ子の型の**頭**に書いた型変数名。同名のメンバの型があると、javac は型変数、グラフはメンバの型に結ぶ。
- **F4**: `int x = (x = 1) + 1;`。同じメソッドに無関係な変数の後からの代入などがあると `effectively_final=True` になる。javac も JLS も「違う」。
- **F5**: 到達しない所での代入の形。javac は実質的 final、グラフは「違う」。JLS はグラフの側だが、仕様 §5.4 は「javac に合わせる」と書いている。

JDK では Maker の数値を裏づけられた。10 モジュール 2,122 本は Maker の道具と自作の道具の両方で、さらに 2 モジュール 2,137 本は自作の道具だけで調べ、どれも違う宣言は 0。上の形が JDK の抜き取りに無いだけである。`languages/java/` の直しに、誤拒否・意図しない変化は見つからなかった。

### 2. Part 1: 再実測

| 項目 | Maker の主張 | 実測 | 差 |
|---|---|---|---|
| `tests/graph_java` | — | 269 passed | なし |
| `tests/languages/java` | — | 73 passed | なし |
| `check_java_names.py`(事例集) | 239 例で差 0 | 239 例、使用 3,249、差 0 | なし |
| `check_java_mutations.py` | 129 種を全部検出 | 129、見逃し 0 | なし |
| `check_java_shapes.py` | 3,567 例で差 0 | 3,567、差 0 | なし |
| `check_java_targets.py` | 1,691 例(仕様) | 1,691、差 0 | なし |
| `check_java_examples.py` | — | 811/811、演算子 631 | なし |
| `check_java_positions.py`(専用の例・fixtures・変異) | — | 86 本で差 0、変異 2,030 で見逃し 0 | なし |
| JDK 抜き取り 10 モジュール(Maker の道具) | 違う宣言 0 | 2,122 本、使用 430,142、差 0、javac の拒否 0、`validate` 0 | なし |
| 同じ 10 モジュール(自作の道具) | — | 2,122 本、名前 438,779、違う宣言 0 | — |
| `java.xml` + `jdk.compiler`(自作の道具のみ) | — | 2,137 本、名前 678,672、違う宣言 0 | — |

10 モジュール: java.management、jdk.jfr、java.xml.crypto、jdk.jdi、jdk.javadoc、java.naming、java.net.http、jdk.jdeps、java.compiler、java.rmi。

**未解決の理由の割合**(自作の道具、4,259 本、名前 1,117,451。Maker は全 15,399 本)

| 理由 | Maker | 実測 |
|---|---|---|
| 継承したメンバかもしれない | 18.3% | 16.9% |
| メソッドの選択 | 16.4% | 16.3% |
| import した名前 | 11.2% | 16.0% |
| 点つきの名前の先頭 | 3.4% | 4.2% |
| このファイルに宣言が無い | 3.5% | 4.0% |
| 受け手の型 | 2.4% | 3.0% |
| static import | 0.40% | 0.54% |
| switch の対象の型 | 0.15% | 0.25% |

分母の数え方が少し違う(自作の道具は `this` / `super`・`*`・`class` も含む)。import が多いのは、`java.base` を含まない抜き取りのためと見る(推測)。桁が変わるずれは無い。

#### 検査の検査

**(a) 総数の照合: 合った。** 10 モジュールで、自分で数えた javac の名前は 438,779。
- `this` / `super` 6,251 を引くと 432,528。
- 同じ位置の重複 653 を引くと 431,875。`int a, b` の型など、javac の木に 2 度出るもので、Maker の `TreeSet` がまとめている。
- これは Maker の「比べた 430,142 + 理由つきで外した 1,733(`*` 540、`class` 1,122、モジュール名の途中 71)」と一致する。黙って外れた名前は無い。

**(b) 決められるのに未解決のもの: 0。** 「使う所と宣言の間に、親を解けない型があるか」を javac の側で独自に計算した。JDK 4,259 本と生成プログラムの全部で、局所変数・引数・パターン変数・型変数などの未解決は、すべて「間にたどれない親がある」ものだった。

**(c) わざと間違えたグラフ 46 種**(`badgraph.py`。Maker の `compare()` に 239 例で渡した)。`compare()` が見つけたのは 8 種だけ。

- **検出した 8 種**: 定数の未決定、`constant_type`、`implicit_this` の欠落、`this` の行き先、局所を「ファイルに無い」として開いたもの、局所を「流れ」として開いたもの、型を「import」として開いたもの、理由の「継承 → ファイルに無い」。
- **`compare()` が見逃し、`validate` が一部か全部で拾う 4 種**: ラムダ、static-init、`Block` の欠落、`Var.scope`。
- **3 種は `compare()` が見逃した**: 決まるはずの局所・フィールド・型を「継承したメンバかもしれない」で開いたもの。`validate` は反応したが、私の作ったグラフの不備によるので検出に数えない。
- **`compare()` も `validate` も見逃した 31 種**:
  - 使用と捕捉: `access`(書きを読みに)、`closure` の有無(2 種)、`captured`、`blocked_by`、`lexical`、`Use` の親
  - 変数: `effectively_final` の未決定、成分の `is_final`、成分の `Var` の欠落、`decl_kind`(2 種)、`declared_type`
  - `Func`: `is_static`、`is_definition`、`is_varargs`、`signature`、`qualname`、`throws`、`ret_type`
  - `Type`: `nesting`、`modifiers`、`fqn`、`bounds`
  - ほか: `scope_kind`、`depth`、理由の取り違え(3 種)、`Ope.qualified`、`File.package`、`text`、`Jump.type`(`qualname` も含め、上と合わせて数えたもの)

  このうち `access`・`closure`・`nesting`・`is_definition` は JDK 4,259 本と生成プログラムで、`decl_kind`・`declared_type`・`is_varargs`・`throws`・`ret_type`・`signature`・`fqn` は `java.xml` + `jdk.compiler` と gen3b などで、自作の道具で比べて差 0 だった(注釈のある型は比べていない)。**実際に誤りが隠れていたのは `captured`**(§4 の D1)。残りは独立に確かめていない。

### 3. Part 2: 新しい攻撃

正解役は自作の `CkAttr.java`(`Trees.getElement`、`Symbol` のフラグ、`getConstantValue`)。要の例は実行もした。javac が属性づけまで受理した生成プログラムは約 19,000 本(languages/java 用の形 3,855 本は別)。

| 攻めた所 | 受理された例 | 違う宣言 | 属性などの差 |
|---|---|---|---|
| 1・2・3・5 スコープ、パターン変数、継承、`this` / `super`(gen1) | 4,994 本(パターン変数の使用 約 5,000) | 0 | F4 のみ(自己代入 142 件) |
| 4・7 名前の分類、型変数(gen2。名前 4 つだけ) | 3,043 本(名前 237,840) | **12 件 / 9 本**(F2、F3) | 0 |
| 5 実質的 final(gen3、gen3b) | 10,193 本 | 0 | F4 = 433 件、F5 = 5 件 |
| 6 定数(gen4) | 1,900 本(定数 17,219) | 0 | **0**(値まで一致) |
| 手書き(`hand1`〜`13`、約 190 例) | 約 150 例 | F1、F2、F3 | F1、F4、F5 |
| 9 CRLF / CR、エスケープ、サロゲート | 618 本 | 0 | 行・桁・範囲の差 0(F4 は同じ) |

- パターン変数が `if` / `while` / `do` / `for` / ラベルの後ろに漏れる形、旧来の `switch` のまとまり、ガードなど、**範囲の外でフィールドを指す形**を含めて差 0。
- `long >>> long`: `getConstantValue` は null で、「javac は畳まない」という主張は正しい。
- 生成プログラムの未解決に、局所変数などで理由の無いものは 0。

**9. 壊れない・終わる・決まった出力**
- 壊した Java 5,000 本: 時間切れ 0。位置の無い失敗は 13 本(D3)。`validate` の問題が 284 本(D2)。どちらも javac が拒否する入力。
- javac が受理した入力での例外・`validate` の問題は 0。
- 深い入れ子は全部通った: ブロック 2,000、ラムダ 500、入れ子のクラス 300、`else if` 5,000 段(グラフ作成 5.6 秒)、連結 20,000 項(23.6 秒)。
- `PYTHONHASHSEED` を 3 通り、別プロセスで 562 本: 同じグラフ。

### 4. 差の一覧

#### FAIL の条件に当たるもの

**F1. `J.super` の行き先とフィールドが違う**(仕様 §6.6「`I.super` は最も内側のクラスが直接の親として `I` を書いていればそのクラス」、§6.7「違う宣言に結ぶことは無いようにする」)
```java
class A { interface J { int q = 1; } }
class Base { int q = 5; }
class Z { int q = 7; }
class J extends Base { int q = 9; class In extends Z implements A.J { int g() { return J.super.q; } } }
```
- javac: `q` → `Base.q`、`super` は外側の `J`。**実行すると 5**。
- グラフ: `q` → `Z:q`(7 の変数)、`binds_to` = `J.In`。同じ `J.super` の `J` の `Use` は正しく外側の `J` に結んでいて、グラフの中でも食い違う。
- 匿名クラス `new A.J() { … J.super.q … }` では `A.J:q`(1 の変数)に結ぶ。書き込み(`J.super.q = 3`)も同じ。
- `J.super.m()`、`J.super::m` では `binds_to` だけが違う。JDK の型でも起きる: `class Runnable { class In implements java.lang.Runnable { public void run() { Runnable.super.toString(); } } }`。
- 原因: `qualified_instance` が、インターフェースを**単純名の一致だけ**で判定している。

**F2. static な文脈で、メソッドの型変数に結ぶ**
```java
class A { static class T { } <T> void m() { record R(T t) { } } }
```
- javac の `getElement`: `A.T`。実行時の成分の型も `class A$T`。グラフ: `A.m().<T>`。
- 起きる所: 局所の record の成分、局所の interface / enum の中、局所クラスの `static` のフィールド・メソッド・入れ子の型、総称コンストラクタ、`throws E`、`new T()`、`T.k`、`T.class`。
- JLS §6.5.5.1 では、この型変数の使用は誤り。javac は誤りにせず外側のメンバ型を選ぶ。食い違いだが、仕様に記載が無い。
- 仕様 §6.3 の「static の文脈からの外側のインスタンスの使用は `javac` が拒否するので、検査しない」は、型変数には当てはまらない。

**F3. 局所の総称クラスの中の型の頭**
```java
class A { void m() { class b<c> { class d extends java.util.ArrayList<c> { } class c { } } } }
```
- javac: `d` の頭の `c` は型変数。実行時も `getGenericSuperclass()` の引数が `TypeVariableImpl`。グラフ: メンバの型 `b.c`。
- `b` が最上位・メンバの型なら、javac もメンバの型を選び、グラフと一致する。
- 仕様 §6.2 の「外側の型のメンバを、外側の型の型変数より先に見る」は、**外側の型が局所クラスのとき逆**になる。

**F4. 自分の初期化子の中での代入**(仕様 §5.4)
```java
class C { static void u(int i) {} void f() { int x = (x = 1) + 1; int y; y = 2; u(x + y); } }
```
- javac: `x` は実質的 final でない(ラムダで捕捉すると `cant.ref.non.effectively.final.var` で拒否)。JLS §4.12.4 も同じ。グラフ: `effectively_final=True`。
- `int y; y = 2;` を消すと正しく False になる。**無関係な文で答えが変わる**。
- 初期化子の無い変数への代入、定数の条件、旧来の `switch` のまとまりなどが、同じメソッドにあると出る。
- 原因: `java_reach.py` の `LocalVariableDeclaration` が、初期化子の後に `state |= bit` とするだけで、すでに代入済みかを見ていない。

**F5. 到達しない所での代入**
```java
class C { static boolean c() { return true; } void f() { int q; while (c()) { if (false) { q = 1; } } q = 2; } }
class D { void f(int p) { if (false) { try { } catch (RuntimeException e) { p = 3; } finally { p = 3; } } } }
```
- javac: `q`、`p` とも `EFFECTIVELY_FINAL`。後ろで局所クラスやラムダから捕捉しても通る。グラフ: False。
- JLS §4.12.4 はグラフの側(「確定未代入で、かつ確定代入でない」を満たさない)。
- 仕様 §5.4 は「差が出るのは 2 か所」「javac に合わせる」と書くので、これは 3 つ目・4 つ目の食い違いで、記載が無い。
- まれな形: 生成 10,193 本で 5 件。

#### FAIL の条件に当てなかったもの

- **D1. `captured=False` の言い切り**: `void f(int p) { new Thread() { public void run() { int k = p; } }; }` で、`p` の `captured` は False。実際は捕捉されている。使用は「継承したメンバかもしれない」で未解決(`lexical` は `p` を指す)なのに、変数の側に「未決定」の印が無い。**JDK 4,259 本で 311 個**。仕様 §5.4 の「ラムダか内側のクラスから使われる」に注記が無い。javac に対応する属性が無いので、FAIL の理由には数えなかった。
- **D2. 意味の誤りがある入力で `validate` が問題を出す**: `class A { void f() { int x; int x; } }` は javac の構文解析が通すので Orion も受理し、`validate_java_graph` が「two variables 'x' in one scope」を返す。javac が拒否する入力だけなので FAIL の理由にしなかった。文字どおり「問題が出る入力」と読めば当たるので、司令塔の判断に任せる。仕様に扱いを書くべき。
- **D3. 存在しないラベルへの `break a;`**: `ValueError('no label a around the jump at line 2')`。行だけで桁が無い。

### 5. `languages/java/` の直し

自作の形 5,125 例(キャスト、括弧と演算子、条件、ラムダ、注釈つきメソッド参照、パターンの修飾子、明示の型引数、`throws`、注釈の値、`case` の定数)。

| javac | 今の Orion | 例の数 |
|---|---|---|
| 受理 | 受理 | 3,855 |
| 受理 | **拒否** | **0** |
| 属性づけで拒否 | 受理 | 542 |
| 構文で拒否 | 拒否 | 543 |
| 構文で拒否 | 受理 | 127 |
| javac 自身が落ちる(`@X int @X []::new` など) | 受理 | 58 |

- **新しく拒否するようになり、javac が通すもの: 0。** 新しく受理するようになったものは 260(javac 受理 185、属性づけで拒否 71、javac が落ちる 4)。
- 構文で javac だけが拒否する 127 の内訳:
  - `case G<?>[] i` などのパターン 78(仕様に記載あり)
  - `G.@X S::s` の形 33(記載あり)
  - `yield @X A::i;` を含む 16。**仕様 §2.4 の表に無い。**
- `e8fd05c9` との比較(位置を除いた AST、受理 / 拒否、診断):

| 入力 | 件数 | 結果 |
|---|---|---|
| JDK 10 モジュール | 2,122 | 全部同じ |
| 自作の生成プログラム | 17,537 | 全部同じ |
| V0 の手書き | 539 | 全部同じ |
| 形 5,125 例 | 5,125 | 受理になった 260 と、文言だけ変わった拒否 408(「modifiers or annotations」→「annotations」か「modifiers」)以外は同じ |

### 6. 仕様との食い違い・検査の穴

- §5.4「差が出るのは 2 か所」→ F5 の形が加わる。
- §6.2 のクラスの頭の順 → 外側が局所クラスのとき逆(F3)。
- §6.3 の static の文脈 → 型変数は javac が拒否しない(F2)。
- §6.6 の `I.super` → 「`I` を書いていれば」は、単純名でなく**指す型**で判定しないといけない(F1)。
- Maker の検査は F1〜F4 の属性・行き先を比べているので、入力があれば見つけられる。**事例集と無作為なプログラムにその形が無い**のが穴。
- 比べていない属性は §2(c) のとおり。特に、余計に慎重な未解決(「継承したメンバかもしれない」)を見逃す点は、直しで広がっても気づけないので、足したほうがよい。

### 7. 範囲外で見つけたこと

- `"a" + 1 + …` と `x + x + …` の連結は、項の数に対して 1 次より速く時間が増える: 10,000 項 9.1 秒、20,000 項 23.6 秒、30,000 項 73.5 秒。
- `else if` は 5,000 段で 5.6 秒、10,000 段で 29.3 秒。
- 自分のパッケージ名で書いた親(`package a; … extends a.c`)は、同じファイルにあっても決めない。仕様(JA2)どおり。

### 8. 測れなかったもの・限界

- JDK は 12 モジュール 4,259 本。`java.desktop` は途中で止めた。`java.base` は流していない。
- 実行で確かめたのは F1、F2、F3 と F5 の例だけ。ほかは javac の木との突き合わせ。
- gen1 と gen2 は、javac に拒否された所を機械で直したプログラムなので、置き換えた名前(`A0.W`)が多く、名前の分類の密度は低い。
- `Func.modifiers`、`Type.bounds`、`depth`、`text`、`qualname` は独立に比べていない。注釈つきの型の `declared_type` も比べていない。
- ほかの作業と同居した機械なので、時間は参考。

### 9. 生成物

`/home/user/ckja1/`(説明は `README.md`)。リポジトリは変更していない。作った worktree `ckja1-old` は消した。

- 正解役 `src/CkAttr.java`、突き合わせ `ck.py`、生成器 `gen1.py`〜`gen4.py`・`gen3b.py`・`gen8.py`・`uni.py`、手書き `hand1.txt`〜`hand13.txt`、`badgraph.py`、`deep.py`、`corrupt.py`、`det.py`、`pd.py` / `pdiff.py`、`run/Sup.java`・`run/Tv.java`、出力 `log/`・`out/`。
- **`jdk_derived/`** は JDK のソースの写し(保存しない)。全体で 737 MB。
- F1〜F5 の再実行: `cd /home/user/ckja1; . ./env.sh`、続けて N = 6(F1)、9・10(F2・F3)、3・7・8(F4・F5)で
  `python mk.py handN.txt out/hN.b; ora out/hN.b out/hN.o; python ck.py out/hN.b out/hN.o`
- JDK の抜き取り: `bash jdk.sh`(先に `src.zip` を `jdk_derived/work/src` に展開し、`jdk_derived/work/src.done` を置く)。集計は `python3 agg.py`。
