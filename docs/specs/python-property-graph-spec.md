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

- `languages/python/positions.py` の `parse_with_positions(source)` が、既存の `parse_source(run_pipeline(source)[0])` と
  **同じ構文木**(`json.dumps` で一致、テストで固定)と、木の外の位置表 `positions[id(dict)] = (start, end)` を返す。
  専用のパーサ実体の生成規則の動作を包んで還元ごとに記録する(共有の singleton は触らない)。字句は `PythonLexer` の
  後処理をそのまま使い、トークンの値に位置を持たせた `str` の派生で運ぶ(パーサの動作に渡す値は素の `str`)。
- 前処理(BOM・改行・エンコーディング行・`\` 継続行の連結・コメント除去)を位置つきで再生し、前処理後の各文字を元の
  文字に対応づける。再生結果は `run_pipeline` と一致を確かめ、違えば `PositionMapError`(黙って誤った位置を出さない)。
  `\` 継続行や `str.splitlines` が区切る `\x0c` などがあっても、行は CPython と同じ(`\n`・`\r\n`・`\r` だけで数える)。
- `line` は 1 始まり。`col` は **1 始まりの文字数**(CPython の `col_offset` は 0 始まりの UTF-8 バイト数。ASCII なら
  `col = col_offset + 1`)。`end_line` / `end_col` は最後の文字の位置(`end_col` は CPython の `end_col_offset` と同じ値)。
- 生成規則の中で作られて自分の還元を持たない辞書(`*x`、内包表記の `for` 節、`elif` の `If`、連鎖代入の内側の
  `Assign` など)は、生成規則の先頭トークンまたは子の位置の和で置く。それでも位置の無い辞書は親の位置を使い、
  `graph.graph["fallbacks"]` に数える。
- 予約語の位置: `def`/`async def`/`class` は CPython と同じくキーワードの位置(デコレータの行ではない)。
  呼び出しの唯一の引数の生成式 `f(x for x in y)` は CPython と同じく `(` の位置。
- f-string の置換フィールド(`{式!r:書式}` の式と、書式の中の入れ子のフィールド)は式として解析し、位置を元の
  文字列の中に置く(`Ope(type=FString)` の子)。解析できない式は `parse_errors` に入れる(黙って捨てない)。

### 12.2 パーサの最小限の修正(コーパスで見つかった誤り)

既存の `parse` の出力は、下記の誤りが起きていた入力でだけ変わる(既存のテスト 210 件は修正後も合格)。生成規則 296 → 299、状態 586 → 591、
LALR の競合は修正前と同数(shift/reduce 207、reduce/reduce 59)。`tests/graph_py/test_python_parser_fixes.py` で固定。

| 誤り | 修正 |
|---|---|
| `[x for a in b if c for d in e]` の 2 つ目の `for` 節が消える。`if (y := …)` の `NamedExpr` を `for` 節と取り違える | `r_expressions.py` の `comp_for` / `comp_if`: 条件と後続の節を `"type"` の有無で分ける |
| 行頭の `(match …)`・`case["k"] = v`・`match[0] = v` をソフトキーワードにする | `lexer.py`: かっこの後は行頭でない。`match`/`case` は行末までにかっこの外の `:` があるときだけ |
| `with (root / name).open() as f:` の `(`…`)` を「かっこつき with」として外し、`root / name.open()` と読む | `lexer.py`: 対応する `)` の直後が `:` のときだけ外す |
| `a = b = c = 1`(3 つ以上の対象の連鎖代入)が構文エラー | `r_statements.py`: 対象 3 個・4 個の連鎖を足す(入れ子の `Assign`、2 個のときと同じ形。5 個以上は未対応) |
| `yield a, b` が構文エラー | `r_statements.py`: `simple_stmt : YIELD rhs_tuple` |
| コメントの末尾の `\`(`# ^\`)を継続行とみなし、次の行をコメントに飲み込む(`curses/ascii.py` の `GS = …` が消える) | `preprocess/merge_backslash_lines.py`: 文字列の外の `#` から後ろの `\` では連結しない |

### 12.3 ノードの細部

- `Stmt`(`pass`/`global`/`nonlocal`/`assert`)を足す(`py_model.STMT`)。`Delete` は `Ope(type=Delete)`。
- `if` の `elif` は `Sel(type=if, is_elif=True)`。内包表記の `if` は `Sel(type=comp-if)`(`if` 文と分けて数える)。
  `try` の `else` / `finally` は `Sel(type=else/finally)`(cfg の合流点)。`if` 文の `else` には節点を作らない(`Block`)。
- 本体(suite)は `Block`。内包表記はスコープだが `Func` にはせず `Ope(type=Comprehension, name=listcomp…)` に
  `qualname` と `scope_key` を持たせ、`for` 節ごとに `Loop(type=comprehension)`。
- `match` のパターンは `Ope(type=Pattern, name=class/sequence/mapping/as/|/*/**/value/_)`。クラスパターン
  `Point(x=0)` は `Call` にしない(CPython の `MatchClass`)。捕獲名は `Use(access=write)`。
- `True`/`False`/`None`/`...` は `Num`(`raw` に綴り)。`Call` は `callee_name` に加えて `callee`(式なら `<expr>`)を持つ。
- スコープの節点(`File`・`Func`・`Type`・`Ope(Comprehension)`)は `scope_key` = `qualname#n`(同じ qualname の
  スコープを位置順に 1, 2, …)。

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

- `try` 本体の各文から最初の `except` 節へ `except`。`except` 節どうしは `false` でつなぎ、最後の型つき節は外側へ
  `raise`。`finally` を持つ `try` の中の `return`/`break`/`continue`/`raise` は `finally` へ入り、`finally` の終わりから
  本来の行き先へ出る(`finally` の本体は 1 つで、出口ごとに複製しない)。
- `with` は `With` 節点から本体へ `flow`(出口の節点は作らない)。`match` は対象から各 `case` へ `case`、
  無条件に当たる `case`(捕獲・`_`、ガード無し)が無ければ対象から後続へ `false`。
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
- 名前の分類: symtable の表(モジュール・クラス・関数・lambda・生成式)ごとに、名前 → `binding:flags`。
- 基底・キーワード・デコレータ: グラフは書かれたままの綴りを持ち、比べるときだけ両側を `ast.unparse` で正規化する。
- 対象外: CPython が拒否するファイル、PEP 695(型引数・`type` 文。字句段で型引数を捨てるため)、
  自作パーサが解析できないファイル(構文で分類して 1 件ずつ出す)。

### 12.10 未対応(数値は §12.11)

- PEP 695 の型引数スコープ(字句段で `[T]` を捨てている)。
- PEP 701 の f-string(入れ子の同じ引用符など。字句の正規表現が対応しない)。
- 位置専用引数の `/`(字句段で捨てるので `param_kind=posonly` は出ない)。
- かっこつきの注釈つき代入 `(x): int = 1`(パーサがかっこを残さないので CPython の `simple=0` を区別できない)。
- `with` の出口節点、例外ごとの `finally` の複製。

### 12.11 実測(2026-12-07、Python 3.13.1、`check_py_graph.py --jobs 3`)

| コーパス | ファイル | 一致 | 不一致 | スコープ | 対象外 | 自作パーサが失敗 |
|---|---|---|---|---|---|---|
| repo(src/ tests/ tools/、real_world_repos を除く) | 353 | 352 | 0 | 8,059 | 0 | 1 |
| fixtures(tests/fixtures/real_world_repos/files) | 164 | 141 | 0 | 11,781 | 2(CPython が拒否) | 21 |
| parser_sample(OrionParser/parser_sample/python) | 1,458 | 1,420 | 0 | 7,786 | 21(PEP 695) | 17 |
| stdlib(Lib/、site-packages を除く) | 1,735 | 1,545 | 0 | 55,214 | 10(CPython が拒否 4、PEP 695 5、type 文 1) | 180 |

全コーパスで 458 秒(3 並列)。最大のグラフは `test/datetimetester.py` の 39,746 ノード・65,021 辺(1 本で約 43 秒、
tracemalloc の最大 129 MiB)。時間の大半は既存の字句解析の後処理(`result = result + [tok]` の二乗時間)。
位置の無い辞書(親の位置で置いたノード): stdlib 331、fixtures 45、parser_sample 21、repo 1(空の `x[:]` の `Slice` など)。
自作パーサの失敗の内訳は `check_py_graph.py` が構文ごとに出す(stdlib: `del a, b` 63、セミコロン 38、
5 つ以上の連鎖代入 12、式文のタプル 11、`yield` 式 10、`a, b = c = …` 9、PEP 701 の f-string 6、`*x` の展開 7 …)。
実行による確認(`check_py_calls_runtime.py`、24 モジュール・97 通りの呼び出し): (i) 説明できない 0、(ii) 誤った direct 0。
