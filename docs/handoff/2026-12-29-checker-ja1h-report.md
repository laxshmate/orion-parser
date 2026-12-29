# Checker JA1h の報告(原文のまま)

対象 `9edb351c`(コードは `032949d7`)。

## Checker JA1h の判定(対象 `9edb351c`、コードは `032949d7`): **FAIL**

前回の W1・W2・R1 の例は全部直っています。乱数 40,274 本で wrong 0、古い集合 148,757 本でグラフの変化 0 でした。落ちた理由は 2 つです。

- **W3(条件 2)**: W1 を直した新しい規則「`@java.lang.annotation.…` が付いていれば `java` はパッケージ」が成り立たず、wrong になる。
- **R2・R3(条件 3)**: `578a03a9` が正しく決めていた名前を、根拠なく「決めない」にする。

| 条件 | 結果 | 実測 |
|---|---|---|
| 1. 前回の指摘 | 満たす | `s2` wrong 0。`d1` wrong 0。`u4`・`u5` の根拠なし 0。事例は下の 6 |
| 2. wrong 0 | **満たさない** | W3: 手書き 2 組で 16 本・名前 32 と、36 本・名前 72。乱数と古い集合では 0 |
| 3. 退行 0 | **満たさない** | R2: 手書き 496 本。R3: 手書き 212 本・名前 356、乱数で 2 本・名前 4。ほかに `f04bfccf` 比の F1・F2 |
| 4. 属性の差 0 | 満たす(注記) | gen25 で `captured` の差 20 件。見た範囲では、javac がラムダの本体を木から捨てて答えが無い所だけ |
| 5. 例外・性能 | 満たす | 壊した入力 12,000 本で例外 0、時間切れ 0。性能 23 形で大きな悪化なし |
| 6. 検査の変更 | 満たす(注記) | 正解役は行が増えるだけ。自分の変異 127 種のうち事例集が 35 種を見逃す |
| 7. 仕様 | **満たさない** | §6.2 の W3 の規則が javac と違う |

### 1. 見つけた誤り

#### W3(wrong)
```java
package p;
import java.lang.annotation.Target; import java.lang.annotation.ElementType; import p.A.java;
class A {
  static class java { static class lang { enum String { X }  static class annotation { @interface Documented { } } } }
  static boolean b;  static <Z> Z g(Z z) { return z; }
  <T extends java.lang.String> void m() { class T { static final String X = "s"; }
    Object z = g(b ? new @An(v = T.X) Q<>() { } : null); } }
class Q<Z> { }
@Target(ElementType.TYPE_USE) @java.lang.annotation.Documented @interface An { java.lang.String v(); }
```

| | `T.X` の答え |
|---|---|
| javac(exit 0。クラスファイルの値も `p.A$java$lang$String.X`) | 型変数 `T` と enum 定数 `X` |
| Orion(対象) | 局所クラス `T` とその `X = "s"` |
| `578a03a9`・`5f46ecaf`・`f04bfccf`・`b3abf4ec` | 対象と同じ誤り |
| `774be846` | 決めない |

- **確認**: 公式の `check_java_names.compare` でも「違う宣言」が 2 つ出ます。
- **原因**: `element_types` は注釈の名前が `java.lang.annotation.` で始まるかだけを見て、`java` が自分の型の import かどうかを見ません。import した本物の `Target` と、自分の `java.lang.annotation.Documented` は両立します。
- **起きる形**: `java` の import が単一・`static`・オンデマンドのどれでも起きます。

#### R3(退行。`578a03a9` から新しく入った)
```java
import java.lang.annotation.Target; import java.lang.annotation.ElementType;
class A { static boolean b; enum String { X }
  <T extends String> void m() { class T { static final java.lang.String X = "s"; }
    M.f(b ? new @An(v = T.X) Q<>() { } : null); } }
class Q<X> { }  @Target(ElementType.TYPE_USE) @interface An { java.lang.String v(); }
```

| | `T.X` の答え |
|---|---|
| javac | 局所クラス `T` の `X` |
| Orion(対象)と `774be846` | 決めない |
| `578a03a9`・`5f46ecaf`・`f04bfccf`・`b3abf4ec` | 局所クラス(4 版とも正しい) |

- **根拠が無い理由**: 同じファイルの `java.lang.String X = "s"` が、`java.lang.String` が JDK の型だと示しています。`java.java`・`String.java` などを 8 通り変えても、javac は別の答えを受理しません。
- **同じ種類**: import していない `enum String` の中で要素の型を `String` と書いた形も、根拠なく決めません。
- **件数**: `r3.py` で 212 本・名前 356(うち 104 は `5f46ecaf` も正しい)。
- **原因**: 本物の `Target` を import で書くと規則が効きません。`fits` の `other` も、その enum を import できるかを見ていません。
- 型変数の後ろの名前は前回「数えない」と分けた種類ですが、これは新しく増えた分です。型変数を使わない形でも起きます。

