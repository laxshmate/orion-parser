# Python 属性つき統合グラフ 仕様書

状態: 起草(2026-12-07)。対象: `src/orionparser/languages/python` の自作パーサが出す AST。
C の仕様 [c-property-graph-spec.md](c-property-graph-spec.md) と同じ枠組み(ノード種別・辺の層・図の共通形・描画)を使う。
ここには Python で違う点だけを書く。

## 1. 目的と原則

C と同じ。Python のソースを 1 つの属性つきグラフ(`networkx.MultiDiGraph`)にし、コールツリー・フローチャート・DFD・
クラス図をそのグラフのビューとして出す。

1. 関係は辺、固有の値は属性。式は演算子 1 つを 1 ノード。
2. 全ノードが元ソースの `file` と `line` と `col` を持つ。
3. 解けないものは解けたと言わない。Python は動的なので、呼び先や型が決まらない箇所が C より多い。
   決まらないものは理由つきの `Unresolved` にし、確定(`direct`)・候補(`candidate`)・未解決(`unresolved`)を辺の属性で分ける。
4. パーサの AST は変えない。追加情報は AST の外に持つ。
5. 既存の解析(`src/orionparser/analysis/*.py`)と GUI・VS Code 拡張の出力は壊さない。載せ替えは検証が済んでから。

## 2. 構成

```
src/orionparser/graph/
  py_builder.py   Python の AST → 統合グラフ
  py_project.py   複数モジュールの結合(import の解決)
  model.py        C と共用の定数(Python 用の追加はここに足す)
  views.py / render.py   C と共用。Python 用の図(クラス図)を足す
tools/conformance/
  py_ast_oracle.py     CPython の ast / symtable から正解を取り出す
  check_py_graph.py    コーパスでグラフと正解を突き合わせる
```

## 3. ノード(C との違い)

共通属性は C と同じ(`kind`, `file`, `line`, `col`, `end_line`, `text`)。`variants`・`from_macro`・`in_system_header` は持たない。

| kind | Python での意味 | 固有の属性 |
|---|---|---|
| `File` | モジュール | `path`, `module`(ドット区切りの名前。分かるとき) |
| `Func` | `def` / `async def` / `lambda` | `name`, `qualname`(`Class.method`、`outer.<locals>.inner`), `is_async`, `is_lambda`, `is_method`, `is_generator`, `decorators`, `doc`(docstring の 1 行目), `complexity` |
| `Type` | `class` / `type` 文 | `name`, `qualname`, `category`(`class`/`alias`), `bases`(書かれたままの式), `decorators`, `doc` |
| `Var` | 変数・引数・属性・import した名前 | `name`, `role`(`global`/`local`/`param`/`free`/`cell`/`attr`/`import`/`classvar`), `scope`, `annotation`, `param_kind`(`posonly`/`normal`/`vararg`/`kwonly`/`kwarg`), `has_default` |
| `Block` | スコープを作らない入れ子(本体) | `depth` |
| `Sel` | 選択 | `type`(`if`/`match`/`case`/`try`/`except`/`else`/`finally`) |
| `Loop` | 反復 | `type`(`for`/`while`/`async for`/`comprehension`) |
| `Jump` | 飛び越し | `type`(`return`/`break`/`continue`/`raise`/`yield`/`yield from`/`await`) |
| `With` | `with` / `async with` | `is_async` |
| `Ope` | 演算子 1 つ | `type`(`Assign`/`AugAssign`/`AnnAssign`/`Binary`/`Unary`/`Bool`/`Compare`/`Ternary`/`Subscript`/`Attribute`/`Slice`/`Starred`/`NamedExpr`/`Lambda`/`Display`/`Comprehension`/`FString`/`Delete`), `name`(`+`、`and`、`in` など) |
| `Call` | 呼び出し | `callee_name`(ドット区切りの綴り。式なら空), `resolved`(`direct`/`method`/`class`/`imported`/`builtin`/`dynamic`/`unknown`), `reason` |
| `Use` | 名前の使用 | `name`, `access`(`read`/`write`/`del`/`call`) |
| `Num` / `Str` | 定数 | `raw`, `value` |
| `Import` | `import` / `from … import` | `module`, `names`(`(name, asname)` の列), `level`(相対 import の深さ) |
| `Unresolved` | 解決できなかった対象 | `name`, `what`, `reason` |
| `Entry` / `Exit` | 関数・モジュール・クラス本体の入口と出口 | — |

