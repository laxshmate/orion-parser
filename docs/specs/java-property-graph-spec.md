# Java 属性つき統合グラフ 仕様書(案)

状態: **案**(2026-12-24)。段階 V0(位置)と JA1(宣言と 1 ファイルの名前解決)を実装した。JA1 で確かめて決めた所は [JA1] と書く。司令塔とユーザの確認で確定する(決めていない点は §17)。
対象: `src/orionparser/languages/java` の自作パーサが出す AST。
C の仕様 [c-property-graph-spec.md](c-property-graph-spec.md)、Python の仕様
[python-property-graph-spec.md](python-property-graph-spec.md)、JavaScript / TypeScript の仕様の案
[javascript-property-graph-spec.md](javascript-property-graph-spec.md) と同じ枠組み(ノード種別・辺の層・図の共通形・描画)を使う。
ここには Java で違う点を書く。

文中の印:

- **[確認]** この案を書くときに自分で動かしたか、コードを読んだこと。Java の道具はすべて固定版(OpenJDK 21.0.2+13 の `javac` / `javap` / `java`)。
  条件と、何本で試したかは §16.1。**ほとんどが数行の自作の例**で、コーパス全体では流していない。
- **[文書]** リポジトリの文書の記載。再実行していない。
- **[案]** これから決めること・推測。印の無い規則も案であり、実装と検査で確かめるまで正しいとは言わない。
- `JLS §x` は Java Language Specification, Java SE 21 Edition の節番号(節番号と題は固定版のページで照合した [確認])。
  `JVMS §x` は Java Virtual Machine Specification の節番号(手元に無く、照合していない)。

## 1. 目的と原則

C / Python / JavaScript と同じ。ソースを 1 つの属性つきグラフ(`networkx.MultiDiGraph`)にし、コールツリー・フローチャート・DFD・
クラスの関連図をそのグラフのビューとして出す。

1. 関係は辺、固有の値は属性。式は演算子 1 つを 1 ノード。
2. 全ノードが元ソースの `file` と `line` と `col` を持つ。ソースに書かれていない宣言(既定のコンストラクタなど)は、
   `implicit=True` を付けて、それを生んだ宣言の位置を持つ。
3. 解けないものは解けたと言わない。辺は確定(`direct`)・候補(`candidate`)・未解決(`unresolved`)に分ける(§5.3)。
4. **コンパイル時に決まること**(名前・型・選ばれたメソッドの宣言)と、**実行時に決まること**(実際に走るメソッド)を混ぜない。
   前者は `ref` 層と `type` 層、後者は `call` 層に置く(§9.1)。前者は `javac` が全部の答えを持つので、差 0 を求められる。
5. パーサの AST の形は変えない。追加情報は AST の外に持つ。
6. C・Python・JavaScript のグラフ・図・キャッシュ・CLI の出力は変えない。
7. 「完成」の基準: 正解役が受理するコードを正しくグラフと図にし、構文エラーの位置を正解役と合わせるまで。意味の誤り
   (型の不一致、未初期化、到達しない文など)の拒否の一致は範囲に入れない(後から足す)。

## 2. 範囲

### 2.1 対象の版

| 対象 | 版 | 正解役 |
|---|---|---|
| 言語 | Java SE 21。プレビュー機能は対象外(§17 D7) | OpenJDK 21.0.2+13 の `javac` |
| 標準ライブラリの宣言 | Java SE 21 の JDK(扱いは §17 D3) | 同じ JDK |

プレビュー機能の無名変数 `_`、無名クラス(最上位の `void main()`)、文字列テンプレートは、`javac` も Orion も拒否する [確認: 4 例]。

### 2.2 入力の種類

| 入力 | JLS | グラフ |
|---|---|---|
| 通常の単位(`*.java`) | §7.3 | `File` と、最上位の型ごとの `Type` |
| `package-info.java` | §7.4.1 | `File(unit_kind=package-info)`。`package` の注釈と文書コメントだけ |
| `module-info.java` | §7.7 | `File(unit_kind=module-info)` と `Type(category=module)`(§10.5) |
| 1 つのファイルに複数の最上位の型 | §7.6 | `Type` を並べる。ファイル名と違う名前の型は `auxiliary=True` |

拡張子は `.java` だけ。`.class` と `.jar` は入力にしない(参照する宣言の出どころとしての扱いは §17 D3)。文字コードは UTF-8
(今のパーサと同じ。`javac` の `-encoding` に当たる指定は持たない)。

### 2.3 出力

- グラフ(メモリ上の `MultiDiGraph` とキャッシュ)、図(`calltree` / `flowchart` / `dfd` / `classgraph` を
  `json` / `mermaid` / `dot` / `svg`)、一覧(`json` / `csv` / `tsv` / `markdown`)。
- CLI は `graph` / `list` / `analyze` を同じ引数で使う。`--lang` に `java` を足す。
- 今は、`graph` が「対応していない言語」で終了コード 1、`analyze` は中身が空の結果を終了コード 0 で返す [確認]。後者は共通の土台の
  作業で明示のエラーにする(この仕様の前提)。

### 2.4 構文エラー

- 正解役は `javac` の**構文解析の段**(`JavacTask.parse`)の最初の診断。比べるのは受理 / 拒否と、最初の誤りの位置(元のファイルの
  UTF-16 のオフセット)。文言は比べない。
- 今は位置が合っていない: 両者が拒否するもののうち、拒否の台帳で一致 37・不一致 26、langtools で一致 6・不一致 3 [文書]。
  典型は、`javac` の「`;` が必要」が直前のトークンの終わりを指し、Orion は次のトークンを指すもの。
- **代入とインクリメントの対象**(V0 で直した): `(x) = 4;`、`(a[0]) += 1;`、`(this.x)++` を受理する。JLS §15.8.5 は「括弧の中が変数を
  表すなら、括弧つきの式もその変数を表す」と書く(§15.26 の文法の `LeftHandSide` には括弧の形が無い)。AST では、括弧は今までどおり
  `ParenthesizedExpression` のノードで残る(`javac` の `PARENTHESIZED` と同じ形)。
  - 対象になるのは、括弧を外した中身が `NameExpression`・`MemberAccess`・`ArrayAccess` の式だけ。`(f()) = 1`、`(x + 1)++`、`f()--` は、
    `javac` では構文解析を通って**属性づけの段**で拒否される(`unexpected.type`。`this` と `T.class` は `cant.assign.val.*`、ラムダは `unexpected.lambda`、
    メソッド参照は `unexpected.mref`)[確認]。
    構文だけで判定できるので、Orion は解析で拒否する(`=` は前から。`++` / `--` は V0 から)。
  - 確認の道具は `check_java_targets.py`(1,691 例。`javac` の属性づけまでの結果と比べる)。
- **`javac` の構文解析に合わせた所**(確認の道具は `check_java_shapes.py`。形と置き場所の組み合わせ 3,567 例の受理 / 拒否を `javac` に聞く):
  - 受理する: 型引数か `[]` で終わる型・注釈のある基本型のキャストは、後ろが何でもキャスト(`(A<B>) @X C::d`、`(Comparable<Integer>) +1`)。
    `(A) @X C::d` は `javac` が拒否するので拒否。record パターンの前の `final`(`case final B(int a)`。JLS §14.30.1 の文法には無い)。AST では
    `RecordPattern` に `modifiers: ["final"]` が付く(書いたときだけ)。
  - 拒否する: 明示の型引数の中のワイルドカード(`f.<?>m()`、`new <?> A()`、`A::<?>m`、`<?>this()`。JLS §8.8.7.1、§15.9、§15.12、§15.13 も誤りとする)、
    注釈つきメソッド参照を、名札・注釈の値の先頭と、`::` 以外の後ろ(`case @X B::c:`、`@Z(@X B::c)`、`@X B::c.x`。どれも意味を持たない)に置いたもの、
    `throws A<B>`(文法 §8.4.6 には合うが、総称クラスは `Throwable` を継承できない = §8.1.2 ので、正しいプログラムにならない)。
- **`javac` と JLS の食い違い**(JLS では正しく、`javac` 21.0.2 の構文解析だけが拒否する。Orion は受理する)[確認]:

| 形 | JLS | `javac` | 証拠 |
|---|---|---|---|
| `; record A() { }`(余分な `;` の後ろの、最初の宣言の record。修飾子が付いても同じ) | §7.6 の `;` は宣言の 1 つ | `extraneous.semicolon`。最初の宣言が識別子で始まるとモジュールの宣言かを調べ、その枝で `;` を誤りにする | `; class A { }` と `class Z { } ; record A() { }` は受理する |
| `case B(final int a) ->`、`case B<C>.D(int a) ->`、`case B<C>.D d ->`、`case B<C>[] d ->` | §14.30.1 | `illegal.start.of.expr` など。`case` の後ろがパターンかを決める先読み(`analyzePattern`)が、`final`・`>` の後ろの `.` と `[` であきらめて式と見る | 同じパターンを `instanceof` の後ろに書くと受理する。`case B(int z, final int a)` のように、先に束縛が 1 つ見えれば受理する |
| `a.@X B::c`、`a.@X B<C>::c`(名前の途中に注釈がある型のメソッド参照) | §15.13、§4.3 | `expected` | 同じ型を変数の型やキャストに書くと受理する |
| `yield @X A::i;`、`yield @X A<B>::i;`(注釈つきメソッド参照で始まる `yield` 文。switch 式の中)[JA1b] | §14.21、§15.13 | `illegal.start.of.expr`。`yield` の後ろが `@` だと `yield` 文と見ないため [推測] | `yield (@X A::i);` のように括弧に入れるか、`return @X A::i;` と書くと受理する |

- `(int) x -> x`(§15.16)と `f.<int>m()`(§4.5.1)は、文法に合わず `javac` も属性づけで必ず拒否するので、解析で拒否する(`javac` の構文解析は通す)。
- **`javac` が属性づけで拒否する入力** [JA1b]: 構文解析を通れば(`int x; int x;`、存在しないラベルへの `break a;`、循環する継承など)、Orion もグラフを作り、例外に
  しない。意味の誤りは検出しない(後の段階)。このとき `validate_java_graph` は問題を返しうる(`int x; int x;` なら「two variables 'x' in one scope」)し、名前の
  行き先に正解は無い。「問題 0」「違う宣言 0」は、`javac` が属性づけまで受理する入力について求める。
- UTF-8 でないバイトは、`javac` と同じく誤り。`analyze_file` は「何行何桁: unmappable character」の失敗を返す。
- 寛容モード(壊れた所を飛ばす)は Java に無い。それまで、構文エラーのあるファイルはグラフを作らず、位置つきで失敗する。

## 3. 構成

```
src/orionparser/graph/
  java_model.py    語彙(model.py に無いものだけ)と validate_java_graph [JA1]
  java_builder.py  AST → 統合グラフ(スコープ、ノード、ref)。入口は build_java_graph(source, path=…, tree=…) [JA1]
  java_reach.py    名前の規則が要る流れだけ: パターン変数の範囲、正常に終わるか、確定未代入 [JA1]
  java_constant.py 定数式の値(JLS §15.29) [JA1]
  java_types.py    型の表現、部分型、メンバの探索、式の型、メソッドの選択
  java_library.py  ソースの無い型の宣言(§17 D3)
  java_flow.py     cfg と dfg
  java_project.py  複数ファイルの結合
  java_views.py / java_lists.py / java_cache.py
tools/conformance/
  JavaAttrOracle.java、JavaFlowOracle.java、JavaStepOracle.java(§15)
  check_java_positions.py、check_java_graph.py ほか
tests/conformance/
  java_flow_cases/ java_call_cases/ java_projects/
```

ファイルの分け方は目安で、受け入れ基準ではない。

## 4. 入力の AST について確かめたこと

グラフの作り方に影響する、今の AST の性質。すべて [確認](`parse --json` で見たか、`members.py` / `pipeline.py` / `declarations.py` を読んだ)。

| AST の形 | 影響 |
|---|---|
| 全ノードが位置を持つ(V0 で付けた) | §5.2 |
| **名前や型が、ノードではなく文字列のまま入る欄が多い**: `implements: ["I"]`、`throws: ["E"]`、`catch` の `types`、`permits`、`NewClass.name`、型引数の無い `bounds`、注釈の `name`、`ThisExpression.qualifier`、`ClassLiteral.name`、`returnType: "void"` | 辞書でないので、ノードごとの位置では表せない。持ち主のノードの `ranges` に「欄 → 範囲」で持つ(§5.2) |
| 同じ欄が文字列と辞書の両方になる: `implements` は `["I", {"type": "Type", "name": "J", …}]` | 型の参照を読む入口を 1 つにして、そこで吸収する |
| 点つきの名前は文字列 1 つ: `NameExpression("a.b.f")`、`MethodInvocation(name="a.b.c.d", receiver=null)` | 分類(§6.5)が済むまで、どこまでが変数・型・パッケージか分からない。グラフでは部分ごとに `Use` / `Ope(Member)` に開く。部分ごとの範囲は `ranges.name` にある(間に空白とコメントを書ける: `a . /*c*/ b`) |
| 同じ呼び出しでも、明示の型引数があると受け手が分かれる: `A.<U>s(u)` は `receiver=NameExpression("A"), name="s"` | 上と同じ所で吸収する |
| `a.b` は `NameExpression`、`this.a` と `f().a` は `MemberAccess` | 同上 |
| 匿名クラスは `NewClass` に `members` の**欄があるか**で決まる(空の本体 `new X() {}` は `members: []`) | 値の真偽で判定しない |
| 匿名クラスと enum 定数の本体は、辞書でなくメンバの並び | クラス本体の範囲を持つノードが無い。波括弧の範囲は `ranges.members`(匿名クラス。名前のある型も同じ)と `ranges.body`(enum 定数)にある |
| `case A: case B: 文` の 2 つのラベルは 1 つの `SwitchGroup` の `labels` にまとまる | 名札ごとに `Sel(case)` を作る |
| `SwitchRule` の `body` は、式・`Block`・`ThrowStatement` のどれか(式文で包まない) | 文か式かは、外側が `SwitchStatement` か `SwitchExpression` かで決まる |
| ラムダの `body` は式か `Block` | `type == "Block"` で分ける |
| `ForStatement.init` は、宣言(辞書)か式の並び | 両方を読む |
| パターン変数・拡張 `for` の変数・ラムダの引数が、どれも `Parameter`(型を書かないラムダの引数は `InferredParameter`) | `Var.decl_kind` は親で決める |
| 可変長引数は `variadic: true`(`parameterType` は要素の型)。`int f()[]` や `int a[]` の次元は `dimensions` に分かれる | 型は両方を足して作る |
| コンパクトコンストラクタは引数を持たない | 引数は record の成分から作る(JLS §8.10.4) |
| 修飾子は書かれたものだけ | 暗黙の修飾子(インターフェースの `public` / `abstract` / `static`、record の `final` など)は規則で足す |
| `ParenthesizedExpression` が残る | 範囲と複雑度に影響しない。cfg・dfg では透過 |
| 注釈は書かれた形のまま(`MarkerAnnotation` など) | 値は式として扱う |
| コメントは AST にもトークンにも残らない | `doc`(文書コメントの 1 文目)は、宣言の `docRange` の範囲から読む(§5.2) |

## 5. ノード

共通属性は JavaScript と同じ(`kind`, `file`, `line`, `col`, `end_line`, `end_col`, `text`, `range`)に、名前を持つ宣言と使用は
`name_range` を足す。`variants`・`from_macro`・`in_system_header` は持たない。

| kind | Java での意味 | 固有の属性 |
|---|---|---|
| `File` | ソース 1 つ | `path`, `package`, `unit_kind`(`ordinary`/`package-info`/`module-info`), `module`(属するモジュール名。分かるとき) |
| `Func` | メソッド、コンストラクタ、ラムダ、初期化子。§5.1 | `name`, `qualname`, `signature`, `func_kind`, `is_definition`, `implicit`, `modifiers`(書かれたもの), `flags`(暗黙を足したもの), `is_static`, `is_abstract`, `is_default`, `is_varargs`, `ret_type`, `throws`, `annotations`, `doc`, `complexity` |
| `Type` | クラス、インターフェース、enum、record、注釈型、型変数、モジュール | `name`, `qualname`, `binary_name`, `category`(`class`/`interface`/`enum`/`record`/`annotation`/`type-param`/`module`), `nesting`(`top`/`member`/`local`/`anonymous`), `is_static`, `flags`, `sealed`(`sealed`/`non-sealed`/`final`/空), `annotations`, `doc` |
| `Var` | 変数。§5.4 | `name`, `role`, `decl_kind`, `type`, `declared_type`(書かれた綴り。`var` なら `var`), `is_final`, `effectively_final`, `constant`(定数変数の値), `param_index`, `is_varargs` |
| `Block` | 本体・ブロック。スコープを作るものは `scope_kind` | `depth`, `scope_kind` |
| `Sel` | 選択 | `type`(`if`/`switch`/`case`/`default`/`try`/`catch`/`finally`), `form`(`arrow`/`colon`), `is_expression`(switch 式), `has_guard`, `exhaustive` |
| `Loop` | 反復 | `type`(`for`/`for-each`/`while`/`do`) |
| `Jump` | 飛び越し | `type`(`return`/`break`/`continue`/`throw`/`yield`), `label` |
| `Label` | ラベル(C と共用) | `name` |
| `With` | try-with-resources の資源 1 つの入口と出口(Python と共用) | `part`(`entry`/`exit`), `how` |
| `Stmt` | ほかの種類でない文 | `type`(`assert`/`synchronized`/`empty`) |
| `Ope` | 演算子 1 つ | §5.5 |
| `Call` | 呼び出し | `callee_name`, `call_kind`(`method`/`new`/`this`/`super`/`implicit`), `resolved`, `dispatch`(§9.2), `phase`(§9.4), `conditional`, `reason` |
| `Use` | 名前の使用 | `name`, `access`, `space`(`value`/`type`/`package`/`module`), `conditional`, `constant` |
| `Num` / `Str` | 定数。数・文字・真偽・`null` は `Num`、文字列・テキストブロックは `Str` | `raw`, `value`, `type` |
| `Import` | `import` 宣言 | `form`(`single`/`on-demand`/`static`/`static-on-demand`), `name`, `unused` |
| `Unresolved` | ソースの中に無い相手、または解けなかった対象 | `name`, `what`(`callee`/`type`/`symbol`/`module`), `reason`, `external`, `fqn`, `origin`(`jdk`/`classpath`/`unknown`) |
| `Entry` / `Exit` | 本体の入口・出口。例外の出口は `Exit(how=raise)` | — |

**JA1 で作るもの** [JA1]: `File`・`Func`・`Type`・`Var`・`Block`・`Use`・`Unresolved` と、名前に関わる `Ope(This / Super)`・`Label`・`Jump`(ラベルつきの
`break` / `continue` だけ)。`Import`・`Call`・`Sel`・`Loop`・式のノードは JA2〜JA4。属性のうち `flags`・`sealed`・`is_abstract`・`is_default`・
`annotations`・`doc`・`complexity`・`Var.type` はまだ無い(書かれた修飾子は `modifiers`、書かれた型は `declared_type`)。書かれていない宣言(§5.1 の
`implicit` の `Func`)も JA2。`Block` は波括弧の本体とスコープを作る文(§6.2)だけで、`scope_kind` を必ず持つ。

新しい種類は足さない(`Import`・`Stmt`・`With` は Python の追加分)。JDK の `String.length` のような外の相手は、位置を持てないので
`Func` にせず、`Unresolved(external=True, fqn="java.lang.String#length()")` をプロジェクトに 1 つずつ作る。「未解決」ではなく
「ソースが無い」ことを `reason` で区別する。

### 5.1 `Func` の種類(`func_kind`)

| `func_kind` | 例 | 補足 |
|---|---|---|
| `method` | `void m() {}`、`abstract void m();`、`native void m();` | 本体が無ければ `is_definition=False`、cfg は無い |
| `constructor` | `C(int a) {}` | |
| `compact-constructor` | `record R(int a) { R { … } }` | 引数は成分から。本体の終わりで、全部の成分をフィールドへ書く(JLS §8.10.4.2)→ `Exit` の前に透過でない節点を 1 つ(`implicit=True`) |
| `lambda` | `x -> x + 1` | どの関数型インターフェースになるかは `type(relation=function-type)`(§11) |
| `static-init` | `static int a = f(); static { … }` | **1 クラスに 1 つ**。`static` のフィールドの初期化子と `static { }` を、書かれた順につないだもの(JLS §12.4.2 の手順 9) |
| `instance-init` | `int x = f(); { … }` | **1 クラスに 1 つ**。同じく書かれた順(JLS §12.5 の手順 4) |
| `annotation-element` | `int value() default 1;` | `is_definition=False` |

初期化子を 1 つにまとめるのは、書かれた順に続けて実行され、途中の例外が残りを飛ばすため。`javac` もこの形にする: `static` は
`<clinit>` 1 つ、インスタンスの分は `super(…)` を呼ぶ各コンストラクタの `super(…)` の直後に写しが入り、`this(…)` を呼ぶ
コンストラクタには入らない [確認: フィールド、`{ }`、フィールドの順で写っていた]。定数変数(JLS §4.12.4)の `static final` の初期化子は
`<clinit>` に命令が出ないので `no_code=True`。

**書かれていない宣言**(`implicit=True`)も `Func` にする。呼び先・上書きの相手になるため。cfg は作らない。

| 作るもの | 根拠 |
|---|---|
| 既定のコンストラクタ | JLS §8.8.9。匿名クラスは §15.9.5.1 |
| record の正規コンストラクタ(書かれていないとき)、成分ごとの読み出しメソッド、`equals` / `hashCode` / `toString` | JLS §8.10.3、§8.10.4 |
| enum の `values()` / `valueOf(String)` | JLS §8.9.3 |