#### R2(退行。`578a03a9` 比)
```java
static int i;  static final int q = 1;     // An は int v()
… var j = j = null; var q = switch (1) { case 1 -> i; case 2 -> j; default -> -1; }; M.f(b ? new @An(v = q) Q<>() { } : null); …
```

| | `q` の答え |
|---|---|
| javac | フィールド `q`(`M.f` が総称なら拒否する) |
| Orion(対象)・`774be846`・`5f46ecaf` | 決めない |
| `578a03a9` | フィールド(正しい) |
| `f04bfccf`・`b3abf4ec` | 誤り |

- **件数**: `sw.py` で 496 本。int / long だけの形が 140 本、自分のクラスだけの形が 53 本、残りは `Object`・`String` などを含む形です。`Object.java`・`String.java`・`Integer.java` を足しても答えは 1 つでした。
- **原因**: `switch` の値の種類が 2 つ以上で、見ただけで分からない値(`-1`、`i + 1`、`b ? 1 : 2`、`Object` の変数など)があると「無いことがある」とします。
- **判断の材料**: `578a03a9` は、同じ形の別の入力 1,280 本で wrong です(W2 の誤った規則で当たっていた面があります)。

### 2. 残った「決めない」の判定

**`f04bfccf` 比の 105 個(親が別ファイルの匿名クラス)**

| 判定 | 個数 | 形 |
|---|---|---|
| 決めないのが正しい | 74 | `-k`、`"" + k`、`k`、`!k`、`k + E.X`、`(b ? k : 1) + 1`。親が同名の注釈 `An`(要素の型が違う)や `E`・`b` を持つと、両方受理される |
| **このファイルだけで決まる(F1)** | **31** | `(k).x`、`(k + 1).x`、`k.x`、`k.k`、`{ k.x, k }`、`{ "a", (int) k + k }` |

- 74 個のうち約 8 個は、同じ形の手書きの例での確認です。
- F1 は条件どおりなら違反です。ただし `f04bfccf` は親を見ずに局所変数へ結んでいるだけで、同じ形の `v = k` では別ファイルしだいで wrong になります。`5f46ecaf` 以降の全版が決めていません。扱いは司令塔が決めてください。

**同じ性質の別の形(F2)**: `static final boolean q = !Out.b; … final int q = 2; … v = 1 / q`。答えは局所変数だけですが、割り算だと「ありえる」になります。`f04bfccf`・`b3abf4ec` だけが正しく、乱数で 2 個です。

**`578a03a9` 比の 18 個(型を書かないラムダの引数)**: 決めないのが正しいです。`j::m` を渡す形、`new Cg<>(1, q -> …)` の形とも、別ファイルのメソッドを変えて両方受理される対を作りました。`List.of(j::m).forEach(…)` の 1 個だけは JDK のメソッドしだいで、「JDK を読まない」決まりの種類です。

**gen18〜23(Maker の種と私の種を合わせて判定)**
- `5f46ecaf` 比の 28 個: 名前 23 個は全部、型変数の後ろの名前(前回「数えない」とした種類)。`captured` 5 個のうち 2 個は根拠あり、3 個は決められませんでした。
- `f04bfccf` 比: 多くは根拠あり。`java.io.ObjectStreamConstants` を親に持つ 11 個は JDK の決まりの種類。
- 根拠も反証も見つからなかったもの: 名前 約 20 個(gen18〜20 の 19 個と `u311_1039`)と、`captured` 約 30 個。

### 3. 特に確かめること

- **`java_untyped.py`**: 自分の式の生成器と自作の道具で、67,000 本(受理は約 1/3)を javac の型と比べました。
  - 型が無いのに「ある」としたものは 0。
  - 逆向きは最後の 35,000 本で 190 個。内訳は、メソッドしだい(`j::m`、ラムダの引数)と `switch` の値の種類(R2)でした。`? :`・代入・キャスト・呼び出しでは出ていません。
- **入れ物 15 種 × 宣言の形 9 種**(134 本): wrong 0、根拠の無い「決めない」0。
- **正解役の道具**: 新旧を 5 組、受理 約 1,460 本で比べました。変わったのは 6 本だけで、全部、前の版では途中で切れていた行が足されたものです。消えた行・変わった行は 0 でした。
- **`check_java_names.py`**: 差分を読んだだけで、新旧の実行での比較はしていません。`nothing` は javac の答えが `-` の名前だけを外し、注釈への要素の追加は事例を受理させるためのものです。