## 4. 辺(C との違い)

層は C と同じ名前を使う。`include` 層は import を表す。`type` 層は継承と注釈を表す。

| layer | Python での意味 | 属性 |
|---|---|---|
| `ast` | 構文上の包含 | `role`, `index` |
| `cfg` | 実行順 | `branch`(`flow`/`true`/`false`/`case`/`loop-back`/`break`/`continue`/`return`/`raise`/`except`/`finally`/`else`) |
| `ref` | Use → Var/Func/Type | `access` |
| `dfg` | 定義 → 使用(関数内の到達定義) | `var` |
| `call` | Call → Func/Type/Unresolved | `certainty`(`direct`/`candidate`/`unresolved`), `via` |
| `type` | Type → Type(継承)、Var/Func → 注釈 | `relation`(`inherits`/`annotation`/`returns`/`decorated-by`) |
| `include` | File → File/Unresolved(import) | `line`, `names` |

### 4.1 スコープと名前解決

CPython の規則どおりに解く。モジュール・クラス本体・関数(lambda を含む)・内包表記がそれぞれスコープを作る。

- 関数の中で代入される名前は、`global` / `nonlocal` 宣言が無ければその関数の局所。
- クラス本体の名前は、その中の関数からは見えない(関数は外側の関数かモジュールへ飛ぶ)。
- 内包表記の反復変数は内包表記のスコープ。最初の反復対象の式だけは外側のスコープで評価する。
- `:=` の左辺は、内包表記の外側の関数スコープに束縛する。
- 各スコープの各名前の分類(`local`/`param`/`global`(明示/暗黙)/`free`/`cell`/`import`)は、
  標準ライブラリの `symtable` の結果と一致させる(§6)。

### 4.2 呼び出しの解決

| `resolved` | 条件 | 辺 |
|---|---|---|
| `direct` | 呼び先が名前で、その名前がスコープ規則で 1 つの `def` に束縛され、同じスコープで再束縛されない | Func へ `direct` |
| `class` | 同じ条件でクラスに束縛(インスタンス化)。`__init__` があればそれへも `candidate` | Type へ `direct` |
| `method` | `self.m()` / `cls.m()` で、そのクラスか基底クラス(このモジュール・プロジェクト内で解ける範囲)に `m` がある | Func へ `candidate`(継承やサブクラスで上書きされうるので確定にしない) |
| `imported` | import した名前、または `mod.f` で `mod` が import したモジュール | プロジェクト内で解ければ Func へ `direct`、外なら Unresolved(`reason`: プロジェクト外のモジュール) |
| `builtin` | どのスコープにも束縛が無く、`builtins` にある名前 | Unresolved ではなく `builtin` として名前だけ持つ |
| `dynamic` | 呼び先が属性・添字・呼び出し結果などで、受け手の型が決まらない | Unresolved(`reason` に理由) |
| `unknown` | 名前がどこにも束縛されず、builtins にも無い | Unresolved |

「直接呼び出しの列」(§6 の突き合わせの単位)は、関数ごとに、その本体(入れ子の関数・クラス・lambda の本体は除く。
内包表記は含む)にある全 `Call` の `callee_name` を前順で並べたもの。呼び先が名前でも属性の連鎖でもない式のときは `<expr>`。

### 4.3 cfg

文を節点とし、スコープ(モジュール・クラス本体・関数)ごとに `Entry` から `Exit` までをつなぐ。