`javac` の木は、既定のコンストラクタ・正規コンストラクタ・その中の `super()` を実際のノードとして足す(位置はクラスのもの)[確認]。

### 5.2 位置

- `line` は 1 始まり、`col` は 1 始まりの文字数(コードポイント)、`end_col` は最後の文字の位置(ほかの言語と同じ)。行の終わりは CR・LF・CRLF
  (JLS §3.4。ユニコードエスケープで書いた改行は行を分けない)。タブは 1 文字。
- `range` は元のファイルの UTF-16 のオフセット(終わりを含まない)。`javac` の `SourcePositions` と同じ単位 [文書]。ユニコード
  エスケープ(`\u0041`)は展開前の位置。
- `javac` の桁はタブを 8 桁に広げる [文書] ので、突き合わせはオフセットで行う。

AST での持ち方(`src/orionparser/languages/java/positions.py`)。足すのは次のキーだけで、ノードの種類とほかのキーの値は変えない。

| キー | 付く所 | 値 |
|---|---|---|
| `range` | 全ノードと、`type` の無い 2 種類の辞書(型の `segments` の要素、注釈の `name = value`) | `[始まり, 終わり]`(UTF-16)。JavaScript の AST と同じ形 |
| `loc` | `range` と同じ所 | `{"line", "col", "end_line", "end_col"}`。`col` は 1 始まり(JavaScript の `loc` の `column` は 0 始まりなので、名前を分けた) |
| `nameRange` | 宣言(型・メソッド・コンストラクタ・変数・引数・型変数・enum 定数・record の成分・注釈の要素)、ラベルつきの文、注釈の `name = value` の名前、型の `segments` の要素、パッケージ・モジュール・import(点つきの全体)、受け手の引数(`A.this` の全体) | `[始まり, 終わり]` |
| `ranges` | 文字列・個数・ただの並びで持つ欄がある所 | `{欄: 範囲}`。形は次の表 |
| `docRange` | 文書コメントのある宣言(型・メンバ・enum 定数・パッケージ・モジュール・局所の型)とコンパイル単位 | `[始まり, 終わり]`(`/**` から `*/` まで) |

`ranges` の値の形:

| 欄 | 形 |
|---|---|
| 名前 1 つ: `name`・`qualifier`・`label`(`break` / `continue`)・`target`(`this` / `super`)・`returnType`(`void`)・`elementType` | 部分ごとの範囲の並び。`a.b.c` は 3 つ、`x` は 1 つ |
| 並び: `extends`・`implements`・`permits`・`throws`・`bounds`・`types`・`targets`・`implementations`・`modifiers` | 要素と同じ数の並び。文字列の要素は名前 1 つと同じ形、ノードの要素は `null`(ノード自身が持つ)。全部がノードなら欄ごと省く |
| `dimensions` | `[]` 1 組ごとの範囲の並び |
| `members`・`body`(波括弧)、`diamond`(`<>`)、`variadic`(`...`)、`onDemand`(`*`)、`static`、`open` | 範囲 1 つ |

範囲の決まり: ノードの範囲は、その構文の最初のトークンから最後のトークンまで。文と宣言は `;` を含む。`for` の頭の宣言と `try` の資源は `;` を含まない。
`VariableDeclarator` は名前から初期化子まで。`if (c)` の条件の式は括弧を含まない。`<>` は型のノードに含む。コンパイル単位は最初のトークンから最後の
トークンまで(トークンが無いファイルはファイルの終わりの空の範囲)。位置は、解析中はノードに入れず横の表に持ち(ノードどうしを比べる
アクションがあるため)、解析の後で付ける。

文書コメントは `javac` が結ぶものに合わせる: 宣言の最初のトークンの前にある最後の `/** */`(`/**/` も `javac` は文書コメントと数える [確認])。
修飾子の後ろのものは数えない。`int a, b` の 1 つは両方のもの。ファイルの先頭のものは、パッケージかモジュールの宣言、`import` が無ければ
最初の型(前に余分な `;` があっても)、あればコンパイル単位のもの。

API は既定で位置を付ける(`parse --json` にも出る。JavaScript と同じ)。`JavaPipeline(positions=False)` は付けない。`without_positions(tree)` は位置のキーを
除いた写しを返す。

### 5.3 確度

定義は JavaScript の仕様(§5.3)と同じ。

| 値 | 定義 |
|---|---|
| `direct`(確定) | **言語仕様が保証する**。`ref` 層では「その名前・その呼び出しが指す宣言」、`call` 層では「その場所が実行されて本体に入るなら、必ずその本体」 |
| `candidate`(候補) | なりうる相手として根拠を示せる。`basis`(根拠)と `complete`(候補の集合が閉じているか)を付ける |
| `unresolved`(未解決) | 相手がソースに無いか、決められない。`Unresolved` へ結び、`reason` を書く |

`basis` の値: `override`(上書き)、`functional`(ラムダ・メソッド参照が関数型インターフェースの実装になる)、`overload`
(多重定義を絞れなかった)、`argument`(引数として渡した)、`implicit`(式の無い呼び出し)。

保証は「コンパイルした全部のクラスを、同じ組で実行する」ことを前提にする。リフレクション、バイトコードの書き換え、別の版の
クラスとの差し替え(JLS §13)は考えない。この前提は利用者に見える所(README)に書く。

### 5.4 `Var`

| 属性 | 値 |
|---|---|
| `role` | `local` / `param` / `field` / `enumerator`(enum 定数)/ `component`(record の成分) |
| `decl_kind` | `local` `param` `lambda-param` `catch` `resource` `for` `for-each` `pattern` `field` `static-field` `enum-constant` `record-field` |
| `is_final` | `final` と書いたもの、言語が決めるもの(インターフェースのフィールド、enum 定数、record の成分のフィールド、`try` の資源、型が 2 つ以上の `catch` の引数) |
| `effectively_final` | JLS §4.12.4。`final` でない局所の変数と引数だけ。本体の無いメソッドの引数には付けない |
| `constant`、`constant_type` | 定数変数(`final` で、初期化子が定数式)の値と型(JLS §4.12.4、§15.29)。整数・真偽・文字列はその値、`char` は 1 文字、`float` / `double` は Java が書く文字列(`1.0E10`、`NaN`) |
| `effectively_final_undecided`、`constant_undecided` | ファイルの外の定数で決まるので、まだ言えない(値の属性は付けない) |
| `captured_undecided` | 内側のクラスかラムダに、この変数かもしれないが決めていない使用がある(`captured` は付けない)[JA1b] |
| `component` | record の成分のフィールドから、成分の `Var` の ID |
| `captured` | ラムダか内側のクラスから使われる |

record の成分 `int a` は、`Var(component)`・`Var(record-field)`・読み出しの `Func(implicit)`・正規コンストラクタの引数の 4 つに
なる(JLS §8.10.3)。`component` を代表にし、ほかは `type(relation=derived-from)` で結ぶ。
JA1 では `component` 属性で結ぶ。コンパクトコンストラクタの引数は `implicit=True` で、位置は record の頭の成分のもの(`Func` の範囲の外になる)。

細部 [JA1]:

- **実質的 final** [JA1b で書き直し]: JLS §4.12.4 は、初期化子の無い変数は「代入のたびに、その前で確定未代入で、かつ確定代入でない」、初期化子のある変数・引数・
  パターン変数などは「二度と代入しない」と分ける。`javac`(`Flow.AssignAnalyzer`)は区別せず、**全部の変数を「代入の前で確定未代入か」だけ(JLS §16)で決め、
  初期化子も代入の 1 つに数える**。`javac` に合わせる(`java_reach.py` は `AssignAnalyzer` の状態の持ち方をそのまま写す)。差が出る所(`e` = 実質的 final)[確認]:

| 形 | JLS | `javac` | 理由 |
|---|---|---|---|
| `case 1: int a = 1; case 2: a = 2;` | 違う(§4.12.4) | `e` | 後ろの `case` の入口では確定未代入に戻る |
| `if (true) return; p = 2;`(定数の条件が切る所)、本体が最後まで行かない `for` の更新 `i++`、`if (switch (k) { default -> false; }) p = 2;` | 引数・初期化子つきは違う | `e` | 到達しない所では全部の変数が空虚に確定未代入(§16) |
| `int q; while (c()) { if (false) { q = 1; } } q = 2;`(`for`・入れ子のループも同じ。**`do` と拡張 `for`、ループを `break` で抜けるもの**では違う) | 違う: 2 つ目の代入の前で確定未代入でない(§16.2.10) | `e` | ループの後ろの状態に、本体を 1 回目に見る前のものを使う。到達する代入なら 2 回目の検査で外れるが、到達しない代入は外れない |
| `if (false) { try { } catch (RuntimeException e) { p = 3; } finally { p = 3; } }` | 違う | `e` | 到達しない所での代入を、`finally` の入口の状態から引かない |

  次は `javac` も JLS も同じで、実質的 final で**ない**: `int x = (x = 1) + 1;`(初期化子の中で代入し、その後に初期化で代入する)、到達しない所での 2 回の代入
  `if (true) return; x = 1; x = 2;`。
- **捕捉** [JA1b]: `captured=False` は「捕捉する使用が無い」と言い切る。内側からの使用が決まらないとき(`void f(int p) { new Thread() { … p … }; }` の `p` は `Thread` の
  フィールドかもしれない。`lexical` がこの変数を指す使用、対象の型を求めていない `case p:`、範囲が決まらないパターン変数)、決まった捕捉がほかに無ければ
  `captured_undecided=True`。範囲が決まらないパターン変数への代入があるときは、`effectively_final` も同じく未決定。
- **定数**: `long >>> long` は JLS §15.29 では定数式だが、`javac` 21 は畳まない(ほかの組み合わせは畳む)。`javac` に合わせて定数にしない。
  定数になる名前は `x` と `型.x` だけ(`変数.x`・`this.x` はならない)。

### 5.5 `Ope.type`

`Assign`(`=`、宣言の初期化は `declared=True`)、`AugAssign`、`Update`(`++` `--`)、`Declare`(初期化子の無い宣言)、`Binary`、`Unary`、
`Logical`(`&&` `||`)、`Ternary`、`Cast`、`InstanceOf`、`Pattern`(`name` = `type` / `record`)、`Member`(`a.b`)、`Index`、`NewArray`、
`ArrayInit`、`ClassLiteral`、`MethodRef`(メソッド参照。実行しても呼び出しは起きない)、`This`、`Super`、`Concat`(文字列の `+`。
JLS §15.18.1)、`SwitchValue`(switch 式の値)。

### 5.6 qualname と ID

ID は `model.py` の `IdAllocator` の形をそのまま使う(`パス::qualname`、`パス::qualname#連番`、`#entry` / `#exit` / `#raise`、
`パス::@file`)。絶対パスは入れない。

| 入力 | qualname |
|---|---|
| `package p; class A { class B { } }` | `A`、`A.B`。パッケージは `package` に、完全な名前は `fqn`(`p.A.B`)に別に持つ |
| `void m(String s, int[] a, List<T>... l)` | `A.m(String,int[],List...)` |
| コンストラクタ | `A.<init>(int)` |
| 初期化子 | `A.<static-init>`、`A.<instance-init>` |
| ラムダ(`m` の中) | `A.m(int).<lambda>` |
| 匿名クラス `new Object(){ int h(){} }` | `A.m(int).<anonymous Object>`、そのメソッドは `A.m(int).<anonymous Object>.h()` |
| 局所クラス | `A.m(int).Loc` |
| enum 定数の本体 | `E.A.<body>` |
| フィールドの初期化子の中のラムダ | `A.<instance-init>.<lambda>` |

- 引数の型は**書かれた綴りから型引数・注釈・修飾を落としたもの**。多重定義が無くても必ず付ける(後から多重定義が増えても ID が
  変わらない)。消去後の型が同じ多重定義は書けない(JLS §8.4.2)が、`m(a.X)` と `m(b.X)` は綴りが重なるので `#2` を付ける。
- 図や一覧の指定(`--symbol`)は、`A.m` だけでもよい。候補が 1 つならそれ、複数なら Python と同じく最初のものと警告。
- 同じ qualname(ラムダ、匿名クラス)は `scope_key` の `#n` で分ける。`n` は**ソースに出てくる順**。
- `binary_name`(`A$1`、`A$1Loc`)は、番号を言語仕様が決めていない(JLS §13.1)ので、最上位と入れ子の型だけに付ける。匿名・局所の型は
  位置で突き合わせる。`javac` のラムダの番号(`lambda$n$3`)は書かれた順ではない [確認: 入れ子のラムダで内側が先]。
- 変数の ID は `パス::持ち主:名前`(`A:f`、`A.m(int):p`、`A.m(int)#2:x` = 2 番目のブロックの局所変数)。型変数は `A.<T>`・`A.m(int).<T>`。
  ほかのノードは持ち主の中の連番(`A.m(int)#3`。クラスの直下は `A#1`、型の外は `<file>#1`)[JA1]

## 6. 名前解決(`ref` 層)

### 6.1 辺にするもの・しないもの

JA1 で決めた形 [JA1]: 点つきの名前は、部分ごとに 1 つの `Use` にする(`Ope(Member)` は JA3)。`space` は `value` / `type` / `package` / `module` / `method` /
`ambiguous`。`method` は呼び出し・メソッド参照・注釈の要素の名前で、JA3 で `Call` などに置き換える。`ambiguous` は、変数・型・パッケージのどれかがファイルの
中では決まらない部分。パッケージとモジュールの `Use` だけは `ref` の辺を持たない(`fqn` に点つきの名前)。ほかの `Use` は必ず 1 本の辺を持ち、宣言へなら
`certainty=direct`、決めないなら `Unresolved` へ `certainty=unresolved`。`access` は表のほかに `element`(注釈の要素)・`import`・`bind`。

| 辺 | 属性 |
|---|---|
| `Use(space=value)` → `Var` | `access` = `read` / `write` / `readwrite`。ラムダや内側のクラスをまたげば `closure=True` |
| `Use(space=type)` → `Type` / `Unresolved` | `access=type`。型の名前、`static` のメンバの受け手、`new C`、`catch`、注釈、`C.class`、`C::m` |
| `Use(space=package)` | 辺は張らない(パッケージの宣言は 1 か所に決まらない)。`name` に完全な名前 |
| `Call` / `Ope(MethodRef)` → `Func` / `Unresolved` | `access=call` / `method-ref`。**コンパイル時に選ばれた宣言**(JLS §15.12.3)。§9.1 |
| 宣言の節点(`Ope(Assign)` / `Ope(Declare)` / `Func` / `Type`)→ `Var` | `access=bind` |
| `Ope(This)` / `Ope(Super)` | 辺は張らず、`binds_to`(どのクラスのインスタンスか)を持つ |
| `Jump(break lab)` → `Label` | 張らない。cfg の辺で表す(`javac` もラベルには要素を返さない) |

Java のフィールドの読み書きは、受け手の**宣言された型**だけで決まり、上書きされない(JLS §8.3、§15.11)。`Ope(Member)` から `Var(field)` への
`ref` は、受け手の型が分かれば `direct`。Python や JavaScript の `maybe-write` に当たるものは無い。

### 6.2 スコープ

| スコープ | 節点 | 入る宣言 | 根拠(JLS) |
|---|---|---|---|
| パッケージ | (プロジェクト) | 最上位の型。同じパッケージの全ファイル | §6.3、§7.3 |
| ファイル | `File` | import した型と `static` メンバ | §7.5 |
| 型 | `Type` | 宣言したメンバと**継承したメンバ**(フィールド・メソッド・型)、型変数 | §6.3、§8.2、§9.2 |
| メソッド・コンストラクタ | `Func` | 引数、型変数 | §6.3 |
| ラムダ | `Func(lambda)` | 引数 | §15.27.2 |
| ブロック | `Block(scope_kind=block)` | 局所変数・局所の型。宣言の位置より後だけ(自分の初期化子の中を含む) | §6.3 |
| 基本 `for` / 拡張 `for` | `Block(scope_kind=for)` | 先頭の変数 | §6.3 |
| `try` の資源 | `Block(scope_kind=resources)` | 後ろの資源と本体。`catch` / `finally` からは見えない | §6.3、§14.20.3 |
| `catch` | `Block(scope_kind=catch)` | 引数 | §6.3 |
| `switch` のまとまり | `Block(scope_kind=switch)` | 旧来の形は全 `case` で 1 つ。`->` の形は本体ごと | §6.3、§14.11 |
| パターン変数 | (節点なし) | 流れで決まる。§6.4 | §6.3.1、§6.3.2 |
| ラベル | `Label` | ラベルつきの文の中 | §14.7 |

- 変数・メソッド・型・パッケージ・ラベル・モジュールの名前空間は別。`a.a.a()` の 3 つの `a` は別のものを指せる。どの空間で引くかは
  §6.5 の分類で決まる。
- **クラスの頭(型変数の境界、`extends`、`implements`、`permits`、クラスに付く注釈)は本体と別のスコープ** [JA1、確認]。自分の型変数と、すぐ外のブロックで
  宣言された局所の型・変数が見え、本体のメンバは見えない。その次に `javac` は、**外側の型のメンバ(継承したものを含む)を、間のスコープ
  (メソッドの型変数、さらに外のブロックの局所の型)より先に**見る。JLS §6.4.1 の隠蔽の規則からは、近いほうの局所の型が隠すはずの形でも
  (`{ class L { } { class M extends L { } } }` で外側の型にメンバ `L` があるとき)`javac` はメンバを選ぶ。`javac` に合わせる。record の頭は本体のスコープ。
- **型の単純な名前を探す順** [JA1b、`javac` に 1 形ずつ聞いて確認]。型の本体を内側から 1 つずつ見る。1 つの本体の中では、(1) その中のコードの型変数と局所の型
  (内側のブロックから。最後にメソッドの型変数)、無ければその型自身の型変数、(2) その型が**自分で宣言した**メンバの型、(3) 継承したメンバの型。(1) と (2) の
  両方があるときは次のとおり:

| 使う所と形(`T` は (2) にもある) | `javac` が選ぶもの | JLS との関係 |
|---|---|---|
| 型の本体から、その型自身の型変数(`class A<T> { class T { } T t; }`) | メンバの型 | §6.4.1 のとおり |
| メソッド・コンストラクタの型変数、局所の型。間に `static` なものが無い(ラムダ、匿名クラス、内部クラスの中も同じ) | 型変数・局所の型 | §6.4.1 のとおり |
| メソッド・コンストラクタの**型変数**で、使う所との間に `static` なものがある: 局所の record / enum / interface の中(成分・頭・メンバ・その中のクラス)、局所クラス・匿名クラスの `static` のフィールド(型・初期化子・注釈)・メソッド(型・本体・注釈)・初期化子・入れ子の型の中 | **メンバの型** | §6.5.5.1 では型変数を指して誤り。`javac` は誤りにしない |
| 同じ形で、名前が**局所の型**のとき | 局所の型 | §6.4.1 のとおり |
| 同じ形で、メンバの型が無いか、継承したものか、もっと外の型のものだけのとき | (拒否 `non-static.cant.be.ref`) | §6.5.5.1 のとおり |
| フィールドの初期化子の switch 式の中(ラムダの外)で宣言した局所の型 | **メンバの型** | §6.4.1 では局所の型 |

  - `static` かどうかは型とメンバごと: 入れ子の interface / enum / record / 注釈型と interface の中の型は書かなくても `static`、局所の interface / enum / record も同じ。
    匿名クラスは `static` でない(`static` のメソッドの中でも)。使う所とメソッドの間だけを見る(メソッド自身が `static` でも、その型変数は見える)。
- **クラスの頭での型変数** [JA1b、確認]。頭では上の表と違って**型変数がメンバの型に勝つ**。ただし、すぐ外の型は特別で、その型変数が先に見えるのは、すぐ外の型が
  局所か匿名(その中の入れ子の型を含む)のときだけ:

| 形(`D` の頭の `T`) | `javac` |
|---|---|
| `class A<T> { class T { } class D extends Q<T> { } }`(`A` は最上位・メンバの型) | メンバの型 `A.T` |
| `class P { class T { } } class A<T> extends P { class D extends Q<T> { } }` | 継承したメンバの型 `P.T`(本体の `T` は型変数) |
| `void m() { class b<T> { class D extends Q<T> { } class T { } } }`(`b` が局所クラス。匿名クラス・ラムダの中でも同じ) | **型変数**(本体の `T` はメンバの型) |
| `class A<T> { class T { } class B { class D extends Q<T> { } } }`(2 つ以上外の型の型変数) | **型変数**(本体の `T` はメンバの型) |
| 頭の中の注釈(クラスに付くもの、型変数や `extends` の型に付くもの)の式のうち、条件式の枝・**2 項演算子の右側**・**キャストの中**(`@An(c ? T.K : 0)`、`@An(1 + T.K)`、`@An((int) T.K)`)[2 項演算子の全部とキャストは JA1d] | 頭ではなく本体と同じ規則 |
| 同じ所で、`D` 自身の型変数・すぐ外の局所クラスの型変数と、すぐ外の型が**自分で宣言した**メンバの型(`class A { class T { … } @An(c ? T.K : 0) class D<T> { } }`)[JA1d] | メンバの型(`@An(T.K)`・`@An(T.K + 1)`・`@An(-T.K)` では型変数)。局所の型は、フィールドの初期化子の中のものだけがメンバの型に負ける |

  JLS §6.4.1 は、同じ名前のメンバの型と型変数の関係を頭と本体で分けていない。どの行も `javac` に合わせる。