### 4. 測った集合

| 集合 | 本数 | 結果 |
|---|---|---|
| 古い集合(169 組、`578a03a9` とグラフを比較) | 148,757 | 変化 0、例外の数も同じ |
| gen18〜23(種 501〜503) | 19,274 | wrong 0、`578a03a9`・`774be846` からの退行 0 |
| **gen25**(型の無い変数からもらう式) | 13,000 | wrong 0、`578a03a9` 比の退行 29 個 |
| **gen26**(`java.lang` と同名の型の全部の道) | 8,000 | wrong 0、`578a03a9` 比の退行 4 個(R3) |

- 乱数の合計は 40,274 本、受理 7,850 本・21,014 組、名前 約 28 万個です。
- gen25 の退行 29 個の内訳は次のとおりです。
  - 名前 8 個: `j::m` の 6 個と `switch` の 2 個。この 2 個は R2 と同じ仕組みですが、1 個ずつの根拠は確かめていません。
  - `captured` 21 個: 上の名前に付いたものと、javac が本体を捨てたもの。
- gen26 の `5f46ecaf` 比の退行は全部、型変数の後ろの名前です。`f04bfccf` 比のうち 25 個は、根拠を見つけられませんでした。

### 5. 性能

長い代入の連鎖、`var` 2,000 個の連鎖と相互参照、`? :`、`switch`・ラムダ・`new Q<>` の入れ子などを 4 版で比べました。最大は「`var` 2,000 個の相互参照」の 2.97 秒(`578a03a9` は 2.93 秒)。`var` の入れ子 400 段は 0.42 秒で前の版と同じです。

### 6. 事例と変異

- 自分の変異 127 種(新しい 50 と、前回から当てはまる 77)のうち、35 種を見逃しました。新しい 50 種では 19 種です。
- 見逃した変異の先頭 約 20 種を乱数で測ると、次の 3 種は受理されるプログラムで wrong を作りました。事例に足す必要があります。
  - `switch` の型の分からない値が 2 つ以上のとき「型がある」とする
  - `try` の中の `yield` を見ない
  - ループの中の `yield` を見ない
- 残り 約 15 種は、時間の都合で途中で止めました。
- W3・R2・R3 の形も事例にありません。

### 7. 仕様 §6.2

- **誤り**: 「`java.lang.annotation.` で始まる注釈が付いていれば、`java` はパッケージ」(W3)。
- **足りない**: 本物の `Target` を import した形(R3)。
- 式と型の表は、試した範囲で javac と合っていました。

### 8. Maker の申告との照合

- **合っていた**: W1・W2・R1 の元の例、`var` の入れ子の速さ、型が無いのに「ある」0、古い集合の変化 0、ラムダの引数 18 個の判定。
- **違っていた**:
  - wrong 0(W3)。
  - 根拠を示せないものは 105 個、という申告。74 個には根拠があり、逆に R2・R3 が申告に無い。
- **確かめなかった**: 全 JDK、pytest、公式の変異 428 種(司令塔の測定を採用)、要素の型 × 値の 4,332 組、`effectively_final` の差 2 個、21.0.2 以外の javac。

### 9. 直し方の案(試作はしていない)

- **W3**: `java` を単一・オンデマンドの import や自分の型が入れうるときは、注釈があっても決めない。
- **R3**: 候補の値が、`java.lang.String` と書いた定数の文字列なら、その型は JDK の `String` に決まる。`other` は、その enum が要素の型の場所から見えるときだけ認める。
- **R2**: `kind` を広げ、基本型の演算、`? :`、書いた型が分かる変数、このファイルのクラスの親子関係を見る。

### 10. 再実行

場所は `/home/user/ckja1h/new8/`(説明は `README.md`、記録は `log/`)。
```
cd /home/user/ckja1h/new8; . ./env.sh
python uniq.py out/w3.b 30; python off.py sx/w3/p/A.java   # W3
python r3.py; python uniq.py out/r3.b 14                   # R3
python sw.py; bash w8.sh out/sw.b                          # R2
python mn.py; python uniq.py out/mn.b 12                   # 最小例
python ground6.py out/g8_ma.txt out/g2_ma.txt /home/user/ja1h-work/out/gen24_31?.b   # 105 個の根拠さがし
```
固定した木と古い 5 本の木に、追跡ファイルの変更はありません。commit と push はしていません。`new8` に残したのは約 140 MB です。