- `if` / `elif` / `else`、`while` / `for` とその `else`、`break` / `continue`、`return`、`raise`。
- `try`: 本体の各文から、対応する `except` の先頭へ `except` の辺(例外はどの文からでも起きうる)。`else` は本体の正常終了後、
  `finally` はすべての出口を通す。
- `with`: 本体の前後に入口と出口。`match`: 対象から各 `case` へ `case`。
- `complexity` = 分岐点 + 1。分岐点は `if`・`elif`・`for`・`while`・`except`・`case`・`and`/`or`・条件式・内包表記の `for` と `if`・`assert`。

### 4.4 dfg

関数内の到達定義。定義は 代入・拡張代入・注釈つき代入・`for` の反復変数・`with … as`・`except … as`・`import`・引数・`:=`・`del`。
属性と添字への代入(`a.x = …`、`a[i] = …`)は `a` の「部分的な書き込み」として印を付け、`a` の定義は消さない。

## 5. 図

| kind | 作り方 |
|---|---|
| `calltree` | call 層。`certainty` で線種を分ける(確定=実線、候補=破線、未解決=点線) |
| `flowchart` | 1 関数(またはモジュール本体)の cfg 層 |
| `dfd` | 1 変数の ref/dfg 層 |
| `classgraph` | type 層。クラスと基底クラス、メソッド、クラス変数・インスタンス変数(`self.x = …` から) |

実務規約(20 ノードの警告、深さで切ったら図に明示、差分は色と文字)は C と同じ。和名は docstring の 1 行目。

## 6. 検証

正解役は CPython 自身(`ast` と `symtable`)。同じソースを両方に渡す。

| 何を | 正解 |
|---|---|
| スコープの一覧(関数・クラス・lambda・内包表記の qualname と行) | `ast` をたどって作る |
| 関数ごとの直接呼び出しの列(§4.2) | `ast.Call` の `func` の綴り |
| 関数ごとの文の数(`if`/`for`/`while`/`try`/`except`/`with`/`match`/`case`/`return`/`raise`/`yield`/`await`/`assert`/`break`/`continue`、条件式、`and`/`or`、内包表記) | `ast` の該当ノードの数 |
| 各スコープの各名前の分類(§4.1) | `symtable` |
| import の一覧(モジュール・名前・別名・相対の深さ) | `ast.Import` / `ast.ImportFrom` |
| クラスの基底クラスとデコレータ(書かれたままの式を正規化したもの) | `ast.unparse` |

- コーパス: CPython の標準ライブラリ(この PC の Python 3.13 の `Lib/`)、リポジトリの実コード用フィクスチャ、
  このリポジトリ自身(`src/` と `tests/`)。CPython が構文エラーにするファイルと、自作パーサの対象外の版の構文は、
  理由つきで対象外として 1 件ずつ出す。
- 比較はグラフのノードと辺から取る(AST を数え直さない)。
- 呼び出しの解決(`direct` / `method` / `imported` …)には `ast` に同じ形の正解が無い。次で確かめる:
  (a) 期待値を固定したテスト、(b) 実行による確認 — 純粋な関数だけの小さなモジュールを実際に import して呼び出しを記録し
  (`sys.setprofile`)、実行時に起きた「呼び出し元 → 呼び先」がすべて、グラフの `direct` か `candidate` の辺に含まれること
  (`direct` の辺が実行時の呼び先と食い違ったら誤り)。
- 独立した検証役が、意地悪な自作ファイル(デコレータ、クロージャ、`global`/`nonlocal`、内包表記の入れ子、
  クラス本体のスコープ、`match`、`:=`、`try`/`finally` の中の `return`、同名の再束縛、条件つきの `def`、
  スター import)で突き合わせる。

## 12. 実装で確定した細部(2026-12-07)

§3〜§6 の表に書ききれない規則。`src/orionparser/graph/py_builder.py`・`py_model.py`、
`src/orionparser/languages/python/positions.py`、`tests/graph_py/` はこの節に従う。

### 12.1 位置(位置表)