- `case` のまとまりで宣言した変数は後ろのまとまりからも見えるが、局所の型は自分のまとまりだけ(JLS §6.3)。
- **局所変数の宣言に付けた注釈は、その変数自身を見る** [JA1d、確認]。`static final int k = 1; void m() { @An(v = k) final int k = 5; }` の注釈の `k` は局所変数
  (クラスファイルに書かれる値も 5)。JLS §6.3 では局所変数の範囲は自分の初期化子から始まるので、注釈の `k` はフィールドのはずで、**`javac` は JLS と食い違う**(`javac` は変数を
  スコープに入れてから注釈を処理する)。同名のフィールドが無くても受理する。`javac` に合わせる。
  - 基本 `for` の頭の変数、`var` の変数、注釈の中の注釈も同じ。宣言の**型の中**の注釈(`final java.lang.@An(k) String k = …`)も、メソッド・コンストラクタ・初期化ブロックの
    本体では同じ。フィールドの初期化子の中では逆で、どの局所の宣言も見ない(次の項)。
  - 1 つの宣言に変数が 2 つ以上あるとき、注釈と型から見えるのは**1 つめの変数だけ**: `@An(v = k) final int j = 3, k = 4;` の `k` はフィールド(無ければ拒否)。
    2 つめ以後の変数の `[]` に付けた注釈は、その変数まで見える。
  - パターンの変数に付けた注釈は変数を見ない(フィールドを選ぶ)。引数・拡張 `for`・`catch`・資源の変数は定数になれないので、宣言の前に付けた注釈が自分の変数を指す形は
    受理されない。型の中の注釈も、メソッドの本体では同じ。フィールドの初期化子の中では、型の中の注釈は自分の変数を見ないので、受理される形がある(フィールドを選ぶ。次の項)。
- **本体と初期化子の中の型注釈は、その中の局所の宣言を見ない** [JA1e、`javac` に 1 形ずつ聞いて確認]。`static final int k = 1; void m() { final int k = 5; Object x = (@An(v = k) String) null; }` の
  注釈の `k` は**フィールド**(クラスファイルの値も 1)。`javac` は、本体や初期化子を属性づけする前に、中の型注釈をまとめて処理する(`Annotate.TypeAnnotate`)。JLS §6.3・§6.4.1 では局所変数の
  はずで、**`javac` は JLS と食い違う**。`javac` に合わせる。

| 型注釈のある所 | 注釈の中の名前を探す所 |
|---|---|
| メソッド・コンストラクタ(コンパクトを含む)・初期化ブロックの本体の**式と文の中の型**: キャスト、`new C()`、`new Q<@An S>()`、`new <@An S> C()`、`new S @An [1]`、`instanceof @An S`、`Q<@An S>::new`、`List.<@An S>of()`、`case` の式、`this(…)` / `super(…)` の引数 | 本体の入口(そのメソッドの引数・型変数と、その外)。ラムダ・`switch` 式・内側のブロックの中でも同じ |
| 同じ本体の**局所変数・ラムダの引数・拡張 `for`・資源・`catch` の宣言の型の中** | 宣言の所。1 つめの変数が見える(前の項) |
| フィールドの初期化子・enum 定数の引数の中の型。**局所変数などの宣言の型も含む** | フィールドの所(型のメンバとその外)。中の局所の宣言は、自分の変数も含めてどれも見えない |
| 局所クラス・匿名クラス・enum 定数の本体の中 | そのクラスのメソッド・フィールドの側で同じ規則。外の本体の局所の宣言は見える(`void m() { final int k = 5; class D { void n() { final int k = 7; Object x = (@An(v = k) S) null; } } }` は 5) |
| パターンの変数の宣言(前に付けた注釈と型の中)、宣言の前に付けた注釈、局所クラスの頭 | それぞれの所(今までの規則)。初期化子の中でも同じ |
| 配列の大きさの式 `new int[…]` の中 | `javac` は飛ばす。中のラムダで宣言した変数の型の注釈は宣言の所(フィールドの初期化子の中でも)。式の型に付けた注釈は `javac` が例外で落ちる |

  - 注釈の名前そのもの(`@T.N`)と、注釈の中のキャストの型注釈(`@An(v = (@An(v = k) int) 3)`)も同じ所で探す。宣言の前の注釈の中のキャストの型注釈は、本体では宣言の所、
    フィールドの初期化子ではフィールドの所(注釈の値そのもの `@An(v = k)` と、値の中の注釈 `a = @An(v = k)` は、どちらも宣言の所)。
  - 型そのもの(`(@An(v = T.k) T) x` の 2 つめの `T`)は今までどおりその場所で探す。
  - 同名のメンバが無く、局所の宣言だけがある形は `javac` が拒否する(`cant.resolve`)。グラフは局所の宣言に結ばず、`Unresolved(このファイルに宣言が無い)`、たどれない親が間にあれば
    `Unresolved(親をまだ解けない型から継承したメンバかもしれない)` にする(ほかのファイルしだいで、受理されて外のメンバを指しうる)。
- **匿名クラスの型に付けた型注釈**(`new @An(…) C() { }`、`new Q<@An(…) S>() { }`)は、`javac` ではそのクラス(またはその `extends`)に付けた注釈で、中の名前は**クラスの頭の規則**で探す [JA1e、確認]:
  すぐ外のブロックの局所の宣言 → 外側の型のメンバ(継承したものを含む)→ もっと外のブロック。`final int k = 5; { new @An(v = k) C() { }; }` の `k` は、フィールド `k` があればフィールド
  (JLS §6.4.1 では局所変数)。使用は匿名クラスの中のものと数える(`closure`、`captured`。局所クラスに付けた注釈と同じ)。注釈の名前だけは、頭ではなくその場所で探す。
  - 「すぐ外のブロック」は `javac` のスコープで数える。`if` の枝・`while` / `for` の本体と更新(ブロックでなくても)、拡張 `for` の式、2 項演算子の右、`? :` の枝、ラムダ、`switch` の
    `->` の右は、それぞれ 1 つのスコープ: `final int k = 5; if (b) f(new @An(v = k) C() { });` の `k` はフィールド。`do` の本体、ラベルつきの文、`synchronized` の式は、外と同じスコープ。
  - 呼び出し(メソッド・コンストラクタ)の引数が `( )`・`? :`・`switch`・メソッド参照・(型引数を書かない)呼び出し・`new C<>()` のとき、`javac` は引数を後で、スコープを**全部 1 つに写した**所で
    属性づけする。その直下では、クラスの本体の中のどのブロックの局所の宣言も「すぐ外」になる: `{ f(g(new @An(v = k) C() { })); }` の `k` は、`f(new @An(v = k) C() { })` と違って局所変数。
  - **写した所に同じ名前が 2 つあれば、外側の宣言が勝つ** [JA1f、確認。`TypeEnter.baseEnv` は新しい宣言から順に頭のスコープへ入れ、最後に入れたものが先に見つかる]。変数も型も同じで、
    順番は「局所クラス・匿名クラス自身の型変数 → メソッドの型変数 → 外のブロック → 内のブロック」: `<T extends P> void m() { class T { … } f((new @An(v = T.k) C() { })); }` の `T` は型変数、
    フィールドの初期化子の `switch` 式で宣言した `k` と中のラムダで宣言した `k` では、外の `switch` 式のもの。最上位・メンバのクラスの型変数はここに入らない。普通の文の中の名前は内側が勝つ。
  - **写した所のメソッドの型変数は、注釈の中のどこでもメンバの型に勝つ** [JA1f、確認]。2 項演算子の右・キャストの中・`? :` の枝(本体と同じ規則になる所、上の表)でも、メソッド・コンストラクタの
    型変数は局所の型と同じ扱い: `class A { static class T { … } <T extends P> void n() { f((new @An(v = 1 + T.k) C() { })); } }` の `T` は型変数。局所クラス自身の型変数なら、そこではメンバの型。
  - `new @An(v = k) Q<>() { }` が引数の `? :` の枝のときは、**選ばれたメソッドが総称で、呼び出しに型引数を書いていない(推論が要る)かどうか**で変わる [JA1f で訂正。JA1e の「引数の型に
    メソッドの型変数が残るか」は誤り]。総称なら上の「写した所」(外側の宣言が勝つ)、総称でなければ枝のスコープ(フィールドなどのメンバ → 外のブロック、内側から)。
    `static <X> void u(Q<String> q)` は引数の型に `X` が無いが、総称なので前者。コンストラクタは自分の型変数で決まるが、**`new C<>(…)` の引数はいつも前者**(どのコンストラクタでも推論が要る)。
    `new <Object>C(…)` と `A.<Object>f(…)` はいつも後者。`switch`・ラムダの中の同じ形で推論が要るものは `javac` 21 が拒否する。
  - メソッドの選択は JA3 なので、2 つの答えが違う名前は決めない: `Unresolved(メソッドの選択をしていない)`。点つきの後ろの部分は、どちらの答えでも同じ宣言なら(2 つの型が同じメンバを継承しているとき)その宣言、ほかは「先頭が決まらない」。候補の変数は**両方とも** `captured_undecided`。
    注釈の値は定数でなければならないので、定数でない変数(`int k = 5;`)は答えになれず、`captured_undecided` にもしない(たどれない親のせいで決めない名前も、ほかの所の注釈も同じ)。
    例外は**型の無い変数** [JA1h で作り直した。JA1g の「初期化子より後ろの使用は必ず拒否される」と「初期化子に名前が出てくるか」は誤り]。フィールドの初期化子(enum 定数の引数も)の `switch` 式の中では、
    `javac` 21.0.2 は `var` の変数に、自分の初期化子を属性づけする間、誤りの型(`errType`)を付け、その変数を使う式については何も言わない: `var j = new C() { … @An(v = j) … };` は受理され、`j` は定数でない
    その変数。誤りの型は式を通って広がり、**初期化子の型が誤りなら、宣言の後ろでもその変数は型が無いまま**になる: `var k = k = 1;`、`var k = (k = null);`、`var q = j;` の後ろの `@An(v = k)` は受理され、
    変数を指す。広がり方は次のとおり(`java_untyped.py`。式を無作為に組んだ 30,000 本の `var`・拡張 `for`・ラムダの引数を `javac` の型と比べて、型が無いのに「ある」としたものは 0):

    | 式(`j` は型の無い変数) | 型 |
    |---|---|
    | `(j)`、`-j`、`!j`、`j++`、`j.x`、`j.m(…)`、`j[0]`、`j = 1`、`j += 1`、`j.new C()`、どちらかの側が `j` の 2 項演算子(`==`、`&&`、`"" + j` も) | 無い |
    | `(int) j`、`j instanceof C`、`new int[] { j }`、`new int[j]`、`a[j]`、`o = j`、`i += j`、`(Runnable) j::m`、`new C(j)`、`new Q<Object>(j)`、匿名クラスの本体やラムダの本体に出てくるだけの `j` | ある |
    | `b ? x : y` | `x` に型が無いときだけ無い(`true ? 1 : j` は `Integer`) |
    | `switch` 式 | 値の型を順に見て、最初の「ほかの全部がその部分型である型」。型の無いものはどの型とも合うので、最初の値なら無い、型のある値が前にあって、ほかの値が全部それに代入できればその型。値の型は次の表で求め、「代入できる」と言えなければ「無いことがある」とみなす [JA1i] |
    | 呼び出し `f(j)`、`A.<Object>f(1, j)`、`new Q<>(j)` | **メソッドが何でも**無い(戻り値の型が書いてあっても)。ただし引数そのものが `? :` か `switch` 式なら(`f(b ? j : 1)`)ある。`j::m` はメソッドしだいなので「無いことがある」とみなす |
    | 拡張 `for` の `var` | 式の型が無いときだけ無い |
    | 型を書かないラムダの引数 | そのラムダを(`( )`、`? :`、`switch`、外のラムダの値を通して)直接受け取る呼び出しの、受け手か引数に型が無いとき(`ff(j, x -> …)`、`j.m(x -> …)`、`new C(j, x -> …)`)。型の無い引数を持つ呼び出しに渡した `new C<>(x -> …)` の中も。ほかはある |
    | 書いた型、レコードパターンの `var`、キャストしたラムダの引数 | ある |

    `switch` 式の値の型 [JA1i。それまでは「見ただけで分かる 1 種類」のときだけ]。`java_types.py` が `Attr.condType`(JLS §15.25、§15.28.1)と `Operators` に合わせて求める。値は箱に入れてから比べ、前から順に
    「ほかの全部が代入できる型」を探す。`javac` の型と比べた乱数 14,200 本(値の型 80 種の組み合わせ、`String`・`Object`・`Integer` などと同名の型を持つ別ファイルを足した組も)で、型が無いのに「ある」としたものは 0:

    | 値 | 型 |
    |---|---|
    | リテラル、`(T) x`、`new C()`、`new T[n]`、`this`、`C.class`、`x instanceof T` | 見たとおり。`new C<>()` と `Class<?>` のワイルドカードは型引数が分からない。匿名クラスはそのクラスの部分型 |
    | 型を書いた変数・フィールド、`this.f`、`v.f`(型引数の無いこのファイルのクラスの、このファイルにあるフィールド)、`a[i]`、`a.length`、`x = …`(左の型) | 書いた型。型の名前は下の `java_typenames.py` に聞く。後ろで宣言した局所の型と同名なら分からない |
    | `var` の変数 | 初期化子の型 |
    | `-x`・`~x`・`!x`・`x++`、2 項演算子 | 数の昇格(箱は開く)。`+` はどちらかが `String` なら `String`。比較・論理は `boolean` |
    | `b ? x : y`、中の `switch` 式 | 同じ型 → 箱を開いて全部が基本型なら最小の型(定数は小さい型に入る)→ ほかを全部代入できる型 → 最小上界(どの値も代入できる。このファイルのクラスと、共通の親の無い型の間では `Object`) |
    | `f(…)` | 囲む型とその親が全部分かり、その名前のメソッドが 1 つだけで、総称でなく、`static` の import が無いときの戻り値の型。ほかは分からない(`null` の型でないことだけ使う) |

    代入できると言うのは、同じ型(型引数も)、`null`、`java.lang.Object` へ(このファイルの `Object` が JDK の型だと言えるとき)、このファイルのクラスからその親へ、箱から `Number` / `Comparable`、`String` から `CharSequence` / `Comparable`、
    型引数の無い型から同じ型へ(無検査変換)、参照の配列どうし。
    メソッドの本体・初期化ブロック・ラムダの中で宣言した `var` は、自分の初期化子で使うと「自分を参照する `var`」として全部拒否される。初期化子が外の型の無い変数から型をもらえば(`var q = j;`)、そこでも型が無い。
    ほかの `var` の変数とラムダの引数は、定数でない変数と同じ(答えになれない)。
    型の無い変数を使った値は、どの型の要素にも合う(`v = -j`、`v = 1 + j`、`v = j.k`、`v = (j).k`、`v = 1 + (b ? j : 1)`、`w = { 1, j }`)。ただし `(int) j` と、値の全体が `b ? j : 1` のとき、呼び出し・代入・`new` を含むとき、
    enum と注釈の要素では拒否される。
    - **「受理」の数え方** [JA1h で決めた]: `javac` の属性づけと流れの検査(`JavacTask.analyze`)が誤りを出さないこと。型の無い変数が実行される所にあると、その後のコード生成で `javac` 自身が落ちる(exit 4)。
      `if (false) { … }` の中なら(メソッドの引数に残る形を除いて)最後まで通る。名前の意味は属性づけで決まり、最後まで通る対もあるので、2 つを分けずに両方とも受理と数える。`JavaAttrOracle` と検証役の道具も同じ。
    `space` は書いてある所のとおり(`T.class` の `T` は `type`)。
  - ただし、**受理されるプログラムで片方しかありえなければ決める** [JA1f、下の 1 つずつを `javac` で確認]。1 つの引数の中のこの形の注釈の名前は全部、同じ 1 つのメソッドで決まるので、どれか 1 つでも片方の
    答えを `javac` が必ず拒否するなら、全部の名前をもう片方に決める。拒否すると分かる答え:
    定数でも enum 定数でもない変数(その枝の条件のパターンの変数、`final` の無いもの、変数の後ろの名前、型の後ろの `static` でないフィールド)、型変数そのもの(`T.class`)、上限が無いか、上限に `private` でないその名前のメンバが
    無い型変数の `T.k`、その名前のメンバが無い型の `C.k`、別の最上位の型の `private` のメンバ、`static` な型(`static` の入れ子、interface の中の型、局所の record など)のすぐ中の匿名クラスの頭から
    2 段目以降に探す局所変数と `static` でないフィールド(`non-static.cant.be.ref`)、間に `static` なものがある型変数。上限・親・初期化子がこのファイルで決まらないときは「ありえる」とみなす
    (ただし `T.k` の `T` を、たどれない親から継承したフィールドかもしれないというだけなら、その場合は後ろが定数になれないので、型の `T` で調べる。`static` のオンデマンド import から来るフィールドかもしれないというときも同じ [JA1h、変数の後ろの名前 224 形を `javac` が全部拒否])。
    - **値の型も見る** [JA1g。それまでは見なかった]。注釈の値は定数・enum 定数・クラスリテラル・注釈・配列だけなので、式の型を求めずに決まる。注釈の値ごとに、その中の名前を片方の答えで置いて計算し、次のどれかなら
      「拒否される」とする: 定数式にならない(`1 + E.X`、`-"a"`、`"a" - 1`)、定数の型(byte / short / char への縮小は値も)が要素の型に代入できない(JLS §5.2)、enum 定数が要素の enum と違う、配列でない要素に `{ }`。
      要素の型は、**注釈の型がこのファイルで決まるときだけ**使う。型の名前が何を指すかは、次の **「書かれた型の名前が指しうる型」** の 1 か所で決める。値の側の型の名前(`final String k`)も同じ。
      決まらないとき(別のファイルの注釈、たどれない親から同名の型を継承しうる所)は、値が注釈の値になれるかだけを見る。
      値の側の `(String) x` は、値が定数であればその型は `java.lang.String` に決まる。
      ただし、このファイルに宣言の無い注釈の同じ要素に、1 つの引数の中で、数・`boolean`・文字列・enum 定数・クラスリテラル・注釈のうち 2 種類以上(または 2 つの enum)を渡す答えは除く(要素の型は 1 つなので)。
      ほかの引数やほかの宣言にある同じ注釈の値とは比べない。
      値がファイルの外の定数しだいのときは、宣言の型だけで見る(`final long k = Long.MAX_VALUE` は `int v()` に合わない。0 で割るかどうかのように値で変わるものは「ありえる」。型だけで拒否されるもの(`1 / q` の `q` が `boolean`)は拒否 [JA1i])。
      要素の型 × 値の 4,332 組を `javac` と比べて、`javac` が受理するのに「拒否される」としたものは 0。
    - **決まらない名前は、8 つの基本型と `String` の定数を 1 つずつ置いて見る** [JA1i]。注釈の値の中の決まらない名前(ファイルの外の名前、`var` の変数の初期化子の中の外の名前)が 2 個までなら、置ける型の全部で値の型を求め、どれも合わなければ
      「拒否される」とする(`1 + (b ? q : 2)` は、`b` が何でも `Class<?> v()` に合わない)。値の全体がその名前だけのときは enum 定数でもありうるので「分からない」のまま。ファイルに宣言の無い名前が `? :` の条件にそのまま書いてあれば、その名前は `boolean` だけ。
    - `captured_undecided` にするかどうかも同じ見方をする(`String` の変数は、`int v()` の値の中の決まらない名前にはなれない)。その注釈の中の同じ名前を全部その変数と見て、1 つでも合わなければ、その変数にはなれない [JA1i]。
    - **たどれない親から継承したフィールドかもしれない名前** [JA1i]。外側に同名の変数があり、継承したフィールドだと必ず拒否されるなら、外側の変数に決める。継承したフィールドになれるのは、基本型か `String` の定数だけ(enum 定数は、その enum の本体だけが継承し、
      enum は必ずこのファイルにある。`static final E k = E.X` は enum 定数ではない)。その注釈の中の同じ名前を全部、上の 9 つの型の定数と置き、どの型でも拒否されるなら決める: `k.x`・`(k).x`・`(k + 1).x`・`{ k.x, k }`(変数の後ろに定数は無い)、
      `{ "a", (int) k + k }`(文字列と数)。注釈の型も親から継承しうるときは要素の型を使わない(`-k`、`k`、`"" + k` は決めない。親が同名の注釈を持てば両方とも受理される)。
    - **同じメソッドの別の呼び出し** [JA1i]。ある呼び出しでメソッドが総称かどうかが決まれば、同じメソッドが選ばれるほかの呼び出し(前にあるものも)も同じに決める。「同じ」は、メソッドの名前と受け手の型の名前が同じ宣言を指し、引数の数と形が同じこと。
      形は、`null`・ほかのリテラル・引数の無い `new C<>()`(`( )` と `? :` の中も。`null` はほかの値があれば数えない)だけを比べ、ほかの引数がある呼び出しは比べない。型の無い引数の隣のラムダの中の呼び出しは、`javac` が見ずに捨てることがあるので、手がかりに使わない。
      多重定義の違うメソッドを置いた 8,888 本(受理 6.5 万組)で違う宣言 0。
- **書かれた型の名前が指しうる型** [JA1i。`java_typenames.py`。注釈の要素の型、値の型、定数の型、`switch` の値の型が全部これを使う]。名前とスコープから、**受理されるプログラムでありうる型の全部**を答える: このファイルの型、JDK の型(`java.lang` の 22 個)、
  その単純名の「ほかの型」(ほかのパッケージの型の全部)。1 つだけならその型だと言える。探す順は `Resolve.findType` のとおり:
  1. このファイルのスコープ(局所の型、型変数、メンバ、継承したメンバ、最上位の型)。たどれない親があれば、その親が持つ「ほかの型」と、その親が継承しうる**このファイルのメンバの型**を足す。
  2. 単一の import。中の名前は宣言のとおりにたどる(import の先頭の `java` は、同名の型があっても必ずパッケージ)。
  3. 単一の `static` import。このファイルの型が持つ `static` の型ならそれに決まる。ほかは、型ではなくフィールドかメソッドかもしれないので、下の答えも残す。
  4. 同じパッケージの別のファイルの型。
  5. オンデマンドの import と `java.lang`。`java.lang` と同じ名前をほかのオンデマンドの import も持てば `javac` は「あいまい」と拒否するので、`java.lang` の名前では、このファイルの型を足さない。
     このファイルの型が持つ `static` の型をオンデマンドの import が入れていれば、その名前はパッケージではない。
  6. 点つきの名前の先頭は、型が無ければパッケージ。`java.lang.String` も、`java` という型が上のどれかにあれば別の型。自分のパッケージ名つき(`p.A.String`)なら、このファイルの最上位の型から先をたどる。
  - 要素の型に合うかは、ありうる型のどれか 1 つに合うかで見る: 文字列は `java.lang.String`、クラスリテラルは `java.lang.Class`、enum 定数はその enum、注釈は同じ型(単純名が違えば別の型)。
  - **ほかに書いてあることから分かること**(どれも `javac` が受理することが前提): (a) 変数の初期化子・メソッドの `return`・要素の `default` に `null` でないリテラルがあれば(`( )`・`? :`・`switch` の中も)、その型は JDK の型。`java.lang.X` と書いてあれば `java` はパッケージ。
    リテラルを受け取る型はどれも JDK の最上位の型で、メンバの型・局所の型・型変数ではないので、使う所とファイルの間にその名前は無く、ファイルの外の同じ名前は全部その型になる(ラムダと引数の中のものは、`javac` が見ないことがあるので使わない)。(b) 要素の型に型引数があれば `Class` は JDK の型。
    (c) 注釈の型が**型に付けて**使われていて、名前の終わりが `Target` の注釈が 1 つだけで、それが `@java.lang.annotation.Target` と書いてあれば、`java` はパッケージ(型に付けるには本物の `Target` が要る)。
    [JA1h の「`java.lang.annotation.` で始まる注釈があれば `java` はパッケージ」は誤り: 本物の `Target` を import し、自分の型 `java` の `java.lang.annotation.Documented` を並べて書ける]。
  - 確かめ方: `String`・`Object`・`Class`・`Enum`・`Integer`・`java`・`lang`・`annotation`・`Target`・`ElementType` を、入れ子・import の 4 種・同じパッケージ・継承・型変数・局所クラスの道で置いた 3,000 本以上(受理 9,700 組以上)で、型の名前の全部の答えが、ありうる型の中にあった。
- **局所クラスの頭(注釈・型変数の注釈)で最初に見る「すぐ外のブロックの変数」は、`case A:` の形の `switch` の中では、同じまとまりで宣言した変数だけ** [JA1d、確認]。
  `case 1: final int k = 3; @An(v = k) class D { }` の `k` は局所変数。1 つ前のまとまりで宣言した変数は、外側の型のメンバ(継承したものを含む)の**後**に探す
  (`case 1: final int k = 3; case 2: @An(v = k) class D { }` はフィールド `k` があればフィールド。JLS §6.4.1 からは局所変数。`javac` に合わせる)。クラスの本体と、普通の文の中の
  名前は、どのまとまりの変数もメンバより先。
- 局所変数は、同じメソッドの外側の局所変数・引数を隠せない(JLS §6.4。`javac` が拒否する)。ラムダの引数も同じ。隠せるのは
  フィールドと、内側のクラスの本体から見た外側の変数。

### 6.3 継承と入れ子

内側から外側へ、型ごとに「自分のメンバ → 継承したメンバ」を見てから、1 つ外の型へ進む(JLS §6.4.1)。

| 入力 | 結果 [確認: `Trees.getElement`] |
|---|---|
| `class Base { int f; } class D extends Base { int x; class In { int g(){ return x + D.this.f + sx; } } }`(外側に `static int sx`) | `x` → `D.x`、`D.this.f` → `Base.f`、`sx` → 外側のクラスの `sx` |
| 匿名クラスの中の `hid + x`(`hid` は自分のフィールド、`x` は外側) | それぞれ別のクラスの `Var(field)` |
| `arr.length` | 配列の `length`(ソースに宣言が無い)→ `Unresolved(external=True, fqn="<array>#length")` |

- **メソッドは、その名前のメソッドを持つ最も内側の型で探索が止まる**(JLS §15.12.1)。引数が合わなくても外へは進まない。
- `extends java.lang.Object`(`extends Object`)と書いた親は、その名前が JDK の型だと言えれば(§6.2)、フィールドも型も持たないので、親が無いのと同じに扱う [JA1i]。
- 継承した同名のフィールドが 2 つ(親と、インターフェース)ありうるとき、使えば誤り(JLS §8.3)。`javac` が受理した入力では起きない。
- `private` や、別のパッケージのパッケージ限定のメンバは継承されない(JLS §8.2)。アクセスの制限(JLS §6.6)は、探索の候補を絞る所でだけ使い、
  違反の検査はしない。
- **`型.名前` では、使う所から見えない `private` のフィールドを飛ばして、同名のメンバの型を選ぶ** [JA1d、確認]。
  `class J { private static int c; static class c { static int b; } } class R { int g() { return J.c.b; } }` の `c` は、`R` からはクラス `J.c`、`J` の中からはフィールド。
  JLS §6.5.2 ではどちらからもフィールドを指し、`R` では誤りになるはずの形で、`javac` は受理する(値も `J.c` の `b`)。`javac` に合わせる。
  - 対象は `名前` の後ろにまだ部分があるか、`.m()` / `::` の前にあるとき(型でもよい所)。値しか来られない最後の部分なら `javac` が拒否する。
  - 見えるかどうかは、使う所と宣言の**いちばん外の型**が同じかで決まる(JLS §6.6.1)。ただし**最上位の型の頭**(注釈・型変数・`extends` / `implements`)は、`javac` では自分の
    型の外: `@An(v = A.c.b) class A { private static int c; static class c { … } }` の `c` はクラス。record の成分は型の中。
  - record の成分のフィールド、enum・入れ子の型の `private` のフィールドも同じ。同名の型は継承したものでもよい。たどれない親が持つかもしれないだけなら決めない(理由「継承したメンバかもしれない」)。
- `static` の文脈(JLS §8.1.3)からの外側のインスタンスと局所変数の使用は `javac` が拒否するので、検査しない。**型変数は拒否されないことがある**(同名の
  メンバの型があるとき。§6.2 の表)ので、型の名前を探すときは `static` を見る [JA1b]。

**ファイルの中で決めてよい条件** [JA1]: 使う所から外へ進み、型ごとに「自分のメンバ → 継承したメンバ」を見る。

- 親を全部たどれて(親の名前が同じファイルの型に決まり、その親も同じ。`extends` の無いクラスの `Object`、`Record`、`Annotation` には見えるフィールドも
  メンバの型も無い)、そこに名前が無ければ、次の外側へ進む。`Enum` だけはメンバの型 `EnumDesc` を持つので、その名前は決めない。
- **たどれない親が 1 つでもあれば、そこから外の宣言には結ばない**(理由「継承したメンバかもしれない」)。`blocked_by` にその型の ID、`lexical` に「何も継承して
  いなければこれ」という外側の宣言の ID を書く。局所変数・引数・型変数も同じ(匿名クラス `new Thread() { … }` の本体から使う外側の局所変数は、`Thread` の
  フィールドに隠されうる)。JDK のソースで、ファイルの中に答えがあるのに決めなかったもののうち、`lexical` が違っていたものが実際にある(§15.3)。
- 継承したメンバが 1 つ見つかれば、ほかの親がたどれなくても決める。もう 1 つあれば、その名前はあいまいで、`javac` が拒否する(JLS §8.3、§8.5)。
- `private` のメンバは継承されず、その先の同名のメンバも隠す。
- 型の本体の中では、自分が宣言したメンバの型 → 型変数 → 継承したメンバの型の順(`javac` と同じ)。だから型変数は、本体の中ではたどれない親に影響されない。
- 間にたどれない親があり、その外で見つかるのが `static` で見えない型変数だけのときは、`lexical` を付けない(`javac` が受理するなら、必ず継承したメンバ)[JA1b]。

### 6.4 パターン変数

`instanceof` のパターンの変数の範囲は、式が真 / 偽のときの流れで決まる(JLS §6.3.1、§6.3.2)。

| 入力(外側にフィールド `s` がある) | 結果 [確認] |
|---|---|
| `if (!(o instanceof String s)) { s.length(); return; } s.trim();` | ブロックの中の `s` → **フィールド**、`if` の後の `s` → **パターン変数** |
| `while (!(o instanceof Integer i)) { … } i.intValue();` | ループの後の `i` → パターン変数 |
| `if (o instanceof String t && t.isEmpty() \|\| s.isEmpty())` | `t` は `&&` の右だけ |
| `!(o instanceof String u) \|\| u.isEmpty()` | `u` は `\|\|` の右 |
| `case Integer k when k > 0:` | `k` はガードとその本体(JLS §6.3.3) |

[JA1] 式の規則は JLS §6.3.1 のとおり(`!`・`&&`・`||`・括弧・`instanceof` だけが導入する。`?:`・`==`・`&`・代入・switch 式は導入しない)。文の規則は §6.3.2:
`if`(片方だけが正常に終わるとき)、`while` / `do` / `for`(その文を行き先にする `break` が無いとき)、ラベルつきの文(中の文が導入し、そのラベルへの `break` が
無いとき)。`break` の有無は書かれたものを見る(`finally` が必ず飛び出して実際には届かない `break` も数える)。`assert` の 2 つ目の式には何も入らない。
条件がファイルの外の定数で決まり、そのために範囲が変わる名前は決めない(理由「文が正常に終わるか…」)。

「真のとき / 偽のときに導入される変数」を式ごとに求め、`if` の `then` が正常に終わらないときは後ろの文へも広げる。「正常に終わるか」は
JLS §14.22 の規則(cfg の枝刈りとは別。§7.6)。ループは `break` の有無も見る。

### 6.5 名前の分類

JLS §6.5 の 3 段をそのまま行う: 文脈による分類(§6.5.1)、あいまいな名前の組み直し(§6.5.2)、意味の決定(§6.5.3〜§6.5.7)。

- `a.b.c` の `a` は、**変数 → 型 → パッケージ**の順に決める(§6.4.2 の「覆い隠し」もこの順)。
- [JA1] ファイルの中で決めるのは、先頭が変数(局所・フィールド)か同じファイルの型に決まるときの先頭と、型の後ろのフィールド・メンバの型。変数の後ろは型が
  要る(JA3)。先頭が型に見えても、たどれない親のフィールドか、`static` のオンデマンド import・同名の `static` import の変数が覆い隠しうるときは決めない。
  ファイルに無い名前は、型とパッケージの区別も含めて決めない(大文字小文字で推測しない)。
- [JA1] `case A:` の単純な名前は、対象が enum ならその定数、そうでなければ普通の変数(JLS §14.11.1)。対象の型が、書かれた型から分かるとき(同じファイルの enum を
  型に持つ変数・`this`・キャスト)と、enum でないと分かるとき(基本型の変数、演算の結果、名札に数や文字列のリテラル・演算がある)だけ決める。
- 型の探し方: 型変数・局所の型・入れ子の型(継承を含む)→ 単一の import → 同じパッケージ → オンデマンドの import と `java.lang`(JLS §6.4.1、§7.5)。
  同じファイルの最上位の型は、同じパッケージの型だが、オンデマンドの import に勝つ。
- パッケージに分類された先が、プロジェクトにも JDK にも無ければ `Unresolved(what=type, reason=…)`。`a.b.c.D` のどこまでがパッケージかは
  書き方では決まらないので、大文字小文字の慣習で推測しない。

### 6.6 `this`・`super`・捕捉

- `this` は最も内側のクラスのインスタンス(ラムダは外側と同じ。JLS §15.27.2)。`D.this` は JLS §15.8.4。
- 修飾の無いフィールド `x` とメソッド `m()` は、宣言した(または継承した)型のインスタンスが受け手。`Ope(Member)` は作らず、`Use` / `Call` に
  `implicit_this`(そのクラスの ID)を付ける。
- ラムダと内側のクラスが使う外側の局所変数は実質的 final(JLS §8.1.3、§15.27.2)。値は宣言の 1 回の書き込みに決まるので、
  `ref(closure=True)` は `direct`。JavaScript の `written_in_closure` に当たる問題は起きない。
- [JA1] `Ope(This)` / `Ope(Super)` の `binds_to` は、どのクラスのインスタンスか。`D.this` の `D` は、間にたどれない親があっても決まる(JLS §15.8.4: 囲む型を
  指し、囲む型どうしは同じ名前を持てない)。
- `X.super` は、**`X` が指す型**で決まる [JA1b]。指すのが囲むクラスならそのクラス、最も内側のクラスの直接の親のインターフェースなら最も内側のクラス(JLS §15.11.2、
  §15.12.1)。単純な名前が同じ別の型がありうるので、綴りだけでは決めない: `class J extends Base { class In implements A.J { … } }` の中で、`J.super.q` は
  外側の `J` の親 `Base` の `q`、`A.J.super.m()` は `In` のインターフェース。
  - 最も内側のクラスの直接の親に、`X` の最後の名前と同じ単純名のインターフェースが無ければ、`X` は囲むクラス(間にたどれない親があっても決まる)。囲むクラスに
    その名前が無いか、それがインターフェースなら、最も内側のクラス。
  - 両方がありうるときは `X` を型の名前として探す。ファイルの中で決まらなければ(`class Runnable { class In implements java.lang.Runnable { … Runnable.super … } }`。
    `java.lang.Runnable` がメンバの型 `Runnable` を持つかもしれない)**決めない**: `Ope(Super)` に `binds_to` を付けず `binds_to_undecided=True` とし、後ろのフィールドは
    「受け手の型を求めていない」、`X` の `Use` は普通の型の名前と同じ理由の `Unresolved`。
- [JA1] `implicit_this` は修飾の無いインスタンスのフィールドの `Use` に付く。`this.x`・`D.this.x`・`super.x` のフィールドも、クラスが分かっているので決める。

### 6.7 型が要る名前

`e.name` と `e.m(…)` は、`e` の型が決まらないと解けない。どこまで決めるかは §12 と §17 D1。決まらなければ
`Unresolved(reason=受け手の型を求めていない)`。**違う宣言に結ぶことは無いようにする**(検査で 0 を求める)。

### 6.8 決めない名前と理由 [JA1]

| `Unresolved.reason` | いつ | 決める段階 |
|---|---|---|
| このファイルに宣言が無い | 同じパッケージの別ファイル、オンデマンドの import、`java.lang`、パッケージ | JA2 |
| import した名前 | 単一の import(`static` を含む)と同じ名前、import 宣言の中の名前 | JA2 |
| static import した変数かもしれない | `import static p.T.*;` があり、覆い隠されうる | JA2 |
| 親をまだ解けない型から継承したメンバかもしれない | §6.3 | JA2 |
| 点つきの名前の先頭が決まらない | 上のどれかの後ろの部分 | JA2 |
| 受け手の型を求めていない | 変数・式の後ろの名前、`式.new C()` の `C`、型変数の後ろの名前(`T.k`。上限のメンバなので、型変数の上限の型が要る) | JA3 |
| メソッドの選択をしていない | メソッド・コンストラクタ・注釈の要素の名前の全部。引数の `? :` の中の `new @An(…) Q<>() { }` の注釈の名前(§6.2)で、選ばれるメソッドが総称かどうかで変わるもの(`what` は名前の `space` に合わせて `type` か `symbol`) | JA3 |
| switch の対象の型を求めていない | §6.5 の `case` の名前 | JA3 |
| 文が正常に終わるかがファイルの外の定数で決まる | §6.4 | JA2 |

囲むラベルの無い `break a;` / `continue a;` は、`javac` の構文解析は通り、属性づけ(`undef.label`)で拒否される [JA1b]。グラフは作り、`Jump` に `binds_to` を付けず
`reason=その名前のラベルが囲んでいない` を付ける(`Unresolved` の節点は作らない。ラベルは `ref` の辺を持たないので)。

## 7. 制御フロー(`cfg` 層)

メソッド・コンストラクタ・ラムダ・2 種類の初期化子ごとに、`Entry` から `Exit`(正常)と `Exit(how=raise)`(例外)までをつなぐ。
`branch` の語彙は `py_model.py` のものを使う(`catch` は `except`、`throw` は `raise`。図では「catch」「throw」と表示する)。

### 7.1 単位

文を節点とする。次は文より細かく分ける。

- `int a = f(), b = g();` は宣言子ごとに 1 節点。
- `for (init; test; update)` は 3 つの部分。拡張 `for` は、対象の評価(1 回)と、次の要素の取り出し(反復ごと)。
- `switch` は、判断の値と、各 `case` のガード。
- `try` の資源は、資源ごとに入口(初期化)と出口(`close`)。

**式の中の分岐は、文の節点の中に閉じる**(ほかの言語と同じ)。`a && f()`、`a ? f() : g()` の片側だけで評価される `Call` / `Use` に
`conditional=True`。**例外が 1 つある**: switch 式の本体と、その中の文(`{ … yield v; }`)は文の節点を持つ。switch 式を含む文は、
「式の前半(判断の値まで)」と「値を受け取った後(`Ope(SwitchValue)`)」の 2 節点に分け、`yield` と `-> 式` から後者へ `branch=yield`。

### 7.2 文ごとの形

| 文 | 辺 | JLS |
|---|---|---|
| `if` | 条件から `true` / `false` | §14.9 |
| `while` / `do` / `for` | 条件から `true` / `false`、本体の終わりから `loop-back`。`continue` は更新式か条件へ | §14.12〜§14.14 |
| 拡張 `for` | 取り出しから `true`(要素あり)/ `false`(尽きた)。`false` は代入の前の状態を運ぶ | §14.14.2 |
| ラベル | `break lab` はラベルの文の後へ、`continue lab` はそのループの次の反復へ | §14.15、§14.16 |
| `switch`(`:`) | 判断 → 各 `case` へ `case`、`default` へ `default`。`break` が無ければ次の本体へ `fallthrough` | §14.11 |
| `switch`(`->`) | 同じ。本体の終わりは文の後へ(落下しない) | §14.11.1 |
| パターンの `case … when g` | ガードの `false` → それより後ろの各 `case` と `default` へ `false`(前の名札は試し直さない) | §14.11.3 |
| 網羅的で `default` の無い switch | `default` は作らない。判断 → `Exit(how=raise)` か処理先へ `raise, implicit=True, exc_types=[MatchException]` | §14.11.3、§15.28.2 |
| 網羅的でない旧来の switch | どれにも合わないとき、判断から文の後へ `false` | §14.11.3 |
| `yield` | switch 式の値を受け取る節点へ | §14.21 |
| `return` / `throw` | `Exit` へ `return`、処理先か `Exit(how=raise)` へ `raise` | §14.17、§14.18 |
| `assert c : d` | 次へ `flow`(無効のとき、または `c` が真)、処理先へ `raise`(`AssertionError`)。`c` と `d` の中の `Call` / `Use` は `conditional=True` | §14.10 |
| `synchronized` | 入口の節点 1 つ。出口の解放は節点にしない(どの出口でも必ず起き、利用者のコードを呼ばない) | §14.19 |
| 空文、局所クラスの宣言、初期化子の無い宣言 | 次へ `flow`、`no_code=True` | |

`javac` は、パターンの switch を「`typeSwitch` に番号を渡して選び、ガードが偽なら番号を進めて選び直す」形にする [確認]。

### 7.3 例外の辺

例外を起こしうる節点から、受け取りうる処理先へ、無ければ `Exit(how=raise)` へ。`exc=True`、`throw` 文以外は `implicit=True`。文の束縛の前の
状態を運ぶ。辺は `exc_types`(流れうる例外の型)を持つ。

**何が起こすか**(JLS §15.6、§11.1.2)。どこまで辺にするかは §17 D4。勧めの案の表:

| 起こす | 型 |
|---|---|
| メソッド・コンストラクタの呼び出し | 宣言された `throws` と、`RuntimeException` / `Error` |
| `a.f`、`a.m()`、`a[i]`、`a.length`、`throw a`、`synchronized (a)`、アンボクシング、`switch (参照)`、拡張 `for` の対象、`a::m`、`a.new C()` | `NullPointerException` |
| `a[i]` | `ArrayIndexOutOfBoundsException`。参照の配列への代入は `ArrayStoreException` も |
| 整数の `/` `%`(複合代入も) | `ArithmeticException` |
| 参照の `(T) e` | `ClassCastException` |
| `new T[n]` | `NegativeArraySizeException` |
| record パターン | `MatchException`(読み出しメソッドが投げたとき。JLS §14.30.2)[確認: `javac` は読み出しを `Throwable` の処理で包む] |

**起こさない**: 局所変数の読み書き、`this.x` の読み書き(`this` は `null` にならない)、定数、整数の `/` `%` 以外の数の演算、比較、`instanceof`、
ラムダの生成、`static` のフィールドの読み書き。**数えない例外**: メモリ不足・スタックあふれ・`Thread.stop`(JLS §11.1.3)、クラスの
初期化とリンクの失敗(`ExceptionInInitializerError`、`LinkageError`)。

**どの `catch` へ行くか**は、型で決まる(JLS §11.2.3、§14.20.1)。

- 書かれた順に見て、投げられる型が `catch` の型の子なら必ずそこへ行き、後ろは見ない。`catch` の型が投げられる型の子なら、そこへ行くかも
  しれないので、後ろも見る。どちらの向きでもなければ、辺は無い。
- `catch (IOException e)` へ、`1 / n` からの辺は無い。`throws IOException` のメソッドの呼び出しからは有る。
- 検査例外を投げられる文が 1 つも無い `catch` は誤り(`javac` が拒否する [確認: `except.never.thrown.in.try`])。
- 型の無い処理先が答えられないのは、例外の型の親が分からない(ソースにも JDK にも無い)とき。そのときは辺を張り、`certainty=candidate`。
- 総称の `throws T` を使って、宣言に無い検査例外を投げる書き方がある(`throw (T) e`)。言語の規則では見えないので、辺を作らない。