- `languages/python/positions.py` の `parse_with_positions(source)` は `parser.parse_detailed(source)` の結果を包み、
  `parse_source(source)` と**同じ構文木**と、木の外の位置表 `positions[id(dict)] = (start, end)`、f-string の文字列部分と
  書式指定の範囲 `extra[(id(持ち主), 欄, 番号)]` を返す(§13.4)。位置は字句解析器(`tokenizer.py`)が元のテキストから
  直接出す(コメント・`\` 継続行・BOM・`\r\n`/`\r` を自分で読む)ので、前処理の再生は不要になった。
- `line` は 1 始まり。`col` は **1 始まりの文字数**(CPython の `col_offset` は 0 始まりの UTF-8 バイト数)。
  `end_line` / `end_col` は最後の文字の位置。範囲の取り方は CPython と同じ(全ノードで突き合わせ、§13.5)。
- 位置の無い辞書は親の位置を使い、`graph.graph["fallbacks"]` に数える(全コーパスで 0)。

### 12.2 パーサ(§13 で作り直し)

第 1 段階で加えた個別の修正(内包表記の節・ソフトキーワード・かっこつき with・連鎖代入・`yield a, b`・
コメント末尾の `\`)は、§13 の作り直しで不要になった(作り直した文法と字句解析器が CPython と同じに扱う)。

### 12.3 ノードの細部

- `Stmt`(`pass`/`global`/`nonlocal`/`assert`)を足す(`py_model.STMT`)。`Delete` は `Ope(type=Delete)`。
- `if` の `elif` は `Sel(type=if, is_elif=True)`。内包表記の `if` は `Sel(type=comp-if)`(`if` 文と分けて数える)。
  `try` の `else` / `finally` は `Sel(type=else/finally)`(cfg の合流点)。`if` 文の `else` には節点を作らない(`Block`)。
- 本体(suite)は `Block`。内包表記はスコープだが `Func` にはせず `Ope(type=Comprehension, name=listcomp…)` に
  `qualname` と `scope_key` を持たせ、`for` 節ごとに `Loop(type=comprehension)`。
- `match` のパターンは `Ope(type=Pattern, name=class/sequence/mapping/as/|/*/**/value/_)`。クラスパターン
  `Point(x=0)` は `Call` にしない(CPython の `MatchClass`)。捕獲名は `Use(access=write)`。
- `True`/`False`/`None`/`...` は `Num`(`raw` に綴り)。`Call` は `callee_name` に加えて `callee`(式なら `<expr>`)を持つ。
- スコープの節点(`File`・`Func`・`Type`・`Ope(Comprehension)`・PEP 695 の `Block(scope_kind=…)`)は
  `scope_key` = `qualname#n`(同じ qualname のスコープを位置順に 1, 2, …)。
- PEP 695: def / class / `type` 文の型引数のスコープは `Block(scope_kind="type params",
  qualname="…<generic parameters of 名前>")`(持ち主から `ast(role=type_params)`)、型引数の上限・既定値は
  `Block(scope_kind="type variable", qualname="<generic parameters of 名前>.T", type_param, which=bound/default)`、
  `type` 文の値は `Block(scope_kind="type alias")`。symtable と同じく、ジェネリックな def の注釈とジェネリックな class の
  基底は型引数のスコープで名前を解決する。型引数のスコープは qualname の上では透過(`C.m`、compile.c と同じ)。
- 位置専用引数は `Var(param_kind="posonly")`。`with` は入口 `With(part=entry)` と出口 `With(part=exit)`
  (`ast(role=exit)`、`__exit__` の位置 = 文の終わり)。

### 12.4 Var = CPython の symtable の項目

- `Var` は symtable.c(3.13)の解析を移植した結果の、**表(テーブル)ごとの名前ごとに 1 つ**。
  属性 `binding`(`local`/`cell`/`free`/`global-explicit`/`global-implicit`)と `flags`(`def_local+use` のように
  symtable の旗の名前を `+` でつないだもの。`def_global`/`def_local`/`param`/`nonlocal`/`use`/`free_class`/`import`/
  `annot`/`comp_iter`/`comp_cell`)。名前は変形後(クラス内の `__x` は `_C__x`)。スコープの節点から `ast`
  辺(`role=symbol`)で結ぶ。
- PEP 709 で list/set/dict 内包表記はインライン化され、表を持たない(名前は外側の関数の表に入る)。生成式は表を持つ
  (暗黙の引数 `.0` も `Var(role=param)`)。内包表記の反復変数が外側の名前と同じとき、外側の表には外側の項目だけが
  残るので、内包表記の中だけの `Var(comprehension=True)` を別に作る(この Var は symtable の比較に入れない)。
- `Var(free)` → 閉じ込めた外側の `Var(cell)` へ `ref(access=closure)`。関数の中の `Var(global)` → モジュールの
  `Var` へ `ref(access=global)`。メソッドの第 1 引数 `self` の属性への代入 `self.x = …` は `Var(role=attr, scope=クラス)`
  を作り、`Ope(Attribute)` から `ref`。
- `from __future__ import annotations` があると CPython 3.13 の symtable は注釈を訪れない。同じに扱う。

### 12.5 qualname

compile.c の `compiler_set_qualname` と同じ: 関数の子は `外.<locals>.名前`、クラスの子は `クラス.名前`、
生成式の子は `外.<genexpr>.名前`(`<locals>` を挟まない)、親で `global` 宣言された def/class は名前だけ。
インライン化された内包表記はコードオブジェクトを持たないので、その中の lambda などは外側の関数の子
(`f.<locals>.<lambda>`、3.12 以降の実行時と同じ)。スコープ一覧の上では内包表記自体を `f.<locals>.<listcomp>` と呼ぶ。

### 12.6 呼び出しの解決(§4.2 の補足)

- `resolved` に `candidate` を足す: 名前が複数の def/class に束縛される(条件つきの def・再定義)、または
  デコレータつきの def。辺は各 def へ `candidate`。デコレータがこのモジュールの def で `return wrapper` のように
  入れ子の def を名前で返すなら、その def へも `candidate(via=decorator)`(デコレータ工場は 2 段たどる)。
- `class`: Type へ `direct`、MRO(このモジュールで解ける基底を深さ優先)の最初の `__init__` / `__new__` へ `candidate`。
- `method`: `self.m()` / `cls.m()`(第 1 引数で、`staticmethod` でない def)、`C.m()`(C が 1 つの class に束縛)、
  `super().m()`。辺は MRO で最初に見つかった def と、このモジュール内のサブクラスの上書き(`self.m()` のみ)へ
  `candidate`。見つからない(インスタンス属性の関数など)ときは `dynamic`(Unresolved、理由つき)。
- `imported`: import で束縛された名前・`mod.sub.f`。Unresolved の名前は import 元をたどった綴り
  (`from ..pkg import other as o; o()` → `..pkg.other`)。プロジェクト結合は次の段階。
- 引数に def の名前(または lambda)を渡す呼び出しには、その def へ `candidate(via=argument)` を足す
  (`map(f, xs)`・`sorted(key=f)` で実行時に f が呼ばれるのを覆う)。
- `builtin` は辺を持たない。

### 12.7 cfg の細部

- `try` 本体の各文から最初の `except` 節へ `except`。`except` 節どうしは `false` でつなぎ、最後の型つき節は外側へ `raise`。
- `finally` と `with` は「枠」: 中の `return` / `break` / `continue` / 例外は記録し、枠を閉じるときにそこを通して出す。
  - `finally` の本体は、通常の経路に 1 回、**それを横切る出口の種類ごとにもう 1 回**、文の節点の cfg 専用の写し
    (`copy_of` = 元の節点の ID、`copy_reason` = return / break / continue / raise、ast 辺なし、`scope_key` なし)として
    敷く。写しの `finally` の終わりからは、その種類の本来の行き先(関数の出口・ループの後・ループの頭・外側の例外の行き先)
    へ出る。dfg では写しは元の節点の定義・使用を持つ。
  - `with` は出口の節点 `With(part=exit)` 1 つを、本体の正常終了と全種類の出口が通る(`__exit__` は 1 つの呼び出し)。
- `match` は対象から各 `case` へ `case`、無条件に当たる `case`(捕獲・`_`、ガード無し)が無ければ対象から後続へ `false`。
- `Func` の `complexity` = 1 + 本体の `if`・`elif`・`for`・`while`・`except`・`case`・`and`/`or`・条件式・内包表記の
  `for`/`if`・`assert` の数。

### 12.8 dfg の細部

内包表記の反復変数は内包表記の中だけで定義から使用へ結ぶ(関数の到達定義に混ぜない)。`a.x = …` / `a[i] = …` の
`a` は `Use(partial=True)` で、読みであり、かつ `a` の定義を消さない定義でもある。

### 12.9 突き合わせの定義(§6)

- 呼び出しの列: スコープが評価する `Call` の `callee` を、文字の上の前順(位置順、同じ位置なら長いほうが先)で並べる。
  デコレータ・既定値・注釈・基底クラス・クラスのキーワードは外側のスコープの、内包表記の全体は最も近い
  module/def/lambda/class の分(CPython の評価の場所)。
- 文の数: `if`(`elif` を含む)/`for`/`while`/`try`/`except`/`with`/`match`/`case`/`return`/`raise`/`yield`/
  `yield from`/`await`/`assert`/`break`/`continue`/条件式/`and`・`or` の演算子の数/内包表記/その `for` 節/`if` 節。
- 名前の分類: symtable の表(モジュール・クラス・関数・lambda・生成式・PEP 695 の型引数 / 型変数 / 型別名)ごとに、
  名前 → `binding:flags`。PEP 695 の上限・既定値・型別名の値は遅延評価される別スコープなので、呼び出しの列と文の数に
  入れない(どの module/def/lambda/class の分でもない)。
- 基底・キーワード・デコレータ: グラフは書かれたままの綴りを持ち、比べるときだけ両側を `ast.unparse` で正規化する。
- 対象外: CPython が拒否するファイルだけ。自作パーサが解析できないファイルがあれば構文で分類して 1 件ずつ出す
  (現在 0 件)。

### 12.10 未対応

- かっこつきの注釈つき代入 `(x): int = 1` の `simple=0` は区別する(`_paren`)。未対応として残るものは無い
  (旧 12.10 の PEP 695・PEP 701・位置専用引数・with の出口・finally の写しはすべて実装した)。
- `from __future__ import annotations` のある 3.14 以降の注釈スコープ(PEP 649)は対象外(3.13 の symtable に合わせる)。

### 12.11 実測

§13.6 を参照(第 1 段階の値は git の履歴にある)。

## 13. パーサの作り直しと CPython との突き合わせ(2026-12-07)

### 13.1 構成

```
src/orionparser/languages/python/
  tokenizer.py   字句解析(CPython 3.13 の tokenize と同じトークン列: 種類・綴り・位置)
  adapter.py     トークン → PLY のトークン(予約語、ソフトキーワード match/case/type、かっこつき with)
  grammar.py     文法(PLY / LALR(1)、CPython の Grammar/python.gram を LL(1) 時代の階層形で書いたもの)
  parser.py      parse_source / parse_detailed(木・位置表・エラー)
  lexer.py       PythonLexer.tokenize: 従来のトークン辞書(型名は従来どおり)を tokenizer から作る
  positions.py   parse_with_positions(グラフ用の位置つきの入口)
tools/conformance/
  check_py_tokens.py      tokenize と字句を全コーパスで比較
  check_py_ast.py         ast.parse と木を全コーパスで比較(構造・全ノードの位置)
  check_py_rejections.py  CPython が拒否する入力を自作も拒否するか
  check_py_tables.py      PLY の表(生成規則・状態・競合)
```

旧 `rules/*.py`・`precedence.py`・`tokens.py`(LALR 競合 shift/reduce 207・reduce/reduce 59)と旧字句解析器の後処理
(`COMP_FOR`・`LAMBDA_COLON`・`MATCH_KW` などのトークンの付け替え、型引数の削除、`/` の削除)は削除した。

### 13.2 文法

- 式は `test` > `or_test` > `and_test` > `not_test` > `comparison` > `bitor` > `xor` > `and` > `shift` > `arith` > `term` >
  `factor` > `power` > `await_primary` > `primary` > `atom` の階層で書き、優先順位表を使わない。**LALR の競合 0**
  (397 生成規則・663 状態)。
- PEG でしか素直に書けない所は字句段で決める(`adapter.py`): 行頭の `match` は、その論理行がかっこの外の `:` で終わり、
  次が NEWLINE INDENT `case` のときだけ予約語。`case` は match の本体の直下の行頭だけ。`type` は `type 名前 [...]? =` のとき
  だけ。`with (` … `)` `:` は PEP 617 のかっこつき項目(中が生成式・`yield` のときを除く)。
- CPython が構文解析の段で出すエラー(`invalid_*` 規則: 代入・削除できない対象、引数の順序、`/`・`*` の重複、
  かっこの無い生成式、キーワード引数の後の位置引数、`except` と `except*` の混在、パターンの順序、`(*a)` など)は、
  文法の動作で検出して `errors` に記録し、木はそのまま返す(エラー耐性は保つ)。
- エラー耐性: 文の途中の構文エラーは `statement : error NEWLINE` で `ErrorNode` になり、続きを読む。
  `parse_detailed(...).errors`(`line, col, message`)と `PythonPipeline.analyze_file(...).success` / `errors` で、
  回復した木と正しくパースできた木を区別できる(以前は `ErrorNode` があっても `success=True` だった)。

### 13.3 構文木の形(既存の解析との互換)

既存のキーの意味は変えず、足りない情報をキーで足した。

| 追加 | 意味 |
|---|---|
| `_paren: True` | かっこで囲まれた式(比較の連鎖・`and`/`or` の平坦化・`del (a, b)`・注釈つき代入の `simple` を CPython と同じに区別する) |
| `posonly: True`(引数) | `/` より前の引数 |
| `type_params`(FunctionDef / ClassDef / TypeAlias) | `{"type": "TypeVar"/"TypeVarTuple"/"ParamSpec", "name", "bound", "default"}` の列 |
| `simple`(AnnAssign) | CPython の `simple` |
| `is_async`(内包表記の節) | `async for` |
| `s` / `bytes` / `kind`(Str) | 文字列の値(エスケープを解いた str / bytes)、bytes か、`u` 接頭辞 |
| `parts`(Str、f-string のとき) | 文字列部分(str)と `{"type": "FormattedValue", "value", "conversion", "format_spec"}` の列 |
| `Yield` / `YieldFrom` を式として | `x = yield y` など。文の位置の `yield` は従来どおり文の型 |
| `star: True`(ExceptHandler) | `except*`(従来から) |

比較の連鎖と `and` / `or` は従来どおり 2 項の入れ子(`_paren` の無い入れ子が連鎖)。`del a, b` は `target` が
かっこ無しの Tuple。非 ASCII の識別子は NFKC で正規化する(CPython と同じ)。`_line` は元のテキストの行
(以前は前処理で `\` 継続行を連結した後の行)で、全ての辞書に付く。

### 13.4 位置

全ての辞書の範囲を還元ごとに記録する。CPython と範囲の取り方が違う所は動作で直す: `elif` は `elif` から、
`async def/for/with` は `async` から、引数は名前から注釈の終わりまで(既定値を含まない。`*args` は名前から)、
唯一の引数の生成式は呼び出しの `(` から `)` まで、f-string の置換フィールドは `{` から `}` まで、文字列部分は
連結を含めた範囲(`{{` の 2 つ目の括弧を含む)、書式指定は `:` から `}` の前まで。

### 13.5 突き合わせの方法

- `check_py_ast.py`: 両方の木を `ast.dump(..., include_attributes=False)` 相当の入れ子タプル(ノード型と CPython の
  `_fields` の順の欄、`ctx` を含み `type_comment` を除く)に、**別々の関数**で変換して比べる。自作の木に情報が無くて
  CPython の形を作れない所は `<missing: …>` と書いて数える(握りつぶさない)。構造が一致したファイルでは、全ノードの
  位置(行・桁・終端)を前順で並べて比べる(CPython の `col_offset` は UTF-8 のバイト数なので文字数に直す)。
- `check_py_tokens.py`: `tokenize.generate_tokens` と、種類・綴り・開始・終了を全トークンで比べる。
- `check_py_rejections.py`: CPython の `test_syntax.py` の doctest と `_check_error` / `check_syntax_error` の引数、
  および正しいファイルから区切り子を 1 つ消した変異(既定 2,000 本、固定シード)について、CPython(`ast.parse`、
  通れば `compile`)と自作の受理・拒否を比べる。`compile` でだけ出るエラー(symtable・コンパイラの段)は別枠。

### 13.6 実測(2026-12-07、Python 3.13.1、`--jobs 3`)

出力の全文は `C:\tmp\orion-py\`(check_py_ast.txt ほか)。

| 項目 | repo | fixtures | parser_sample | stdlib |
|---|---|---|---|---|
| ファイル | 358 | 164 | 1,458 | 1,735 |
| `check_py_ast`: 構造が完全一致 / 不一致 / パーサ失敗 | 358 / 0 / 0 | 162 / 0 / 0 | 1,458 / 0 / 0 | 1,731 / 0 / 0 |
| 対象外(CPython が拒否) | 0 | 2 | 0 | 4 |
| `check_py_tokens`: tokenize と一致 / トークン数 | 358 / 864,829 | 162 / 1,525,949 | 1,458 / 552,126 | 1,731 / 5,831,605 |
| `check_py_graph`: 一致 / 不一致 / パーサ失敗 / スコープ数 | 358 / 0 / 0 / 8,589 | 162 / 0 / 0 / 15,658 | 1,458 / 0 / 0 / 8,382 | 1,731 / 0 / 0 / 82,757 |

- 位置: 構造が一致した 3,709 ファイルの全 4,496,480 ノードで、行・桁・終端行・終端桁がすべて CPython と一致(100.000%)。
- `check_py_rejections`: CPython の構文テストの例 503 件 — 両方拒否 392、両方受理 19、CPython の構文解析が拒否して自作が
  受理 0、逆 0。構文解析の後の段(symtable / コンパイラ)のエラー 92 件(関数の外の `yield`/`return` 18、`__debug__` への
  代入 13、ループの外の `break`/`continue` 15、型引数・型別名の中の `yield`/`:=`/`await` 31、`global`/`nonlocal` の誤用 9、
  キーワード引数の重複 2 など)は自作が受理する(意味検査は行わない)。区切り子を 1 つ消した変異 2,000 本 — 両方拒否 1,652、
  両方受理 348、食い違い 0。
- PLY の表: 397 生成規則・663 状態・競合 0(作り直し前: 299 生成規則・591 状態・shift/reduce 207・reduce/reduce 59)。
- 速度: 標準ライブラリ 1,735 ファイルを `parse_source(run_pipeline(…))` で読む時間(3 並列)は 298.1 秒 → 26.2 秒、
  CPU 時間の合計 888.5 秒 → 77.8 秒。`check_py_graph` の全コーパスは 458 秒 → 82 秒。最大のグラフは
  `test/test_typing.py` の 59,309 ノード・96,316 辺(tracemalloc 下で 13.1 秒・最大 184 MiB)。
- 実行による確認(24 モジュール・97 通り): (i) 説明できない 0、(ii) 誤った direct 0。