### 7.4 `try` / `finally` / try-with-resources

- `finally` は Python と同じく、横切る出口の種類ごとに写し(`copy_of`、`copy_reason` = return / break / continue / yield / raise)を敷く。
  `javac` も出口ごとに命令を写す [確認: `continue`・`break`・`return`・正常・例外の 5 つ]。
- `return e;` は、`e` を評価してから `finally` を通り、評価済みの値を返す(JLS §14.17、§14.20.2)[確認: `iload 2; istore 4; iinc 2; iload 4; ireturn`]。
- `finally` の中の `return` / `break` / `throw` は元の出口を上書きする。その写しから本来の行き先への辺は無い。
- 資源 `r`: `With(part=entry)`(初期化)と `With(part=exit)`(`close`)。`exit` は抜け方ごとの写し(`how`)。
  - 資源は逆の順に閉じる。`catch` と `finally` は、全部を閉じた後に走る(JLS §14.20.3.2)。
  - 本体の例外で抜けるとき、`close` が投げても元の例外が残り、`close` の例外は抑制される(JLS §14.20.3.1)[確認: `addSuppressed`]。
    だから `exit(how=exception)` から外へ出る例外は、本体の例外だけ。正常に抜けるときは、`close` の例外が外へ出る。
  - 資源が `null` なら `close` は呼ばれない → `close` の呼び出しは `conditional=True`。`new` で作った資源は必ず呼ばれる [確認: `javac` は
    `null` の検査を出さない]。
  - `close` が投げる検査例外は、宣言された型の `close` の `throws` で決まる(`AutoCloseable` なら `Exception`)。

### 7.5 初期化の順

| 何 | 表し方 | JLS |
|---|---|---|
| `this(…)` を書いたコンストラクタ | 最初の節点が `Call(call_kind=this)` | §8.8.7.1 |
| 書いた・書かない `super(…)` | `Call(call_kind=super)`(書かなければ `implicit=True`)の次に、`instance-init` の呼び出しの節点 `Call(call_kind=implicit, via=instance-init)` | §12.5 |
| クラスの初期化 | `Type` から `Func(static-init)` への `call(direct, via=class-init)`。**どの文が引き金になるかは辺にしない**(実行の履歴で決まる) | §12.4.1 |
| enum 定数 | `static-init` の先頭で、書かれた順に作る | §8.9.2、§12.4.2 |

### 7.6 定数の条件と、到達しない文

3 つの別の判定がある。混ぜない。

| 判定 | 使う所 |
|---|---|
| **A. JLS §14.22 の「到達できる」** | 誤りの検査(範囲外)と、パターン変数の範囲(§6.4)。`if (false) { … }` の中は、わざと到達できることになっている |
| **B. `javac` が命令を出すか** | cfg の辺と `reachable`(勧め) |
| C. 値の範囲などの解析 | しない |

B の例 [確認: `javap -c`]:

| 入力 | 命令 |
|---|---|
| `if (false) s`、`static final boolean DBG = false; if (DBG) s`、`final boolean K = false; if (K) s` | `s` は消える |
| `if (1 < 2) a else b` | `a` だけ |
| `if (b && false) s` | `b` を読んで分岐するが、`s` は無い → 条件から `false` だけ |
| `if (b \|\| true) s` | 条件から `true` だけ |
| `while (true)`、`for (; true; )` | `false` の辺なし |
| `do { … } while (false)` | 戻りの辺なし |
| `true ? x : y` | `x` だけ |
| `switch (3) { case 3: … case 4: … }` | **畳まない**(両方の `case` がある) |

定数式は JLS §15.29(定数変数を含む)。`&&` `||` `!` `?:` と括弧を通した伝わり方は、`javac` に合わせて全部の形を段階 JA4 で一覧にする。
到達しない文は辺を持たず `reachable=False`。

### 7.7 循環的複雑度

`complexity` = 1 + `if`・`for`・拡張 `for`・`while`・`do`・`case`(名札 1 つにつき 1。`default` を除く)・`catch`・`?:`・`&&`・`||`・`when`・
`assert`。C / Python の数え方に合わせた(`assert` は Python が数える)。`case 1, 2 ->` は 1 と数える。ラムダと匿名クラスの中は、それぞれの
`Func` の分。固定した外部の正解役は無い。`javac` の木から正解側の道具で数え直す(弱い。§15.10)。

## 8. データフロー(`dfg` 層)

### 8.1 定義と使用

`Func` ごとに cfg の上で到達定義を解く。`Entry` から到達できる文だけが加わる。定義は: 初期化つきの宣言、代入・複合代入・`++` / `--`、引数、
`catch` の引数、資源、拡張 `for` の変数、パターンの変数。

- 初期化子の無い `int x;` は定義ではない。確実な代入(JLS §16)があるので、**`javac` が受理するソースの局所変数の読みには、必ず 1 つ以上の
  定義が届き、「未定義のまま」届く経路は無い**。これは全ファイルに使える検査になる(§15.5)。Python の `maybe_unbound` は要らない。
- 例外の辺・拡張 `for` の尽きた辺は、束縛の前の状態を運ぶ。
- 条件つきで評価される代入(`b && (x = f()) > 0`)は前の定義を消さない。同じ文の中の読みは評価の順(JLS §15.7: 左から右)に従う。
- 複合代入 `x += e` と `x++` は、`x` の読みと書き。`a[i] += e` は `a` と `i` を 1 回だけ評価する(JLS §15.26.2)。
- 定数変数の読みは `Use(constant=True)`。定義は宣言の初期化 1 つ。

### 8.2 パターンと record

- `o instanceof String s`: `o` → `s`。`s` は合ったときだけ定義される。`Ope(Pattern)` の辺に `path`。
- `o instanceof P(int a, var b)`: `a` は `o` の `P.a()` の値 → `path=".a"`。読み出しメソッドを実際に呼ぶ(JLS §14.30.2)[確認: `invokevirtual P.a`]ので、
  暗黙の呼び出し(§9.6)も作る。
- `case` のパターンも同じ。判断の値から各変数へ。

### 8.3 フィールド・配列・捕捉

| 形 | 扱い |
|---|---|
| フィールド | `dfg` に入れず `ref` 層で表す(Python と同じ)。書き込み箇所は `Var(field)` への `ref` の `write` / `readwrite` / `bind`。**どのフィールドか**は `direct`、**どのオブジェクトか**は言わない |
| `final` のフィールド | 書き込みは初期化子とコンストラクタだけ(JLS §8.3.1.2) |
| `a[i] = e` | `a` の部分的な書き込み(`Use(partial=True)`)。定義を消さない。要素は追わない |
| ラムダ・内側のクラスの中の、外側の局所変数 | 中では定義が無いので `dfg` を付けない。`ref(closure=True)` の先の `Var` の書き込みは 1 つ |
| 引数と戻り値 | 呼び出しをまたぐ `dfg` は張らない |

ヒープの解析(別名解析)は範囲に入れない。

## 9. 呼び出し(`call` 層)

### 9.1 選ばれた宣言と、実際に走る本体

Java の呼び出しには答えが 2 つある。

| | 決まる時 | 置く所 | 正解役 |
|---|---|---|---|
| **選ばれた宣言**(compile-time declaration) | コンパイル時。JLS §15.12.1〜§15.12.3 | `Call` → `Func` / `Unresolved` の `ref(access=call)` | `javac` の `Trees.getElement`(全ファイル) |
| **走る本体** | 実行時。JLS §15.12.4.4 | `call` 層 | 実行の記録、上書きの集合 |

```java
class Base { void m() {} }
class D extends Base { void m() {} }
void t(Base b) { b.m(); }
```

→ `ref(access=call)`: `Base.m()` へ `direct`。`call`: `Base.m()` と `D.m()` へ `candidate, basis=override, complete=False`。

「宣言された型のメソッドへ `call` の `direct`」とする案は採らない(勧め。§17 D2)。`b.m()` で `Base.m` の本体が走る保証は無く、
`direct` の意味が言語ごとに変わってしまう。

### 9.2 `direct` にする条件(`Call.dispatch`)

| `dispatch` | 条件 | JLS |
|---|---|---|
| `static` | `static` メソッド | §15.12.4.4 |
| `constructor` | `new C(…)`、`this(…)`、`super(…)`、enum 定数 | §15.9.3、§8.8.7.1 |
| `private` | `private` メソッド | §15.12.4.4 |
| `super` | `super.m()`、`T.super.m()` | §15.12.4.4 |
| `final` | 選ばれたメソッドが `final`、または宣言した型が `final`(enum の一部、record、`final class`) | §8.4.3.3 |
| `exact` | 受け手が、`new C(…)` そのもの、`final` / 実質的 final の変数でその初期化子が `new C(…)`、`final` な型 → 走る本体は `C` から上へ最初の実装 | §15.9.4、§4.12.4 |
| `lambda` | 受け手が、ラムダかメソッド参照で初期化された実質的 final の変数(キャストを含む)で、選ばれたのがその関数型のメソッド | §15.27.4、§15.13.3 |
| `sealed` | 上書きの集合が閉じていて(§9.3)、残りが 1 つ | §8.1.6 |
| `virtual` | それ以外 → `candidate` | §15.12.4.4 |

バイトコードの命令の種類だけでは区別できない: `private` メソッドも `final` メソッドも `invokevirtual` になる [確認。同じ入れ子の型の `private`
メソッドは `invokevirtual`、インターフェースの `private` は `invokeinterface`]。

### 9.3 候補の集め方と `complete`

選ばれた宣言が `virtual` のとき:

1. 受け手の宣言された型 `T` から上へ、最初に見つかる実装(インターフェースの `default` は JLS §8.4.8、§9.4.1 の規則)。
2. プロジェクトの中の `T` の子クラスで、そのメソッドを上書きするもの(JLS §8.4.8.1。引数の型は型変数を置き換えて比べる)。抽象クラスは子の
   ために見るが、抽象メソッドには `call` の辺を張らない(本体が無い)。
3. `T` が関数型インターフェース(JLS §9.8)で、選ばれたのがその 1 つの抽象メソッドなら、**プロジェクトの中で `T` か `T` の子を目標の型とする
   ラムダとメソッド参照**(`basis=functional`)。型引数は見ない(見ると絞れるが、最初の実装ではしない)。

`complete=True` と言えるのは、`T` の子が全部見えていると言語が保証するときだけ:

- `T` が `sealed` で、許された子がどれも `final` / `sealed` / record / enum(再帰的に)で、全部がプロジェクトにある(JLS §8.1.6)
- `T` が局所・匿名・`private` の入れ子の型で、同じ最上位の型の中に子の宣言がそろっている(ほかから継承できない)
- `T` が enum(定数の本体だけが子)

ほかは `complete=False`。パッケージ限定の型は、別のファイルが同じパッケージに足せるので閉じていない。インターフェースは、`sealed` でなければ
ラムダもありうる。

実装が 1 つも見つからないとき(`List<String> l` の `l.get(0)`): `Unresolved(external=True, fqn="java.util.List#get(int)")` へ `unresolved`。
プロジェクトに `List` を実装したクラスがあれば、それも `candidate` に足す。

### 9.4 メソッドの選択(オーバーロード)

JLS §15.12.2 の手順。

1. **探す型**(§15.12.1): 修飾が無ければ、その名前のメソッドを持つ最も内側の型。あれば受け手の型か、書かれた型。
2. **適用できるもの**(§15.12.2.1〜4): 名前と引数の数で絞り、3 段階で試す。前の段で 1 つでも見つかれば、後の段は見ない。
   `Call.phase` に、どの段で決まったかを持つ(`strict` / `loose` / `varargs`)。
3. **最も特定的なもの**(§15.12.2.5)。
4. 選んだものが使えるか(§15.12.3)は検査しない。

例 [確認: `Trees.getElement`]。`void m(Object)`、`void m(String)`、`void v(int...)`、`Math.max` があるとき:

| 入力 | 選ばれる宣言 | 段 |
|---|---|---|
| `d.m("a")`、`d.m(null)` | `m(String)` | strict、最も特定的 |
| `this.m((Object) s)` | `m(Object)` | strict |
| `d.v()`、`d.v(1, 2)` | `v(int...)` | varargs |
| `d.v(new int[0])` | `v(int...)` | strict(配列をそのまま渡す) |
| `max(1, 2L)` | `max(long,long)` | strict(拡大変換) |

どこまで計算するかは §12、§17 D1。1 つに絞れなかったときは、残った全部へ `ref(access=call)` を `candidate, basis=overload` で張り、
`Call.reason` に理由(`ラムダの引数がある` など)を書く。`call` 層は、残った宣言それぞれの §9.2〜§9.3 の和で、`direct` にはしない。

### 9.5 ラムダ・メソッド参照

- ラムダを作る式は呼び出しではない。`Func(lambda)` を作り、`type(relation=function-type)` で関数型インターフェースへ結ぶ。
- 引数に渡したとき(`l.forEach(s -> d.m(s))`): 渡した先が実際に呼ぶかは分からないので、`Call` から `Func(lambda)` へ
  `candidate, basis=argument, via=argument`(Python・JavaScript と同じ。図には既定で描かない)。
- メソッド参照 `C::m`、`this::m`、`super::m`、`C::new`、`int[]::new`: `Ope(MethodRef)` → 選ばれた宣言へ `ref(access=method-ref)`
  (JLS §15.13.1)。`form` = `static` / `bound` / `unbound` / `super` / `constructor` / `array`。後で呼ばれたとき走る本体は §9.2 と同じ規則で決まる。
  `expr::m` の `expr` は、参照を作るときに 1 回だけ評価され、`null` ならそこで例外(JLS §15.13.3)[確認: `Objects.requireNonNull`]。

### 9.6 式の無い呼び出し

`Call(call_kind=implicit)` を、それを起こす節点の子に作る。`via` に種類。どこまで作るかは §17 D5。勧めの案:

| 形 | 呼び先 | 扱い |
|---|---|---|
| 拡張 `for`(配列以外)[確認] | `iterator()`、`hasNext()`、`next()` | 作る(選ばれた宣言は言語仕様が決める。JLS §14.14.2) |
| try-with-resources [確認] | `close()` | 作る |
| 書かれていない `super()`、`instance-init` [確認] | 親のコンストラクタ、`instance-init` | 作る。`direct` |
| record パターン [確認] | 成分の読み出し | 作る。`direct`(record は `final`) |
| 文字列連結 `"a" + o`、`s += o` | `toString()`(`String.valueOf` を通る。JLS §5.1.11) | `o` の型がプロジェクトの型のときだけ作る。`candidate, basis=implicit` |
| enum の `switch`、文字列の `switch` | `ordinal()`、`hashCode()` / `equals()` | 作らない(実現の方法で、言語の意味ではない) |
| 自動ボクシング / アンボクシング [確認: `Integer.valueOf` / `intValue`] | JDK のメソッド | `Call` は作らず、式の節点に `conversion=boxing` / `unboxing`(アンボクシングは `null` で例外) |
| `assert`、ラムダの生成、`synchronized` の実現 | JDK の内部 | 作らない |

どれも `file` / `line` / `col` は、起こした式や文のもの。`calltree` の既定では、プロジェクトの中へ行くものだけを描く。

### 9.7 `Call.resolved` と、未解決の理由

`resolved`: `direct`、`candidate`、`external`(選ばれた宣言が JDK か jar で、プロジェクトに上書きが無い)、`unknown`。

理由の決まった文言: 受け手の型を求めていない / 型の宣言が見つからない(ソースにも JDK にも無い)/ 多重定義を絞れない(引数の型が分からない)/
実装がプロジェクトに無い / 注釈処理が作るメンバの可能性。

リフレクション(`Method.invoke`、`ServiceLoader`、依存の注入)で呼ばれる先は追わない。`module-info` の `provides … with …` だけは
`type(relation=provides)` で見せる。

## 10. 取り込み(`include` 層)

`File` → `File` / `Unresolved`。Java の import は**名前を短くするだけ**で、何も読み込まない。だから `include` は「その import で名前が届く型の
ファイル」への辺とし、実際の依存は `ref` / `type` から取る。属性は `line`、`form`、`names`(実際に使った名前)、`certainty`。

### 10.1 import

| 入力 | グラフ | JLS |
|---|---|---|
| `import p.A;` | `Import(form=single)` → `A` のファイル。`direct` | §7.5.1 |
| `import p.*;` | 使った名前ごとに、その型のファイルへ。1 つも使わなければ辺なし、`Import.unused=True` | §7.5.2 |
| `import p.A.B;`、`import p.A.*;` | 入れ子の型。どこまでがパッケージかは宣言を見て決める | §7.5.1、§7.5.2 |
| `import static p.A.f;` | `f` という名前の**全部の** `static` メンバ(フィールド・メソッド・型)。多重定義も全部入る | §7.5.3 |
| `import static p.A.*;` | 使った名前だけ | §7.5.4 |
| import していない同じパッケージの型 | `form=same-package`(`Import` ノードは無い) | §7.3、§6.3 |
| `java.lang` | 辺なし。名前の解決にだけ使う | §7.3 |
| 完全な名前 `p.A.f()` | `form=qualified` | §6.5 |

`javac` の `getElement` は、`import p.*;` の `p.*` と、`import static p.A.f;` の `f` には答えを返さない [確認]。前者は `p` の要素、
後者は `A` のメンバの一覧から決める(§15.8)。

### 10.2 ソースの無い型

JDK と jar の型は §17 D3。どの案でも、プロジェクトのグラフに JDK の中身は入れない。`Unresolved(what=type, external=True, fqn=…, origin=…)` を
1 つだけ置く。

### 10.3 パッケージとファイル

- 型がどのパッケージのものかは `package` 宣言だけで決まる(フォルダの名前は使わない。JLS §7.2 は対応を求めていない)。フォルダと合わないときは
  `units` に印だけを残す。
- 同じ完全な名前の型が 2 つあるとき(`src/main` と `src/test`、版ごとのソース): §13.2。

### 10.4 循環

型どうしの循環は普通に書ける。解決は「全ファイルの宣言を集める → 階層を決める → 本体を解く」の順なので、循環で止まらない。継承の循環は誤り
(JLS §8.1.4)で、見つけたら辺を張ってたどるのをやめる。

### 10.5 モジュール

`module-info.java` の `Type(category=module, name="m1", open=…)` に、指令ごとの辺を付ける(JLS §7.7)。

| 指令 | 辺 |
|---|---|
| `requires [transitive] [static] m;` | `include(form=requires, transitive, static)` → 相手の `module-info` のファイルか `Unresolved(what=module)` |
| `exports p [to …]`、`opens p [to …]` | `Type(module)` の属性 `exports` / `opens` |
| `uses T;`、`provides T with A, B;` | `type(relation=uses / provides)` |

読めるか・公開されているかの検査(JLS §7.4.3)はしない。ただし、同じ完全な名前の型が複数のモジュールにあるときは、`requires` で選ぶ。

## 11. 型(`type` 層)

| `relation` | 例 | JLS |
|---|---|---|
| `inherits` | `class A extends B`、`interface I extends J, K` | §8.1.4、§9.1.3 |
| `implements` | `class A implements I`、`enum` / `record` も | §8.1.5 |
| `permits` | `sealed interface S permits P, Q`。`permits` が無ければ同じファイルの直接の子(`inferred=True`) | §8.1.6、§9.1.4 |
| `annotation` / `returns` / `throws` | フィールド・引数・局所変数・成分の型、戻り値、`throws`。型の式の中の名前ごとに 1 本(`List<Foo>` は `List` と `Foo`)。`path` に場所(`[]`、`<0>`、`? extends`) | §4 |
| `constraint` | `T extends A & B` | §4.4 |
| `decorated-by` | 注釈 → 注釈型 | §9.7 |
| `function-type` | ラムダ・メソッド参照 → 関数型インターフェース | §9.8、§15.27.3 |
| `overrides` | `Func` → 上書きする `Func`(直接のものだけ)。`@Override` の有無によらない | §8.4.8.1、§9.4.1 |
| `hides` | `static` メソッド・フィールドの隠蔽 | §8.4.8.2、§8.3 |
| `derived-from` | record の成分から出来るもの | §8.10.3 |
| `uses` / `provides` | モジュール | §7.7 |

- 書かれていない親は `Type.implicit_super` に持つ(`java.lang.Object`、`java.lang.Enum`、`java.lang.Record`)。全クラスから `Object` への辺は張らない。
- 入れ子は `ast(role=member)` で表す。内側の(`static` でない)クラスは `Type.outer_instance` に外側の型。
- `var` は `declared_type="var"`。型への辺は、初期化子の型が求まったときだけ `inferred=True` で張る。
- `inherits` / `implements` の辺は、相手が 1 つの宣言に決まれば `direct`。

## 12. 式の型

`e.m()` と多重定義に要る。どこまで計算するかの 3 案は §17 D1。**勧めの段階 (2) の範囲**:

| 計算する | 例 | JLS |
|---|---|---|
| 書かれた型 | 変数・フィールド・引数・戻り値・キャスト・`new C`・`C.class`・`instanceof` | |
| 定数 | `1` → `int`、`"a"` → `String`、`null` | §15.8.1 |
| 演算 | 数の昇格、比較、文字列連結、代入、`++` | §5.6、§15.15〜§15.26 |
| `var` | 初期化子の型 | §14.4.1 |
| 拡張 `for` の `var` | 配列の要素、`Iterable<T>` の `T` | §14.14.2 |
| クラスの型引数の置き換え | `List<String> l` の `l.get(0)` → `String`。`? extends X` は `X`、生の型は消去 | §4.5、§4.8、§5.1.10(捕捉変換は上界で近似) |
| 条件式・switch 式 | 数と真偽、同じ型のとき | §15.25、§15.28.1 |
| 部分型 | クラスの階層、配列、箱と中身 | §4.10、§5.1.7、§5.1.8 |

| 計算しない((3) で足す) | 例 |
|---|---|
| 総称メソッドの型引数の推論 | `Collections.max(xs).foo()`、`List.of(1, "a")`、`stream.map(…)` |
| 菱形 `new ArrayList<>()` を引数や受け手に使うとき | `new ArrayList<>(xs).get(0)`(変数の宣言が型を持てば要らない) |
| 目標の型で決まる式 | ラムダの引数の型、メソッド参照、条件式の参照の型の合成 |

計算しない式は「型が分からない」とし、**近い型で埋めない**。分からない型が引数にあるとき、多重定義の絞り込みは、残りの引数だけで 1 つに決まる
ときだけ決める。このとき「3 段階のうち前の段で決まる」ことも、分からない引数を「合うかもしれない」として両側で同じ答えになる場合に限る。

(2) でも、ラムダの引数の型は、選ばれた宣言が総称でない関数型インターフェースなら分かる(`Runnable`、自作の `Handler`)。それは計算する。

## 13. プロジェクト結合

`build_java_project(target, root=None, jobs=1, use_cache=True, cache_dir=None, source_path=None, classpath=None)`。

流れ: ファイルを集める → 1 つずつ解析し、**宣言だけの要約**(型・メンバ・署名・import)を作る → 要約を集めて型の階層を決める → 1 つずつ本体を解く →
結合する。C・Python と違い、1 ファイルの本体の解決がほかのファイルの宣言に依存する(受け手の型、継承したメンバ、多重定義)。単体のファイルを
指定したときは、そのファイルだけで作り、見つからない型は `Unresolved` にする。

### 13.1 ファイルの集め方

- フォルダを再帰で走査し、`.java` を取る。ビルドの設定(`pom.xml`、`build.gradle`)は読まない [案]。`source_path` を渡せばそれに従う。
- 飛ばす: `.` で始まるフォルダ、`build` / `target` / `out` / `bin`(中に `.java` があり、`package` 宣言がフォルダと合うものは飛ばさない:
  `com/acme/build/X.java` は普通のソース)。飛ばしたものは `units` に理由つきで残す。生成されたソース(`target/generated-sources`)は
  `--include-generated` で足す。
- 一部のファイルが失敗しても残りで結合し、`units` に `error`(位置つき)を残す。

### 13.2 ソースの組とモジュール

- ソースの根は、`package` 宣言とフォルダから逆に求める(`src/main/java/p/A.java` で `package p;` なら `src/main/java`)。
- 根が複数あり、同じ完全な名前の型が 2 つあるとき: 同じ根の中を先に見る。残れば `candidate` にし、`warnings` に出す。
- `module-info.java` のある根は、そのモジュールに属する。無ければ無名モジュール。

### 13.3 キャッシュ

- 1 ファイルの要約: 絶対パス、内容の SHA-256、根、`JAVA_GRAPH_SCHEMA_VERSION`。
- 1 ファイルのグラフ(本体つき): 上に加えて、**解決に使った宣言の要約のハッシュ**と、**「無かった」ことを確かめた名前**(後から同じパッケージに
  `A` が増えると、`import q.*` の `A` より勝つ)。JavaScript の §13.4 と同じ考え。
- プロジェクト: ファイルの集合と各ハッシュ、JDK の宣言の表の版、`classpath` の各ファイルのハッシュ、`JAVA_PROJECT_VERSION`。
- 置き場所は `java/`。保存・読み込みは `cache.py` の補助関数を使う。

## 14. 図と一覧

共通形(`schemaVersion` 1.0、`nodes` / `edges` / `warnings`、`language: "java"`)と `render.py` をそのまま使う。対象の指定、20 ノードの警告、
`cut`、差分は Python(§14.1)と同じ。

| kind | Java での形 |
|---|---|
| `calltree` | `call` 層。`direct` 実線、`candidate` 破線、`unresolved` 点線。箱は 2 段(文書コメントの 1 文目 / `C.m(int)`)。候補が多いとき(既定 5 を超える)は、選ばれた宣言の箱 1 つに「実装 n 個」と書いて `cut: "stop"`(`--expand-overrides` で全部)。JDK への呼び出しは `ghost`、既定ではまとめて数だけ警告に出す。`new C()` は、書かれたコンストラクタがあればその箱、無ければ `C` の箱。ラムダは `<lambda> 行番号` |
| `flowchart` | 1 つの `Func` の cfg。`if` / `switch` / `case` は判断、ループは `loop-start`、`System.out` などは `io`、`throw` は `return` の形で文字「throw」。例外の辺は種類 `exception`、暗黙の例外は `catch` に入るものだけ(`show_implicit` で全部)。`finally` と `close` の写しは `detail` に経路。到達しない文は `ghost`。switch 式は、`case` ごとの箱から値を受け取る箱へ合流する |
| `dfd` | 局所変数(`dfg`)、フィールド `C.x`(`ref`。全ファイルの読み書き)。フィールドの図には「どのオブジェクトかは区別しない」と警告(info)を 1 つ出す |
| `classgraph` | 記号なし = 全部の型。記号あり = その型、親を 3 段まで、直接の子。辺: `inherits` 実線、`implements` 破線、入れ子(`nested`)、フィールドの型(`uses-type`。既定で出し、`--no-fields` で消す。プロジェクトの型だけ)。箱の見出しに `interface` / `enum` / `record` / `sealed` など。メンバはフィールドとメソッド(`method_kind`: static / abstract / default)。`permits` は `inherits` / `implements` の辺の `detail` |

`render.py` に足すのは、辺の種類 `implements`・`nested`・`uses-type` の見た目だけの見込み [案](`implements` は JavaScript の段階と共用)。
C の `structgraph` は使わず、指定されたら理由を出して終了コード 1。

`list` の種類: `functions`(`kind` は `method` / `constructor`。`class params returns throws modifiers annotations overrides`)、`classes`
(`category extends implements permits nested_in`)、`fields`(新。C の大域変数に当たるもの)、`imports`、`calls`(`declared`(選ばれた宣言)、
`dispatch`、`certainty`、`targets`)、`modules`(新)。共通の列は C / Python と同じ名前。

## 15. 検証

### 15.1 考え方

- 正解役は `javac`(コンパイル時に決まること)、`javac` が作ったバイトコード(制御とデータの流れ)、JVM の実行(走った本体)。3 つとも固定版の
  JDK に入っていて、外部の道具は要らない [確認]。
- 「全ファイル」は「正解役が受理する全ファイル」。除外は 1 件ずつ理由を出す。
- **差 0** の定義は層ごとに決める。正解役が答えを持たないものは件数と理由の一覧を出し、別の正解役で確かめる。「比較不能」とだけ書いて終わらせない。
- 比較はグラフのノードと辺から取る(AST を数え直さない)。正解側の変換は Orion のコードを使わない。
- 各層の検査に変異の検査を付ける(実装をわざと壊し、検査が気づくことを確かめる)。
- Python・JavaScript と違い、**名前・型・選ばれた宣言の全部に、静的で全ファイルの正解がある**。データフローにも静的な全ファイルの正解がある
  (§15.5。Python・JavaScript には無かった)。

### 15.2 属性づけの正解役(名前・型・選ばれた宣言)

`JavacTask.parse()` → `analyze()` の後の木を `TreePathScanner` でたどり、ノードごとに `Trees.getElement`・`getTypeMirror` と、開始・終了の
オフセットを出す(`JavaPositionOracle` を広げた形)。

**何が取れるか** [確認: 20 行の例、251 ノード]:

- 全部の識別子・メンバ・メソッド呼び出し・`new`・メソッド参照に要素が付いた。答えの無いものは 4 つだけ: `import p.*` の `p.*`、`import static` の
  メンバ、ラムダ式。ラムダは、式の型(関数型インターフェース)から分かる。
- 多重定義の選択、可変長引数で渡したか、総称メソッドの推論の後の型、`var` の型、パターン変数とフィールドの区別、外側のクラスのメンバ、
  メソッド参照の種類が、どれも取れた。可変長か・メソッド参照の種類・実質的 final は公開の API に無く、`--add-exports` で内部のクラスを読む。
- 上書きは `Elements.overrides`、書かれていないコンストラクタの区別は `Elements.getOrigin`、許された子は `getPermittedSubclasses` で取れた。
- 複数のモジュールは `--module-source-path` で通り、`module-info` の `requires` / `uses` / `provides` の相手にも要素が付いた。自分のモジュール名と、
  点つきのモジュール名の先頭には付かない。`-d` を渡さないと 1 件の誤りになり、何も返らない。

**`javac` の木をそのまま使えない所** [確認]:

| `javac` の木 | 扱い |
|---|---|
| 書かれていないコンストラクタと `super()`、enum 定数の `new`、record のフィールドを足す | 位置(クラスと同じ)と `Flags` で見分け、`implicit` のノードと比べる |
| `var` と、型を書かないラムダの引数に、推論した型の木を入れる(位置なし) | 開始位置の無い木は飛ばし、型だけを `Var.type` と比べる |
| コンパクトコンストラクタに引数と `super()` を足す。本体の `a` は**引数**になる | グラフも引数へ結ぶ(フィールドではない) |
| `this` / `super` が `FIELD` という種類の要素を返す | `Ope(This)` の `binds_to` と比べる |
| 配列の `length`・`clone`・`int[]::new` の持ち主が `Array` | `<array>` の相手と比べる |

**JDK のソースをかけるときの条件** [確認: `java.base` の `java/util` と `java/util/concurrent` の 306 本、`java.sql`]:

| 渡し方 | 結果 |
|---|---|
| `--release 21` | 誤り(`package exists in another module: java.base`、公開されていないパッケージが見えない) |
| 何も付けない / `--patch-module java.base=<空のフォルダ>` | 誤り。`super()` などが無答になる |
| `--patch-module java.base=<そのファイルの根>`(ファイルがその下にある) | **誤り 0、無答 0**(`HashMap.java` 1 本: 4,731 ノード・308 呼び出し) |
| 同じ形で 306 本を一度に(`package-info` を除く) | 誤り無しで 194,366 ノード・22,410 呼び出し。無答 131。うち呼び出しは 0。末尾の数件は `import p.*` だった(131 件全部の分類はしていない)。実時間 40 秒(ほかの処理と同居、`nice 19`) |
| `java.sql` を `--patch-module java.sql=…` で | 9,382 ノード・597 呼び出し、無答 20、呼び出しの無答 0 |

**69 モジュール全部** [JA1、確認]: `java --add-exports …`(`JavaAttrOracle`)で、モジュールごとに `--patch-module M=<M の根>` と全ファイル(`module-info.java`・
`package-info.java` も)を一度に渡すと、**誤りは 0、拒否されるファイルは 0**。除いたのは `snippet-files` の下の 6 本だけ(javadoc の例で、モジュールの一部では
ない。混ぜると型の重複の誤りになる)。`-Xmx4g`・直列 GC・`-Xss512m`(木を再帰でたどる)で足り、`java.base` が一番重い。時間は 全モジュールで 2,133 秒(ほかの処理と同居、`nice 19`。`java.base` は空いているときで 110〜150 秒)。

`javac` の木の癖(突き合わせの規則)[JA1]: `try` の資源に書いた名前の終わりは後ろの `;` を含む。注釈のある型変数と enum 定数の位置は注釈の先頭。コンパクト
コンストラクタの引数の位置は成分の先頭。書かれていないコンストラクタ・record のメンバは終わりの位置が無いか印(`GENERATEDCONSTR` など)があるので飛ばす。
import の `*`、`C.class` の `class`、点つきのモジュール名の途中の部分は、グラフに相手が無い。`static` の import のメンバには答えが無い。
`javac` 自身が例外で落ちるプログラムもある(無作為に作った例で見つかった)。

- 根のフォルダにほかのソースもあると、`javac` はそれも読む(1 本だけ渡しても、306 本あるフォルダを根にすると 32 秒かかった。1 本だけのフォルダなら 5 秒)。
  **モジュールごとに 1 回、全ファイルを一度に渡す**のがよい。
- `--module-source-path src --module m` の形は、`-d` が無いと誤りになる所までしか試していない。
- 69 モジュール全部がこの形で誤り 0 になるかは確かめていない。`javac` が誤りを出すファイルは除外し、1 件ずつ出す。

### 15.3 名前解決

| 比べるもの | 正解 |
|---|---|
| 値の名前(`Use(value)`、`Ope(Member)`)→ `Var` | `getElement` の要素の宣言の位置(ソースにあるもの)か、完全な名前(外のもの) |
| 型の名前(`Use(type)`)→ `Type` | 同じ |
| 点つきの名前の部分ごとの分類 | 要素の種類(`PACKAGE` / `CLASS` … / 変数) |
| `effectively_final`、`constant` | `Flags.EFFECTIVELY_FINAL`、`VariableElement.getConstantValue` |
| `this` / 修飾つき `this` | 式の型 |
| ラベル | 答えなし → 木の `break` / `continue` と、囲むラベルを正解側で数える。cfg の検査でも確かめる |

差 0 = `javac` が受理する全ファイルの、位置を持つ全部の識別子で一致。`Unresolved` は、(a) 相手が外にある(完全な名前が一致すれば差なし)、
(b) 型を求めていない(§12 の範囲の外)に分け、**(b) は差に数えずに件数と割合を出す**。違う宣言に結んだものは 1 件でも差。

**段階 JA1 の検査** [JA1]。鍵は使用の**終わり**の位置(1 つの位置で終わる名前は 1 つだけ)。宣言は、変数は名前の位置、型は閉じ波括弧の位置で同一とする。

- **ほかのファイルを変えた事例** [JA1i]: `tests/conformance/java_world_cases/`(141 例)。1 つの `Case.java` を、ほかのファイルを変えたいくつかの組でコンパイルする(全部受理される)。決めた名前はどの組でも正しいこと、
  開いた変数は組によって答えが違うこと(1 つしか無いのに「メソッドの選択」「継承したメンバ」「先頭が決まらない」で開けば差)、`captured_undecided` は捕捉する組があるときだけであることを見る。
- `check_java_names.py`: 事例集(`tests/conformance/java_scope_cases/`、495 例)と、`--all` で JDK の全モジュール(`--state` で再開)。決めた名前の宣言と種類、
  決めなかった名前の理由(局所変数・引数・パターン変数・型変数・ファイルの中の宣言は、§6.8 の許される理由のときだけ開いてよい)、両側の名前の過不足、宣言の
  種類・`static`・`final`・`effectively_final`・`constant`、`this` / `super` / 暗黙の受け手のクラス、ラベルの行き先(`javac` の `JCBreak.target` とも照合)、
  全ノードの行と桁、`validate_java_graph`、2 回作ったグラフの一致。
  [JA1b] で足したもの: 使用の `access` と `closure`、変数の `captured` / `decl_kind` / `declared_type` / `is_varargs`、メソッドの `is_static` / `is_definition` /
  `is_varargs` / `throws` / `ret_type` / `signature`(引数の型)、型の `nesting` / `fqn` / 名前、ラムダの範囲。**余計に慎重な未解決**: 答えがこのファイルにあり、使う所と
  宣言の間の型の親が全部たどれるのに「継承したメンバかもしれない」で開いたものは差(正解側が `javac` の木から計算する)。`T.x` の `T` のように、手前にフィールドがありうる型の名前は、
  フィールドを探す型(`T.x` は使う所を囲む型の全部、`C.T.x` は `C`)の親も全部たどれるときに差とする [JA1e。それまでは型の名前を全部除いていて、決められるものを開いても見えなかった]。未決定の `captured` は、決まった捕捉があるなら差。
- **比べていない属性** [JA1b]: 注釈つきの型の綴り(`@` を含むものは検査から除いている)、`qualname`・ID・`text`・`depth`・`scope_kind`・`modifiers`・`bounds`・`package`、record の成分の
  `Var(component)` と `component`、`blocked_by` と `lexical` の中身(件数だけ出す)、ast 層の親、未解決の理由の細かい区別(import / ファイルに無い / 受け手の型 / 先頭が決まらない)、
  `Ope.qualified`、`Jump.type`、初期化子の `Func` とブロックの過不足。`javac` に対応する答えが無いか、`validate_java_graph` か単体テストだけが見る。
- **`javac` の答えが 2 つある事例** [JA1f]: `tests/conformance/java_open_cases/`(25 例)。`Case.java` を、メソッド `M.f` が総称の `M.java` と総称でない `M.java` の 2 通りでコンパイルする。どちらも受理され、
  答えが違う名前は「メソッドの選択をしていない」(後ろの部分は「先頭が決まらない」)で開いていること、捕捉が違う変数は `captured_undecided` であること、ほかは両方の答えと一致することを見る。
- `check_java_mutations.py`: 生成器の写しの 1 か所を書き換える 516 種。検出は事例集(上の 3 つ)で見る [JA1i で足した 90 種と直した 45 種は、足したときに検出を確かめた。全部を通した測定はまだ]。
- 事例の名前の始まりで比べ方が変わる: `open-` は、ファイルの外しだいで決めない答え(定数、文の終わり、`case` の名前)を認める。`decided-`・`open-decided-` は、`captured_undecided` を 1 つも認めない [JA1g]
  (ほかの事例では、`javac` で捕捉されていない変数が未決定でも差にしない。ほかのファイルしだいで捕捉されうるため)。
- `validate_java_graph` は、`access=type` の名前の `space` が `type` であること(逆も。import は除く)と、`Unresolved` の `what` が `space` に合うことも見る [JA1f]。
- `java_scope_fuzz.py`: 少ない名前をあちこちに置いた無作為なプログラム・同じ名前の型変数とメンバの型と局所の型・同じ単純名の型のある `X.super`・代入の順(自分の
  初期化子の中と、到達しない所を含む)・定数式を作り、`javac` が受理したものを比べる。[JA1d] で足したもの: JDK の型を継承した型の内側の頭に書いた型変数(`headers`)、
  いろいろな宣言に付けた注釈の中の同名の定数(`annotations`)、`private` のフィールドと同名のメンバの型(`private`)。
  [JA1e] で足したもの: 本体と初期化子の中の型注釈(`code`)。
- **「余計に慎重な未解決」の規則の直し** [JA1d]。3 つとも、`A.java` を変えずにほかのファイルだけを変えると `javac` の答えが変わりうるのに「間は全部分かる」と数えていたもの:
  (1) 頭から外へ出て、宣言した型(型変数・局所の宣言の持ち主)に着いたとき、その型自身の親を見る。(2) 親を自分のパッケージ名つきで書いた型(`p.B`)は、たどれない親と数える。
  (3) `C.x` は、使う所の外側ではなく、`C` の親を見る。(1)(2) は Checker JA1c が評価した(ほかのファイルを変えた組で、「間は全部分かる」のに答えが違うものが 53 件 → 0 件)。

JDK のソース 15,399 本の結果(使用 3,830,481 個):

| `javac` の答え | 決めて一致 | 決めない | 違う宣言 |
|---|---|---|---|
| 局所変数 | 743,087 | 1,042 | 0 |
| 引数 | 444,970 | 1,253 | 0 |
| パターン変数 | 3,684 | 3 | 0 |
| 例外の引数 | 9,403 | 2 | 0 |
| 資源 | 1,109 | 1 | 0 |
| 型変数 | 23,536 | 1,194 | 0 |
| フィールド | 354,121 | 221,123 | 0 |
| enum 定数 | 4,785 | 26,277 | 0 |
| 型(クラス・インターフェース・enum・record・注釈型) | 44,751 | 962,339 | 0 |
| パッケージ・モジュール | 65,321 | 292,002 | 0 |
| メソッド・コンストラクタ | 0 | 628,327 | 0 |
| 答えなし(`static` の import のメンバ) | 0 | 2,151 | — |

局所変数・引数・パターン変数・例外の引数・資源・型変数で決めなかった 3,495 個は、全部が「たどれない親」の内側(§6.3)。ほかの理由のものは 0。
「たどれない親」の内側で答えが同じファイルにあった 53,032 個のうち、何も継承していないと見て外側の宣言に結ぶと 511 個が違う宣言になる。答えがファイルの
外なのに外側に同名の宣言があるものも 49 個ある。フィールドの内訳は、ほかの理由のうち単純な名前でファイルの中に答えがあるのに決めなかったもの = `case` の
名前 411、`static` import 55 だけ。

`javac` の宣言との照合: 変数 577,470(種類・`static`・`final`・`effectively_final`・`constant`)、型 27,234、型変数 4,664、メソッドとコンストラクタ 202,381、
`this` 50,377、`super` 7,845、暗黙の受け手 250,224、ラベルつきの飛び越し 412 が差 0。定数 40,437 が値まで一致し、ファイルの外の定数しだいで決めなかったものが
1,343(うち `javac` で定数なのは 1,201)。`effectively_final` を同じ理由で決めなかったものが 2,180。グラフは 5,846,149 ノード・10,173,786 辺、
`validate_java_graph` の問題 0、例外 0。

[JA1b] 上の表は JA1 の生成器のもの。直した生成器と、属性を増やした検査では、抜き取り 10 モジュール 2,122 本(使用 430,142)で差 0 で、「決めて一致」と「決めない」の
数は種類・理由ごとに JA1 と全部同じ(§6.2 の表と §6.6 の `X.super` の形は、この抜き取りに無い)。`captured_undecided` は 164 個で、`javac` では全部が捕捉されている。

[JA1d] 注釈と `private` の直し(§6.2、§6.3)と検査の規則の直しの後、全 JDK 15,399 本で**差 0・違う宣言 0**。種類ごとの「決めて一致」と「決めない」の数は上の表と全部同じ(直した形は
JDK に無い)。`captured_undecided` は 1,328 個で、`javac` で捕捉されているものが 1,326、いないものが 2。

[JA1e] 本体と初期化子の中の型注釈の直し(§6.2)と、型の名前の「余計に慎重」の検査を足した後も、全 JDK 15,399 本で**差 0・違う宣言 0**、種類ごとの数は JA1d と全部同じ(直した形は JDK に無い)。
JDK では測れないので、自作の入力で測った:

- 型注釈を置ける場所 × 囲む文脈(メソッド・コンストラクタ・初期化ブロック・フィールドの初期化子・enum 定数・record・インターフェース・局所クラス・匿名クラス・ラムダ・`switch`・引数)×
  同名の宣言(フィールド、継承したフィールド、メンバの型、局所変数、局所の型、型変数)を無作為に組んだ 2,153 本(外の親を変えた組も含めて受理 4,651 組)で違う宣言 0。`java_scope_fuzz.py` の `code` は
  種 3〜5 の受理 1,101 本で差 0。
- **匿名クラスの型は 1 回だけ数える** [JA1f]: `new @An(v = k) C() { }` の `@An(v = k) C` は `javac` の木に 2 回(`new` の型と、クラスの `extends` / `implements`)、**同じ節点**のまま現れる
  (`Attr.visitAnonymousClassDefinition` が木を共有する)。JA1e の正解側は両方を数え、`k` が局所変数だと `own` と `closure` の両方を出していた。`javac` が名前を探すのは 1 回だけなので、
  共有している節点は、注釈の引数の中をクラスの側だけ、型の名前と注釈の名前を `new` の側だけで数える。共有していない節点は今までどおり。
- **決めずに残した形**: 引数の `? :` の枝の `new @An(…) Q<>() { }`(§6.2)。検査は差と数える(理由「メソッドの選択をしていない」は、メソッド以外の名前には認めていない)。
  `javac` の答えが 2 つあることを確かめた事例(`java_open_cases`)だけは認める [JA1f]。
- **調べていないもの**: `package-info.java` の注釈、`javac` が拒否か例外にする形(配列の大きさの式の型の注釈など)の中の名前、21 以外の `javac`。

[JA1f] 後回しにされる引数の規則(§6.2)の直しと、匿名クラスの型を 1 回だけ数える検査の後も、全 JDK 15,399 本で**差 0・違う宣言 0**、種類ごとの数は JA1d と全部同じ(直した形は JDK に無い)。
自作の入力では、JA1e の Checker の集合(古い集合と、匿名クラスの型・同名の宣言を密にした 3 種)のほか、注釈の名前が総称のメソッドと総称でないメソッドで変わる形だけを作る 2 種(メソッドは別のファイルに
置き、両方の `javac` の答えを比べる)で違う宣言 0。「メソッドしだい」を片方に決めたものは、もう片方の側の受理される組が 1 つも無いことも確かめた。

- **決めずに残した形** [JA1f]: 引数の `? :` の中の名前で、総称かどうかで `javac` の答えが変わるもの(メソッドの選択は JA3)と、型変数の後ろの名前(`T.k`。上限がこのファイルにあっても JA3)。
- `javac` 自身が要素を返さない形(配列の大きさの式の型の注釈、`var k = (… @An(v = k.k) …)` の後ろの部分)は比べられない。後者を、正解側の道具は「答え無し」と出す [JA1g]。

[JA1g] 注釈の値の型と、型の分からない `var` の規則(§6.2)の後も、全 JDK 15,399 本で**差 0・違う宣言 0**、種類ごとの「決めて一致」と「決めない」の数は JA1f と全部同じ(変わった形は JDK に無い)。
JA1f の Checker の集合 148,899 本では、グラフが変わったのは 602 本で、受理されるプログラムで変わった所は「決めない → 正しい」だけ。要素の型・値の型・注釈の型の宣言の場所・型の分からない `var` を密にした自作の集合でも違う宣言 0。

- **正解側の誤りの直し** [JA1g]: `class A { Object o = new H(null) { }; } class H { <Z> H(Z z) { } }` の `Z` の宣言の位置を、匿名クラスの所と答えていた。`javac` が匿名クラスのために作るコンストラクタは、呼ぶ側の
  コンストラクタと型変数の要素を共有していて、道具が先に見つけた方を宣言にしていた。作られたコンストラクタの中は見ない。JDK の答え 6,676,413 行は 1 行も変わらない。
- **決めずに残した形** [JA1g]: 注釈の型がこのファイルに無いか、たどれない親から同名の型を継承しうるときの、値の型だけが違う 2 つの答え(注釈の要素の型しだいで `javac` の答えが変わる)。
- **速さ** [JA1g]: 注釈つきの枝が続く `? :`、`this(…)` の引数、型変数の上限の連鎖は、長さにほぼ比例する(前の版は 2 乗)。

[JA1h] 型の無い変数と `String` / `Class` の要素の型の直し(§6.2)の後も、全 JDK 15,399 本で**差 0・違う宣言 0**。Checker の古い集合 148,899 本ではグラフが 1 本も変わらない。新しい種の gen18〜23 と、
今回の 3 つの規則を狙う自作の生成器の 38,171 本(受理 8,247 本、24,611 組、名前 約 33 万個)で違う宣言 0。

- **決めずに残した形** [JA1h]: 型を書かないラムダの引数のうち、呼び出しの引数に型の無い変数のメソッド参照(`j::m`)があるものと、型の無い引数を持つ呼び出しに渡した `new C<>(x -> …)` の中のもの。
  引数の型が付くかどうかは、選ばれるメソッド・コンストラクタで変わる(ほかのファイルのメソッドだけを変えて、両方の答えを `javac` が受理することを確かめた)。メソッドがこのファイルにあっても選択は JA3。
- **知られている差** [JA1h、前の版から同じ]: フィールドの初期化子の `if (false)` の中で、`var` の自分の初期化子の中のラムダ・匿名クラスのメソッドがその変数に代入する形(`var j = r(() -> { j = null; });`)で、
  `effectively_final` が `javac` と違うことがある(自作の集合の受理 8,247 本で 2 個)。

[JA1i] 型の名前の答えを 1 か所にまとめ(§6.2)、`switch` の値の型、継承したフィールドかもしれない名前、同じメソッドの別の呼び出しの規則を足した。違う宣言は、試した集合(値の型・同名の型・継承・多重定義を密にした自作の生成器を含む)で 0。

- **決めずに残した形** [JA1i]: 親がこのファイルに無い型から継承しうる同じ名前が、2 つ以上の注釈に別々に出てきて、合わせると片方しかありえないもの(`@An(v = k / 0)` と `@An(v = !k)`)、`while (b) { … } yield b;` の `b` が定数でありえないこと(流れの検査)から決まるもの、
  選択の要るメソッド・JDK のメソッドの戻り値が `switch` の値にあるもの、JDK の型のメンバしだいのもの。

**決めないのが正しい 138 個** [JA1c、JA1d]: JA1c の検査では、全 JDK で次の形の 138 個(32 ファイル)を差と数えていた(違う宣言は 0)。名前を決めないのが正しく、上の規則 (1) の
直しで差は 0 になった。

- 形: 型変数 `T` を持つ型 `A` の中の型 `D` の**頭**(`extends` / `implements`)に書いた `T` で、`A`(か `A` とのあいだの型)の親がこのファイルに無い。
  `class A<T> extends U { class D implements Q<T> { } }`
- `javac` は `D` の頭の `T` を、`A` の型変数より先に、**`A` が継承したメンバの型**から探す(§6.2 の頭の表の 2 行め)。`U` に `static class T { }` があれば `U.T`、無ければ型変数。
  `A.java` は 1 文字も違わず、どちらも受理される。**名前探索の規則だけでは決まらない**。グラフは `Unresolved` に結び、`blocked_by` に `A`、`lexical` に型変数を書く。
- 型検査まで使えば決まるものがある: 同じファイルに `D` を頭と同じ総称型へ代入する文があり(`Q<T> f() { return new D(); }`)、受理されるプログラムだと分かっていれば、`T` は型変数でしか
  ありえない(`U.T` なら型が合わずに拒否される)。138 個のうち 78 個がこの形(Checker JA1c の分類)。型検査は JA3 の範囲で、JA1 では使わない。
- 実在の型でも起きる: `abstract class A<Entry> extends java.util.AbstractMap<String, String> { class In extends Q<Entry> { } }` の `Entry` は `Map.Entry`(事例
  `inherited-type-from-outside-and-type-variable`)。型変数に決めると、この事例で違う宣言になる。
- 138 個を 1 つずつ確かめた: 使う側の 32 ファイルを変えずに、親のファイル(`Iterable`・`Map`・`RowSorter`)だけに同名のメンバの型を継承させると、`javac` の答えは
  138 個とも型変数からそのメンバの型に変わる(ただし、この確かめ方では型が合わなくなった所の誤りが出る。両方とも受理される例は上の小さい形)。
- 複数のファイルを見る段階(JA2)で親が分かれば決まる。
- JDK には無いが、親を**自分のパッケージ名つき**で書いた型(`package p; class C extends p.B { }`。`B` は同じファイル)の内側の名前と `C.x` も決めない(事例
  `member-of-a-class-with-a-parent-written-with-the-package`)。`p` は、同じパッケージのほかのファイルに型 `p` があればそれを指し(JLS §6.4.2)、親は別の型になる。

### 15.4 制御フロー

**正解役 1: バイトコード**(静的・全ファイル)。Python の `check_py_cfg_bytecode.py` と同じく、文をラベルにした `(A, B, 例外か)` の三つ組の集合を
両側で作り、一致を求める。命令の後続は、次の命令・ジャンプ先・`switch` の表・例外表。命令の読み取りと後続の計算は、JDK 21.0.2 に入っている
ASM(`jdk.internal.org.objectweb.asm`。`--add-exports` が要る)でできる [確認]。

**位置の問題と解決** [確認]: `LineNumberTable` は行しか持たない。1 行に書いた switch 式は、全部の `case` が同じ行になる。

- `-Xjcov` の `CharacterRangeTable` は、文と条件の開始・終了の行と桁を持つ(`flow-controller` / `branch-false` の印もある)。しかし 21.0.2 の
  `javac` は、**record パターンのあるファイルで異常終了する**(試した 2 例とも。`AssertionError: CRT: tree source positions are undefined`)。`HashMap.java` を
  JDK のソースとしてかけたときも(同じ根のほかのファイルも読まれる形)、別の `AssertionError` で落ちた。全ファイルには使えない。
- 代わりに、**1 トークンを 1 行に書き直した写し**を `javac -g` にかける。トークンの間の改行は意味を変えないので、`LineNumberTable` の行番号が
  トークンの番号になる。4 つの入れ子の型を持つクラスの例(535 トークン、外側のクラスの 11 メソッドを比較)で、できた命令の列は元のファイルと**同じ**(`javap -c -p` の差 0 行)、行の表は
  `case` の本体ごと・条件ごと・呼び出しごとに細かくなった。
- 注意: 行番号は 65,535 まで(JVMS §4.7.12)。大きなファイルは、文と `case` の先頭だけで改行する。テキストブロックは中に改行を含むので、番号の
  表を別に持つ。書き直しには Orion の字句解析でなく `javac` の字句解析を使う。元のファイルとの命令の列の一致を毎回確かめる。

**`javac` が変える所**と、比べ方 [確認: 試した例の `javap -c`]:

| `javac` がすること | 比べ方 |
|---|---|
| `finally` を出口ごとに写す | 行が同じなので、ラベルの集合では自然に重なる。写しごとの行き先は、写しの入口から行き先までをたどって比べる |
| try-with-resources の `close`、`null` の検査、`addSuppressed` | 資源の行のラベルにまとまる。`exit` の写しと比べる |
| 文字列の switch を `hashCode` / `equals` と番号の 2 段にする | 1 段目は判断の行の中に閉じる。2 段目の表の行き先を使う |
| enum の switch(`ordinal`。別の最上位の enum は `$SwitchMap$`) | 表の行き先を使う |
| パターンの switch(`typeSwitch`、番号を進めて選び直す) | 選び直しの番号(定数)より前の `case` への辺を除く |
| 網羅的な switch に `MatchException` を足す | §7.2 の暗黙の辺と比べる |
| 定数の条件を畳む | §7.6 の B |
| `assert` を `$assertionsDisabled` の検査にする | 合成のフィールドの読みとして、`assert` の行の中に閉じる |
| ラムダの本体を `lambda$m$0` にする | 番号でなく、最初の行(トークンの番号)で対応させる |
| `instance-init` を各コンストラクタに写す | `super(…)` の後の写しを切り出し、`Func(instance-init)` と比べる。残りをコンストラクタと比べる |
| 空の `try`・空文・宣言だけの文に命令を出さない | `no_code=True` は透過。`no_code` の付け方も比べる |
| `synchronized` の解放と、その例外表 | ラベルの中に閉じる |

**例外の辺**: 命令が投げうる例外は、JVMS §6.5 の命令ごとの記述に書かれている(V8 と違い、公開の表がある)。正解側は「投げうる命令 × 例外表」を、
型で絞る: 命令の例外の型、`invoke*` は呼び先の `Exceptions` 属性 + 非検査例外、`athrow` は積まれた値の型。例外表の型だけで絞ると、
`catch (IOException)` に `1 / n` からの辺が残る。この絞り込みは正解側で独立に書く(まだ試していない [案])。

**正解役 2: 1 命令ずつの実行**(小さな事例集、辺の被覆 100%)。JDK の JDI(`com.sun.jdi`)で、`StepRequest.STEP_MIN` を使って 1 命令ずつ進め、
メソッド・命令の番号・行の並びを取る。例外は `ExceptionEvent` で、投げた命令と受け取る命令の番号が取れる。`continue` / `break` / `finally` を含む
関数と、例外、ラムダで、期待どおりの並びが取れた [確認: 67 命令、実時間 1.5 秒]。

**到達しない文・確実な代入**: `javac` が受理すること自体が、JLS §14.22 と §16 の検査になる(`return; int x;`、`while (false) { … }`、未初期化の読みを
拒否し、`if (false) { … }` を受理する [確認])。

差 0 = 全メソッドで正解役 1 の三つ組の集合と一致。事例集では、観測した遷移が全部グラフにあり、グラフの全部の辺がどれかの実行で起きる。

### 15.5 データフロー

**正解役 1: バイトコードの到達定義**(静的・全ファイル)。ASM の `Analyzer` と `SourceInterpreter` は、命令ごとに「その局所の枠に最後に書いた命令の
集合」を求める。`LocalVariableTable`(`-g`)で枠を名前に、1 トークン 1 行の写しで命令をソースの位置に戻せば、`dfg` の辺(定義 → 使用)と
そのまま比べられる。

- `for` / `try` / `finally` / `continue` / `break` を含む関数で、手で求めた到達定義と一致した [確認]。
- `java/util` と `java/util/concurrent` の 846 クラス・9,128 メソッド・局所の読み 68,574 件で、解析の失敗 0、**定義の無い読み 0**、7 秒 [確認]。
  グラフとの比較はまだ(グラフが無い)。
- **例外の辺は、投げうる命令からだけ出すように上書きする**。ASM の既定は `try` の範囲の全部の命令から出すので、届かない定義が混ざる
  [確認: 上の関数で、`r += f(i)` の後の `r` が例外用の `finally` に届くことになった。投げうる命令に絞ると消えた]。

答えを持たない範囲:

| 範囲 | 扱い |
|---|---|
| 定数変数の読み(命令に値が埋め込まれる [確認]) | 定義は宣言 1 つ。`getConstantValue` のある変数の読みとして数え、宣言へ結ばれていることを確かめる |
| 到達しない文の中 | `dfg` を持たないことを確かめる |
| `javac` の一時の枠(`finally` の値の退避、パターン、反復子) | `LocalVariableTable` に名前が無い。写した元までたどる |
| `dup` した値(`x = y = f()`、`i++` の値)、同じ文の中の読み書きの順 | 命令の順で決まる。式の中の `Use` は、`iload` / `iinc` の並びと評価の順で対応させる |
| フィールド、配列の要素 | `getfield` / `putfield` の(持ち主、名前)で、どのフィールドかだけを比べる。オブジェクトの区別は範囲外 |
| 値がラムダへ捕まえられる所 | `invokedynamic` の引数の読み。ソースでは、ラムダの中の使用。外側の枠の定義と `ref(closure)` の先が同じことを確かめる |

**正解役 2**: 確実な代入。`javac` が受理した全ファイルで、`dfg` の入り辺の無い局所の読みが 0(定義の漏れの検査。バイトコードを使わない)。

**正解役 3: 変異の検査**: 定義を 1 つ落とす、例外の辺に束縛の後の状態を載せる、条件つきの書き込みで前の定義を消す、`finally` の写しを 1 つにする、など。

### 15.6 呼び出し

**選ばれた宣言**(`ref(access=call)`、`access=method-ref`): §15.2 の `getElement` と、全部の呼び出しで一致。`Call.phase` は
`varargsElement` の有無で「可変長か」だけを比べる(strict と loose の区別は `javac` の外に出ない)。向きを決めて比べる:

- グラフが 1 つに決めた: `javac` と同じ宣言であること(**差 0**)
- グラフが多重定義の候補を残した: `javac` の答えが候補に入っていること(**差 0**)。残した件数と割合を報告する
- グラフが `Unresolved`(受け手の型が分からない): 差に数えない。**件数と割合を報告する**(D1 の段階を上げる判断の材料)

**第二の答え: バイトコードの `invoke*`**(持ち主、名前、記述子)。`javac` の内部の木と独立ではない(同じ `javac` の後の段)が、書かれた式の無い呼び出し
(反復、`close`、ボクシング、`super()`)が見える。持ち主は宣言した型ではなく**受け手の型**(JLS §13.1)なので、上へたどって比べる
[確認: `i.toString()` は `I0.toString`、`v.fi()` は `V.fi`。`getElement` は `Object.toString` と `Ba.fi`]。

**走る本体**(`call` 層):

| 何を | 正解役 |
|---|---|
| 上書きの集合(`type(overrides)`、候補) | `Elements.overrides` を全部の組に(静的・全ファイル)[確認: 小さな例] |
| `dispatch=direct` の理由 | 修飾子と `getPermittedSubclasses` から正解側で計算 |
| 観測した呼び先が、グラフの辺か理由の合う `Unresolved` で説明できる | JDI の `MethodEntryEvent` と、呼び元のフレームの命令の番号 [確認: ラムダは、間に JVM が作ったクラスのフレームが入る] |
| `direct` の辺が実行と食い違わない。`complete=True` の候補の外が呼ばれない | 同じ記録 |

JDI は 1 命令ずつ止めるので遅い。公開プロジェクトのテストには、JDK の ASM で記録の命令を埋め込む Java エージェントを使う [案。試していない]。

### 15.7 型

| 何を | 正解役 |
|---|---|
| 親・インターフェース・`permits` | `TypeElement.getSuperclass` / `getInterfaces` / `getPermittedSubclasses` [確認] |
| 宣言された型、`throws`、型変数の境界 | `asType()` と `getBounds()` の綴りを正規化したもの |
| 式の型 | `getTypeMirror`。求めたものだけ比べ、求めなかった件数を出す。捕捉した型は消去して比べる |
| 関数型インターフェース | ラムダ・メソッド参照の式の型 |
| 暗黙の修飾子 | `Element.getModifiers` |

### 15.8 取り込み・プロジェクト

| 何を | 正解役 |
|---|---|
| import の行き先 | `getElement`。オンデマンドと `static` は、使った名前の要素の持ち主が、その import の型(かその親)であること |
| パッケージ・モジュールの所属 | `Elements.getPackageOf` / `getModuleOf` |
| `module-info` の指令 | `ModuleElement.getDirectives`(今の `check_java_modules.py` は 640 指令を照合済み [文書]) |
| 結合 | 1 本ずつ作って結合した結果と、全部を一度に作った結果が同じ。1 ファイルの変更・追加・削除の後も、最初から作った結果と同じ |

### 15.9 コーパス

| コーパス | 数 | 使う層 | 備考 |
|---|---|---|---|
| JDK 21.0.2 の `src.zip` | 15,405 本・69 モジュール [文書。数は確認] | 全部の静的な層 | モジュールごとに `--patch-module`。`java.base` 3,462、`java.desktop` 2,760、`jdk.localedata` 1,878(データの表が多い)、`java.xml` 1,778 |
| langtools の入力 | 44 本(両者が受理するのは 32)[文書] | 名前、型 | 属性づけまで通る本数は未確認 |
| `tests/languages/java` の例 | 21 本 | 全層 | 新しい構文(record パターンなど)がある |
| 専用の例 | 層ごとに作る | 全層、実行 | JDK のソースに出ない種類(分解パターン、型への注釈など [文書])を埋める |
| 公開プロジェクト(固定版) | §17 D8 | 結合、呼び出し、実行 | JDK には JDK 以外への依存と、普通の業務コードの書き方が無い |

JDK の配布物に入っている `.class` は正解に使わない。JDK 自身は別の設定で作られていて、文字列の連結が `invokedynamic` でなく `StringBuilder` になる
など、命令が違う [確認: `Optional`]。同じ `javac` で作り直す(306 本で 846 クラス、実時間 47 秒 [確認])。

### 15.10 まとめ

| 層 | 主の正解役 | 比べるもの | コーパス | 正解役が答えを持たない範囲と扱い |
|---|---|---|---|---|
| 位置 | `SourcePositions`、`JCTree.pos`、文書コメントの表 | 全ノードの種類・範囲・名前・文書コメント | 全部 | `check_java_positions.py`。Orion の木から `javac` の木を規則で組み立て、同じ木になることを見る。`javac` にだけあるノードは名前つきの分類 4 つ(空の修飾子など)、範囲が構文と合わない `javac` の癖は名前つきの規則で値まで予測する(§15.11) |
| 名前解決 | `Trees.getElement` | 識別子 → 宣言 | 全部 | ラベル → 木から数える + cfg。`import` の `*` と `static` → 使った名前で |
| 型・階層 | `Elements` / `Types` | 親、上書き、式の型 | 全部 | 求めなかった式の型 → 件数を報告 |
| 選ばれた宣言 | `Trees.getElement` | 呼び出し・メソッド参照 → 宣言 | 全部 | なし(試した範囲では、呼び出しの無答 0) |
| 走る本体 | `Elements.overrides`、JDI の記録 | 候補の集合、観測した呼び先 | 全部 / 事例集・公開プロジェクト | プロジェクトの外の子 → `complete=False` と言う。リフレクション → 追わない |
| 制御フロー | バイトコード(1 トークン 1 行の写し) | 三つ組の集合 | 全部 | 命令の出ない文 → `no_code` の一致。式の中の分岐 → 比べない |
| データフロー | バイトコードの到達定義(ASM) | 定義 → 使用 | 全部 | 定数変数、到達しない文 → §15.5。オブジェクトの区別 → 範囲外 |
| 取り込み | `getElement`、`ModuleElement` | 行き先 | 全部 | — |
| 複雑度 | `javac` の木から数え直す | 値 | 全部 | 独立した第二の答えが無い(弱い) |
| 構文エラーの位置 | `JavacTask.parse` の最初の診断 | 受理 / 拒否、位置 | 拒否の台帳、変異 | — |

### 15.11 位置の照合(V0)

`tools/conformance/check_java_positions.py`。Orion の木から、ノードの種類ごとに宣言した規則で `javac` の木を組み立て、`JavaPositionOracle` が出す
木と**先頭から全部**比べる(深さ、種類、始まり、終わり、宣言の名前、名前の位置 `JCTree.pos`、文書コメントの有無と位置)。同じ木でなければ差なので、
`javac` にだけあるノードも Orion にだけあるノードも、規則が名前を挙げて扱わない限り通らない。加えて、

- Orion の全ノードが規則に 1 回ずつ使われる(使われないノードも差)。`javac` に対応するノードが無いもの(`ArrayDimension`、メンバの間の `;`、
  `SwitchBlock` など)は、トークンの並びから求めた範囲と比べる。
- 文書コメントは範囲を比べる(`javac` のコメントの位置と長さを反射で読む。中身が空の `/**/` も)。
- `nameRange` と `ranges` の範囲の文字を読み戻し(ユニコードエスケープと無視される文字を処理して)、AST の文字列と比べる。
- `loc` を `range` から別の方法で計算し直して比べる。
- 変異の検査: 付け終わった位置を 1 か所ずつ変える(種類と欄ごとに、1 つずらす・入れ替える・落とす。2,002 か所)、パーサの写しを壊す(28 種)。
  全部が差として出る。

`javac` にだけあるノード(対応する Orion のノードも欄も無い):

| 分類 | 中身 |
|---|---|
| 空の修飾子 | 修飾子が無い所の `MODIFIERS`。位置なし |
| `<` の所の空の修飾子 | 型変数があって修飾子の無いメソッドの `MODIFIERS`。長さ 0 |
| enum 定数の型 | 定数の型とクラスとして `javac` が書く enum の名前の `IDENTIFIER`。終わりなし |
| コンパクトコンストラクタの引数 | record の頭から写した `VARIABLE` と `MODIFIERS`。終わりなし |

`javac` の範囲が構文の範囲と合わない所(規則が `javac` の値を予測し、Orion は構文の範囲を持つ):

| 所 | `javac` の範囲 |
|---|---|
| 変数と `try` の資源 | 後ろの `,` か `;` を含む。`int a, b` の `b` も宣言の先頭から始まる |
| enum 定数の値(`NEW_CLASS`)と本体 | 引数か本体から始まる(どちらも無ければ名前から、終わりなし)。本体は定数の名前から始まる |
| 最初の型の宣言より前の余分な `;` | 終わりが前のトークンの終わり(始まりより前になる) |
| コンパイル単位 | 最後の宣言で終わる(宣言が無く `;` だけなら、`;` は木に無い) |
| モジュール | `open` を含まず、ファイルの終わりまで。最後のトークンの後ろに `^Z`(U+001A。エスケープで書いたものも。JLS §3.5)があれば、その手前まで |
| 修飾子つきの `var` のラムダの引数 | `var` から |
| 交差型のキャスト | キャストの `(` から |
| 注釈で始まるメソッド参照 | 注釈の後ろから。注釈つきの型は参照の終わりまで。それを最初の被演算子に持つ式(`@X B::c == d`、`@X B::c != null ? d : e`、`@X B::c instanceof D`)も、同じ所から始まる |
| ユニコードエスケープで書いた `>>`・`>>>`(`B<C<D\u003e\u003e x`) | 内側の `>` を 1 文字ずつと数え、エスケープの途中で終わる(最後の `>` だけは正しい)。それで終わるワイルドカードと注釈つきの型も同じ |
| `<T>this(...)` / `<T>super(...)` の `this` / `super` | `<` から |
| `...` の前に注釈がある型 | 注釈の終わりまで |

JDK のソースに出る `javac` の種類は 111。出ない `ANNOTATED_TYPE`・`TYPE_ANNOTATION`・`DECONSTRUCTION_PATTERN` と、上の 2 つの表のうち
JDK に無い形(`case null, default`、余分な `;`、`...` の前の注釈など)は専用の例(`java_position_cases.py`)で比べる。`ANY_PATTERN` と
`TEMPLATE` はプレビュー、`ERRONEOUS` と `OTHER` は受理されるファイルに出ない。

**木の形が違う所が 2 つある** [確認]。どちらも属性づけで必ず拒否される。`@X B::c::d` の注釈を、`javac` は `B::c` 全体に付け、Orion は `B` に付ける
(JLS §15.13)。もう 1 つは、`-1 .x` を `javac` は `(-1).x`、Orion は JLS §15.15 のとおり `-(1 .x)` と読む。数値のリテラルに
メンバは無いので、属性づけまで通るコードには現れない。

## 16. 確かめたことと、確かめていないこと

### 16.1 この案を書くときに動かした条件

- OpenJDK 21.0.2+13(`$ORION_JDK`)の `javac`・`javap`・`java`、`jdk.compiler` の API、`java.base` の中の ASM、`jdk.jdi`。Orion は
  `bc34f65e` の `parse --json` / `graph` / `analyze`。
- 自作の例: 名前と型 2 本(20 行と 6 行)、制御フロー 5 本、呼び出し 1 本、継承と上書き 2 本、モジュール 2 つ(6 本)、誤りの例 12 個、JDI の例 1 本、
  `CharacterRangeTable` の 1 行の例 20 個あまり。
- JDK のソース: `java.base` の `java/util` と `java/util/concurrent`(306 本)の属性づけ・コンパイル・到達定義、`java.sql` の属性づけ。
- ほかの処理と同居した機械で流したので、時間は参考。

### 16.2 呼び出しの標本(D1 の材料)

上の 306 本の、書かれた呼び出しと `new`(匿名クラスを除く)21,620 件を `javac` の API で数えた [確認]。

| 項目 | 件数 | 割合 |
|---|---|---|
| 受け手の型の中で、名前と引数の数だけで 1 つに決まる | 19,254 | 89.1% |
| 多重定義が残る: 引数が全部、変数・定数・キャスト・`new`・その演算 | 1,922 | 8.9% |
| 多重定義が残る: 引数に呼び出しや条件式がある | 442 | 2.0% |
| 多重定義が残る: 引数にラムダ・メソッド参照がある | 2 | 0.0% |
| 受け手が別の呼び出しの結果(`a.b().c()`)。うち総称メソッドの推論が要る | 535 のうち 28 | — |
| 走る本体が静的に 1 つ(コンストラクタ 3,396、`static` 4,486、`private` 1,883、`super` 123、`final` 4,775) | 14,663 | 67.8% |
| 仮想呼び出し | 6,957 | 32.2% |

**この標本は偏っている**: `java.util` は、ラムダ(94)とメソッド参照(26)がほとんど無い古い書き方で、`final` が多い。`stream` を使う普通の
業務コードでは、推論の要る割合がずっと高いはず。D1 の判断には、公開プロジェクトで同じ数を取る。「受け手の型が分かっている」ことを前提にした
数であることにも注意。

### 16.3 確かめていないこと

- 69 モジュール全部のコンパイル(クラスファイルを作る所まで)が誤り 0 で通るか。属性づけは通る(§15.2)。
- 1 トークン 1 行の写しを、大きなファイル・テキストブロック・ユニコードエスケープのあるファイルで作れるか。`java/util` では試していない。
- 例外の型で絞った三つ組の作り方(§15.4)。`invoke*` の `Exceptions` 属性を使う部分。
- 定数の条件の畳み込みの全部の形(§7.6)。
- Java エージェントでの記録(§15.6)。公開プロジェクトのテスト。
- 式の型の計算(§12)の作業量。§17 の見積もりは相対の目安で、測っていない。
- JVMS の節番号と、命令ごとの例外の一覧(文書が手元に無い)。
- 注釈処理(`-proc:none` で全部流した)。

### 16.4 共通スキーマで足りない所

| 足りないもの | 影響 |
|---|---|
| `ref` / `include` の辺に確度の属性が無い | JavaScript の段階で足すものを使う |
| `ref` の `access` に `type` / `method-ref` が無い(JA1 で `java_model.py` に足した。`element`・`import` も)。今の `access=call` は `Use` → `Var` にだけ使う | `java_model.py` に足す。`Call` → `Func` の `ref` は新しい使い方 |
| `type` の `relation` に `implements`・`constraint`・`permits`・`overrides`・`hides`・`throws`・`function-type`・`derived-from`・`uses`・`provides` が無い | 前の 2 つは JavaScript と共用。残りを足す |
| cfg の `branch` に `yield` が無い | 足す |
| cfg の辺に例外の型が無い | `exc_types` を足す |
| 書かれていない宣言の印が無い | `implicit=True` |
| `Var.role` の `field` は C にあり、Python は `attr` | C の `field` を使う |
| `Import` は Python、`With` は Python の語彙 | そのまま使う |
| `list` に `fields` / `modules` が無い | 一覧の追加 |
| CLI とエンジンの分岐が「C か Python」 | 共通の土台の作業(先に終わっていること) |

## 17. 決めていないこと

作業量は相対の目安(小・中・大)で、測ったものではない。

| # | 決めること | 選択肢 | 作業量と効果 | 勧め |
|---|---|---|---|---|
| D1 | **式の型をどこまで計算するか** | (1) しない(名前と引数の数だけで候補)/ (2) 書かれた型と単純な式の型、クラスの型引数の置き換えまで(§12)/ (3) JLS §15.12 と §18 を全部(総称メソッドの推論、ラムダの型) | (1) 小。受け手の型が要る `a.b().c()` やフィールドの多くが解けず、`javac` という全問の正解役がいる利点を使えない / (2) 中〜大。§16.2 の標本では、多重定義の残り 10.9% のうち 8 割が単純な引数 / (3) 大。JLS §18 の実装。差 0 を全部の呼び出しで言える | **(2) を先に、(3) を別の段階で**。(2) は「決めた答えの差 0、決めなかった件数を報告」で受け入れ、公開プロジェクトで未解決の割合を見てから (3) に進むか決める。(2) の型の表現は、(3) で作り直さずに済む形(型変数と型引数を持つ)にする |
| D2 | **仮想呼び出しの表し方** | (1) 選ばれた宣言を `ref`、走る本体を `call` に分ける(§9.1)/ (2) `call` で、宣言された型のメソッドへ `direct`、上書きへ `candidate` | (1) 小。`direct` の意味が全言語でそろう。図は破線が増える / (2) 小。見やすいが、上書きが走るときに `direct` が誤りになる | **(1)**。見やすさは図の側で補う(選ばれた宣言の箱を 1 つ描き、「実装 n 個」と書く。§14) |
| D3 | **JDK と jar の型** | (1) 名前だけ / (2) JDK の公開 API の宣言の表を作って同梱 / (3) 利用者の JDK のクラスファイルを読む / (4) JDK のソースを解析 | (1) 小。`String s` の `s.trim().isEmpty()` も解けず、JDK の多重定義・例外の型の親・関数型インターフェースが分からない / (2) 中。JDK が無い環境でも同じ結果。大きさと、JDK から作った表の許諾の確認が要る / (3) 中。jar も同じ部品で読める。結果が利用者の JDK の版で変わる。`lib/modules` は独自の形式なので、`jmods/*.jmod`(配布物による)か別の手段が要る / (4) 大。遅く、利用者にソースが要る | **(2) を既定、jar は (3) の読み取り部品を `classpath` の指定があるときだけ**。(2) の表は固定版の JDK から道具で作り、`javac` の `Elements` と突き合わせる。**`ct.sym` は使えない**: 21.0.2 の `ct.sym` に入っているのは 8〜20 の分で、21 の宣言は無い [確認]。許諾はユーザの確認が要る |
| D4 | **暗黙の例外の辺** | (1) `throw` 文と呼び出しの `throws` だけ / (2) JVMS の命令の表のとおり全部。`null` にならないと言語が保証するもの(`this`、`new`)だけ除く(§7.3)/ (3) (2) + 値の解析で減らす | (1) 小。`catch (NullPointerException e)` や `finally` へ行く道が欠け、バイトコードと合わない / (2) 中。正解役と全部比べられる。辺が多い / (3) 大。正解役が無い | **(2)**。図では既定で隠す(`catch` に入るものだけ描く) |
| D5 | **暗黙の呼び出し** | (1) 作らない / (2) §9.6 の表(言語の規則が呼び先を決めるもの)/ (3) (2) + ボクシング・文字列の switch など実現の方法も | (1) 0。自作の `Iterator`・`close`・`toString` への呼び出しが見えない / (2) 小〜中 / (3) 中。雑音が増える | **(2)** |
| D6 | **注釈処理**(Lombok など、ソースに無いメンバ) | (1) 対応しない。見つからないメンバの理由に「注釈処理が作る可能性」と書く / (2) Lombok の主な注釈(`@Getter`、`@Data` など)を真似る / (3) 生成されたソースがあれば読む | (1) 小 / (2) 中。正解役は Lombok 自身になり、版の追随が要る / (3) 小 | **(1) + (3)**。(2) は使う人が出てから |
| D7 | **プレビュー機能** | (1) 拒否のまま / (2) `--enable-preview` に当たる指定で受理 | (1) 0 / (2) 中。文法の台帳を作り直す | **(1)**。版を上げる(Java 25 など)のは別の決定にする |
| D8 | **実コードのコーパス** | (A) JDK と langtools と自作の例だけ / (B) + 公開プロジェクトを数本固定 | (A) 小。静的な層は 15,405 本で足りるが、結合・`classpath`・ラムダの多い書き方・テストの実行が弱い / (B) 中 | **(B)**。条件: 許諾が明確、依存が少ない、ソースの生成が要らない、テストが JUnit だけで動く、ラムダと `stream`・record・`sealed`・モジュールをそれぞれ 1 本以上。候補(名前だけ。版・中身・許諾は未確認): Apache Commons Lang、Gson、JUnit 5、jsoup、Guava、Jackson core、Spring PetClinic |
| D9 | 到達しない文の基準 | (1) `javac` が命令を出すか(§7.6 の B)/ (2) JLS §14.22 | どちらも小 | **(1)**。C・Python と同じ考え(コンパイラが刈る枝を刈る)で、比べられる |
| D10 | 初期化子の単位 | (1) クラスに 1 つずつの `static-init` / `instance-init`(§5.1)/ (2) フィールドごと・ブロックごとに `Func`(JavaScript の案と同じ) | (1) 小。順番と例外の流れが正しい / (2) 小。図は細かいが、順番を別に表す必要がある | **(1)** |
| D11 | `static-init` の引き金 | (1) `Type` からの 1 本だけ / (2) 引き金になりうる全部の文から `candidate` | (1) 小 / (2) 中。辺が非常に多い | **(1)** |
| D12 | ビルドの設定 | (1) 読まない(`source_path` / `classpath` の指定だけ)/ (2) Maven・Gradle の標準の形を読む | (1) 0 / (2) 大。Gradle は実行しないと分からない | **(1)** |

D1・D3・D8 はユーザの判断、ほかは司令塔の判断でよいと見る。

## 18. 段階の切り方

段階の名前は、JavaScript の J1〜J11 と紛れないように JA1〜JA11 とする。1 つの段階 = 仕様の確定(この文書の該当する節を直す)+ 実装 + 検査 + 独立した検証役の監査。前の段階の検査を流し直してから次へ進む。
「全ファイル」は `src.zip`・langtools・リポジトリの例・専用の例のうち、`javac` が(属性づけまで)受理するもの。

| 段階 | 中身 | 受け入れ基準 |
|---|---|---|
| **V0** | 位置の付与。全ノードの範囲、文字列の欄の範囲(§4)、`nameRange`、文書コメント。`(x) = 4` の受理(§2.4) | 引き継ぎ書 §3.5 の案: (1) 全 Orion ノードに範囲と行・桁(欠け 0)、(2) 種類ごとに宣言した対応規則で `javac` の範囲と差 0、(3) `javac` の位置ありノードは、対応するノードか名前つきの除外に入る(分類不能 0)、(4) 位置を除いた AST が不変、(5) 変異の検査。加えて、文字列の欄(型・名前)の範囲も `javac` の `IDENTIFIER` / `MEMBER_SELECT` と差 0。**実測**: `src.zip` の 15,405 本で Orion 8,869,464 ノード(位置の欠け 0)、`javac` 11,575,527 ノードの差 0・分類不能 0、読み戻した名前 5,510,783 個と文書コメント 127,357 個の差 0。langtools の受理される 32 本と専用の例・fixtures(76 本)も差 0(§15.11) |
| **JA1** | 宣言のノードと 1 ファイルの名前解決のうち、型の計算が要らないもの(§5、§6)。`File` / `Type` / `Func` / `Var` / `Use` / `Block`、`ast`・`ref` 層。属性づけの正解役 `JavaAttrOracle` | 局所変数・引数・型変数・パターン変数・修飾の無いフィールド(同じファイルの中で宣言されたもの)が、全ファイルで `getElement` と差 0。決めなかったものは理由ごとの件数(使う所と宣言の間に、親をまだ解けない型が挟まる名前は、継承したメンバに隠されうるので決めない)。§6.3・§6.4 の表が全部一致。変異を全部検出。**実測**: JDK のソース 15,399 本の使用 3,830,481 個で違う宣言 0、局所変数・引数・パターン変数・型変数などの未解決は「たどれない親」の内側の 3,495 個だけ(§15.3)。事例集 239 例、変異 129 種を全部検出 |
| **JA2** | ソースの無い型の宣言(D3)、型の階層、複数ファイルの宣言の結合、import とモジュール(§10、§11、§13) | 型の名前・親・`permits`・上書き・暗黙のメンバ・暗黙の修飾子が、全ファイルで差 0(未解決 0)。同梱の表が `Elements` と差 0 |
| **JA3** | 式の型(§12)と、選ばれた宣言(§9.4)。残りのノード(式・呼び出し)、`list`、`analyze` の接続 | 決めた答え(フィールド・メソッド・式の型)が差 0、残した候補に `javac` の答えが必ず入る、未解決と候補の割合を報告。呼び出し・文・import の一覧が `javac` の木と差 0。`analyze` が空の成功を返さない |
| **JA4** | 制御フロー(§7)。1 トークン 1 行の写しと、JDI の記録 | 三つ組がバイトコードと全メソッドで差 0。事例集で説明できない遷移 0・辺の被覆 100%。`reachable` / `no_code` が一致 |
| **JA5** | データフロー(§8) | 定義 → 使用の組が、バイトコードの到達定義と全メソッドで差 0。定義の無い局所の読み 0(全ファイル)。変異を全部検出 |
| **JA6** | 走る本体(§9.2、§9.3、§9.5、§9.6) | 候補の集合が `Elements.overrides` から計算したものと差 0。事例集の実行で、説明できない呼び先 0・`direct` の食い違い 0・`complete=True` の反証 0 |
| **JA7** | キャッシュ、並列、`classpath`(§13) | 1 ファイルの変更・追加・削除で、作り直した結果と、最初から作った結果が同じ |
| **JA8** | 図(§14)、エンジンの接続 | 4 種類 × 4 形式が事例の全部で作れ、実務規約(C §8.1)の検査を通る。ほかの言語の図が不変 |
| **JA9** | 実コード: 公開プロジェクト(D8)で全層の検査とテストの実行の記録 | 静的な層の差 0、説明できない呼び出し 0、`direct` の食い違い 0。時間とメモリの実測。未解決の割合から D1 の (3) を判断 |
| **JA10** | (D1 で決めたら)総称メソッドの推論、ラムダの型(JLS §15.12.2.6、§18) | 全ファイルの全部の呼び出しで、選ばれた宣言が差 0・未解決 0 |
| **JA11** | 構文エラーの位置(§2.4)、寛容モード | 拒否の台帳・langtools・変異(固定の種)で、最初の誤りの位置が `javac` と差 0。台帳は両者の位置を別々に固定するのをやめ、差があれば失敗にする。寛容モードは、壊れていない部分のグラフが、その部分だけのファイルと同じ |

順番の理由:

- V0 が全部の前提(正解役との突き合わせは位置で行う)。
- JA1 → JA2 → JA3: 継承したメンバと受け手の型には階層が要り、階層には複数ファイルの型の名前が要る。だから Java では、**結合の中心(宣言の収集と import)が
  呼び出しより前に来る**(Python・JavaScript とは逆)。
- 制御フロー(JA4)は、例外の型と `throws`(JA2・JA3)、定数変数(JA1)を使う。例外の辺以外は JA1 の後に始められる。
- データフロー(JA5)は JA1 と JA4 を使う。走る本体(JA6)は JA3 だけを使うので、JA4・JA5 と並行できる。
- JA11 の「位置」は V0 の後ならいつでも始められる(完成の基準に入っているので、最後に残さないほうがよい)。
