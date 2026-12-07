# C 属性つき統合グラフ 仕様書

状態: 確定(2026-12-07)。対象: `src/orionparser/languages/c` の C17 パーサが出す AST。

## 1. 目的と原則

C のソースを 1 つの属性つきグラフ(`networkx.MultiDiGraph`)にし、コールツリー・フローチャート・DFD・
構造体関連図をすべてそのグラフのビューとして出す。

原則:

1. **関係は辺、固有の値は属性。** 被演算子・条件・本体などノード間の関係を、属性の文字列に入れない。
2. **式は演算子 1 つを 1 ノード。** `a = b + c * 2` は `=` `+` `*` の 3 ノードと `a` `b` `c` `2` の使用ノードになる。
3. **位置は元ソース。** すべてのノードは前処理前の `.c`/`.h` の `file` と `line` を持つ。
4. **解けないものは解けたと言わない。** 解決できない呼び先・型・値は、理由つきの未解決ノードにする。
5. **パーサの AST は変えない。** 位置などの追加情報は AST の外(ノードの `id()` をキーにした表)に持つ。
   既存の適合検証(構文木の一致)を壊さないため。

## 2. 構成

```
src/orionparser/languages/c/
  preprocess.py   前処理系の選択と実行(§3)
  source_map.py   位置表・行マーカー・マクロ・#if 条件・コメント(§4)
src/orionparser/graph/
  model.py        ノード種別・辺の層・属性名の定数、ID 採番(§5 §6)
  c_builder.py    AST → 統合グラフ(ast/ref/type/cfg/dfg/call/include 層)
  views.py        統合グラフ → 図の共通形(§8)
  render.py       共通形 → Mermaid / DOT / SVG / JSON(§9)
  project.py      複数ファイルの結合(§7)
src/orionparser/engine/
  server.py       Tri-View 外部エンジン(JSON-RPC、§10)
```

## 3. 前処理

`.c` は前処理してからパースする。前処理系は次の順で探し、最初に使えたものを使う。

| 順 | 名前(`preprocessor` に記録する値) | 条件 |
|---|---|---|
| 1 | 環境変数 `ORION_CPP` の指定 | 設定されている |
| 2 | `gnu-cpp` | `cpp` が PATH にある |
| 3 | `wsl-gnu-cpp` | Windows で `wsl` があり、WSL 内に `cpp` がある |
| 4 | `clang-E` | `clang` が PATH にある |

- `wsl-gnu-cpp` では、入力パスと `-I` のパスを `/mnt/<ドライブ>/…` に変換して渡し、出力の行マーカー内の
  `/mnt/<ドライブ>/…` を Windows のパスに戻す。
- 使った前処理系の名前と版(`--version` の 1 行目)を、`ParseResult.stats["preprocessor"]` とグラフの
  `graph.graph["preprocessor"]` に記録する。
- どれも使えないときは、探した順と理由を並べたエラーで失敗する(終了コード非 0)。
- `.i` は前処理済みとして、そのままパースする(従来どおり)。

## 4. 元ソースへの対応づけ(source_map)

### 4.1 位置表

パーサの各還元で、結果が `"type"` を持つ辞書なら、その開始・終了の文字位置を
`positions[id(node)] = (start, end)` に記録する(前処理後テキスト上の位置)。AST の辞書には何も足さない。

### 4.2 file / line / col

前処理後テキストの行マーカー(`# 行 "ファイル" フラグ…`)から、前処理後の各行 → (元ファイル, 元の行) の表を作る。

- `file`: 元ファイル。解析の起点ディレクトリからの相対パス(`/` 区切り)。起点の外は絶対パス。
- `line`: 元ファイルの行(1 始まり)。
- `col`: 元の行の中で、ノード先頭トークンの綴りが現れる桁(1 始まり)。同じ行の同じ綴りは左から順に割り当てる。
  元の行に綴りが無い(マクロ展開で生まれた)ときは `col = 0`。
- `end_line`: ノード終端の元の行。
- `in_system_header`: 行マーカーのフラグ 3 の範囲なら真。

### 4.3 マクロ(`from_macro`)

前処理系に `-dD` を付けた出力から、`#define` の一覧(名前・引数・本体・定義位置)を取る。

- ノードの先頭トークンが元の行に無く、その行にマクロ名の識別子があるとき、`from_macro` にそのマクロ名を入れる。
  候補が複数あれば、行内で左から順のリストにする(1 つに決められないものを 1 つに決めない)。
- 元の行にマクロ呼び出しがあり、そこから展開されたノードは同じ `file`/`line` を持つ。

### 4.4 `#if` 条件(`variants`)

元ソース(起点ファイルと、取り込まれた利用者ヘッダ)の指令を走査し、各行に「その行が有効になる条件」の列を持たせる。

- 正規化は Tri-View と同じ: `#ifdef X`→`X`、`#ifndef X`→`!X`、`#if 式`→`式`(空白を 1 つに詰める)、
  `#elif 式`→`!先行条件 && … && 式`、`#else`→先行条件すべての否定を `&&` で連結。
- 入れ子は外側から順に並べたリスト。条件の外は空リスト。
- ノードの `variants` は、その `file`/`line` の条件リスト。
- 無効側(前処理で消えた側)は AST に無い。File ノードの `inactive_regions`
  (`{start_line, end_line, condition}` のリスト)に範囲と条件だけを残す。中身は解析しない。

### 4.5 コメント(`doc`)

元ソースのコメントを走査する。関数定義の先頭行の直前 2 行以内で終わるコメントを、その Func ノードの `doc` にする
(`/* */` と `//` の記号と前後の空白は除く。複数行は改行でつなぐ)。無ければ空文字。

## 5. ノード

ID は `相対パス::シンボル#連番`(関数内のノード)または `相対パス::名前`(ファイルスコープの宣言)。絶対パスは使わない。

共通属性(全ノード): `kind`, `file`, `line`, `col`, `end_line`, `text`(前処理後の綴り、最大 120 文字),
`variants`, `from_macro`, `in_system_header`。

| kind | 何を表すか | 固有の属性 |
|---|---|---|
| `File` | 翻訳単位・取り込まれたファイル | `path`, `inactive_regions` |
| `Func` | 関数の定義または宣言 | `name`, `ret_type`, `storage`(`static`/`extern`/``), `is_definition`, `variadic`, `inline`, `doc`, `complexity` |
| `Var` | 変数・引数・構造体メンバ・列挙定数 | `name`, `type`, `role`(`global`/`local`/`param`/`field`/`enumerator`), `storage`, `qualifiers`, `pointer_depth`, `array_dims`, `bit_width`, `scope` |
| `Type` | struct / union / enum / typedef | `name`, `category`(`struct`/`union`/`enum`/`typedef`), `is_complete`, `anonymous` |
| `Macro` | `#define` | `name`, `params`, `body`, `function_like` |
| `Block` | 複合文(スコープ) | `depth` |
| `Sel` | 選択 | `type`(`if`/`switch`/`case`/`default`) |
| `Loop` | 反復 | `type`(`for`/`while`/`do`) |
| `Jump` | 飛び越し | `type`(`return`/`break`/`continue`/`goto`), `label` |
| `Label` | ラベル | `name` |
| `Ope` | 演算子 1 つ | `type`(`Assign`/`Binary`/`Unary`/`Ternary`/`Cast`/`Sizeof`/`Alignof`/`Index`/`Member`/`Comma`/`Generic`/`CompoundLiteral`/`Builtin`), `name`(`+`, `->`, `+=` など), `prefix` |
| `Call` | 関数呼び出し | `callee_name`, `resolved`(`direct`/`funcptr`/`external`/`builtin`/`unknown`), `reason` |
| `Use` | 識別子の使用 | `name`, `access`(`read`/`write`/`readwrite`/`addr`/`call`) |
| `Num` | 数値・文字定数 | `raw`, `value`(解けたときだけ) |
| `Str` | 文字列 | `raw` |
| `Init` | 初期化子の並び・指示子 | `type`(`list`/`field`/`index`), `name` |
| `Unresolved` | 解決できなかった対象 | `name`, `what`(`callee`/`type`/`symbol`), `reason` |
| `Entry` / `Exit` | 関数の入口・出口(cfg 用) | — |

## 6. 辺

辺は `layer` 属性で層を分ける。同じ 2 ノード間に複数の層の辺があってよい(MultiDiGraph)。

| layer | 向き | 意味 | 属性 |
|---|---|---|---|
| `ast` | 親 → 子 | 構文上の包含 | `role`(`lhs`/`rhs`/`operand`/`cond`/`then`/`else`/`init`/`update`/`body`/`arg`/`callee`/`base`/`index`/`member`/`value`/`param`/`item`/`decl`/`size`), `index`(並び順) |
| `cfg` | 先 → 後 | 実行順(文の単位) | `branch`(`flow`/`true`/`false`/`case`/`default`/`fallthrough`/`loop-back`/`break`/`continue`/`goto`/`return`) |
| `ref` | Use → Var/Func | 名前解決 | `access` |
| `dfg` | 定義 → 使用 | 到達定義 | `var`(Var ノードの ID) |
| `call` | Call → Func/Unresolved | 呼び出し | `certainty`(`direct`/`candidate`), `via`(関数ポインタ変数の名前) |
| `type` | Var/Func/Type → Type | 型の参照 | `relation`(`of`/`pointer-to`/`array-of`/`member`/`alias`/`returns`) |
| `include` | File → File | 取り込み | `line` |

### 6.1 名前解決と呼び出し

- スコープ: ファイル → 関数(引数)→ ブロック。内側が外側を隠す。タグ(struct/union/enum)とラベルは別の名前空間。
- `Call` の `resolved`:
  - `direct`: 呼び先が識別子で、関数の宣言または定義に解決した。`call` 辺の `certainty=direct`。
  - `builtin`: 宣言の無い `__builtin_` 始まりの名前。
  - `funcptr`: 呼び先が変数・引数・メンバ・式。**直接呼び出しには数えない。** その変数に関数名が代入・
    初期化・引数渡しされている箇所が翻訳単位内にあれば、その関数へ `certainty=candidate` の辺を張る。
    候補が無ければ `Unresolved`(`reason` に「関数ポインタの代入元が見つからない」など)。
  - `external`: 宣言はあるが定義がこの解析範囲に無い。辺は宣言の Func へ張る(`is_definition=False`)。
  - `unknown`: 宣言も無い。`Unresolved` へ辺を張る。
- 「直接呼び出しの辺」とは、`resolved` が `direct`/`external`/`builtin` の Call について
  (呼び出し元の関数名, 呼び先名)を並べたものをいう。clang との突き合わせ(§11)はこの定義で行う。

### 6.2 cfg

文(式文・宣言・Sel・Loop・Jump・Label)を節点とし、関数ごとに `Entry` から `Exit` までをつなぐ。

- `if`: 条件から `true`/`false`。`else` が無ければ `false` は次の文へ。
- `switch`: 条件から各 `case`/`default` へ `case`/`default`。`break` で抜けない `case` の末尾は次の
  `case` へ `fallthrough`。`default` が無ければ条件から次の文へ `default`。
- ループ: 条件から本体へ `true`、抜ける先へ `false`、本体末尾から条件(for は更新式)へ `loop-back`。
- `goto`: ラベルへ `goto`。`return`: `Exit` へ `return`。
- `complexity`(循環的複雑度)= 分岐点の数 + 1。分岐点は `if`・`case`・`for`・`while`・`do`・`?:`・`&&`・`||`。

### 6.3 dfg

関数ごとに cfg 上で到達定義を解く。定義は、代入(複合代入・`++`/`--` を含む)・初期化・引数。
アドレスを取られた変数(`&x`)と、ポインタ経由の書き込みは追わない。その変数の Var に `address_taken=True` を付け、
dfg が不完全であることを示す。大域変数の関数をまたぐ流れは、Var への `ref` 辺(`access`)で表す。

## 7. 複数ファイルの結合

翻訳単位ごとにグラフを作り、結合する。

- 外部結合を持つ同名の Func/Var は、定義のノードを代表にして宣言からの `ref`/`call` 辺を付け替える。
- `static` は翻訳単位ごとに別のノード(ID にファイルの相対パスが入る)。
- 同じヘッダ由来の Type/Macro/宣言は、`file`+`line`+`name` が同じなら 1 つにまとめる。

## 8. 図の共通形(ビュー)

Tri-View 仕様 5 章の形に合わせる。

```jsonc
{ "schemaVersion": "1.0", "kind": "flowchart", "title": "…",
  "origin": {"file": "src/a.c", "line": 16, "symbol": "f"},
  "nodes": [{"id": "…", "label": "…", "detail": "…", "type": "process",
             "location": {"file": "src/a.c", "line": 18}, "variants": [], "cut": false,
             "change": "same", "metrics": {}}],
  "edges": [{"from": "…", "to": "…", "type": "true", "label": "真", "variants": []}],
  "warnings": [{"level": "warn", "message": "…", "location": {"file": "…", "line": 1}}] }
```

| kind | ノードの `type` | 辺の `type` | 作り方 |
|---|---|---|---|
| `flowchart` | `start` `end` `process` `decision` `loop-start` `io` `return` `function` `variant` `merge` | `flow` `true` `false` `loop-back` | 1 関数の cfg 層。`decision`=Sel、`loop-start`=Loop、`function`=呼び出しを含む文、`io`=入出力関数を呼ぶ文、`variant`=`variants` が空でない区間の入口 |
| `calltree` | `function` `ghost` | `call` `call-indirect` | call 層。`ghost`=Unresolved と定義の無い関数。辺の `certainty` は `direct`/`candidate`、候補(関数ポインタ)は `call-indirect`(Tri-View の EdgeType) |
| `dfd` | `process` `store` `function` `ghost` | `data-read` `data-write` `flow` | 1 変数(または 1 関数)の ref/dfg 層。`store`=Var、`process`=読み書きする文 |
| `structgraph` | `store` `ghost` | `flow` | type 層。Type とそのメンバ、メンバの型への参照。`ghost`=不完全型・未解決の型 |

### 8.1 実務規約(generate-change-design-doc の guidelines)

**コールツリー(04_call_tree)**

- 対象関数を中心に、呼び先・呼び元とも既定 **2 層**(`depth=2`, `caller_depth=2`)。
- ノード数が **20 を超えたら** `warnings` に「ノード数 N が 20 を超えた(可読性の警告値)。判読できなければ深さを下げるか、
  変更因果ごとに図を分割すること」を入れる(原文 04_call_tree §2.2 は 20 を「分割の条件ではなく可読性確認の警告値」と
  しているため、分割を命じる文にはしない)。
- 箱は 2 段: 上段 = 和名(`doc` の 1 行目)、下段 = 関数名。`label` に関数名、`detail` に和名を入れ、描画で 2 段にする。
- 深さの上限で先を切ったノードは `cut=true` にし、描画で `⋯` を付ける。`warnings` に切った関数名を並べる。
- 関数ポインタ経由の候補の辺は破線、確定の辺は実線。

**DFD(03_dfd)と差分**

- 差分(2 つのグラフの比較)は `change` に `added`/`removed`/`changed`/`same` を入れる。
- 描画は色と文字の両方: 追加 = 緑枠+「追加」、削除 = 赤+取り消し線+「削除」、変更 = 黄+「変更」。凡例を図の中に置く。

**フローチャート(12_flowchart)**

- 差分がゼロで、条件分岐の追加/削除なし・関数呼び出しの追加/削除/順序変更なし・ループの変化なしをすべて満たすとき、
  `warnings` に「図不要の条件を満たす」を入れる。

**減らしたら図が言う**: 上限・絞り込みでノードを減らしたときは、必ず `cut` と `warnings` に出す。

## 9. 出力形式

`render.py` は共通形を次の 4 つにする。外部プログラムは使わない(SVG も自前の層別配置で描く)。

| 形式 | 内容 |
|---|---|
| `json` | 共通形そのまま |
| `mermaid` | `flowchart TD`。ノードの形は type で分ける(decision=ひし形 など) |
| `dot` | Graphviz の DOT |
| `svg` | 自前配置の SVG。図形・2 段の箱・破線・凡例・`⋯` を含む |

CLI: `orion-parser analyze <path>`(C では統合グラフから call_tree / data_flow / symbols を返す)、
`orion-parser graph <file> --kind {calltree,flowchart,dfd,structgraph} [--symbol NAME] [--scope FUNC]
--format {json,mermaid,dot,svg} [-o FILE] [-I DIR] [-D NAME[=VALUE]] [--depth N] [--caller-depth N]`(`--format` の既定は json)。
解析に失敗したファイルがあれば終了コード 1。対象の symbol がグラフに無ければ理由を stderr に出して終了コード 1。

## 10. Tri-View 外部エンジン

`python -m orionparser.engine` で起動。`Content-Length` ヘッダ方式の JSON-RPC 2.0 over stdio
(vscode-triview `docs/engine-contract.md` §6)。

| メソッド | 引数 | 戻り |
|---|---|---|
| `initialize` | `{rootPath}` | `{engine, capabilities, scripts, warnings}` |
| `resolve/symbol` | `{file, line, column}` | `SymbolInfo{name, kind, scope, line}` または `null` |
| `document/symbols` | `{file}` | `SymbolInfo[]` |
| `resolve/blockRange` | `{file, line}` | `{startLine, endLine}` または `null` |
| `graph/build` | `{kind, file, symbol, …}` | 共通形の Graph。`flowchart`/`calltree`/`dfd`/`structgraph` は `unsupported` を返さない |
| `workspace/analyze` | `{files}` | `{analyzed}`。進捗は `$/progress` 通知 |
| `workspace/invalidate` | `{file}` | `{ok}` |
| `shutdown` | — | `{ok}` |

`SymbolInfo.kind` は `function`/`variable`/`parameter`/`field`/`macro`/`enumerator` と、Type について
Tri-View の SymbolKind(`src/model/Graph.ts`、仕様 4.1 の判定 #4 #6)に合わせた `struct`(struct/union)/`enum`/`typedef`。
(当初の `type` は Tri-View の判定が受け取れないため、この 3 つに分けた。)
`line` と `column` は元ソースの位置(`column` は 0 始まり、Tri-View に合わせる)。§12.9 も参照。

## 11. 検証

| 何を | 正解 | 手段 |
|---|---|---|
| 関数一覧(定義された関数の名前と並び) | clang 18.1.8 `-Xclang -ast-dump=json` | `tools/conformance/check_c_graph.py` |
| 直接呼び出しの辺(§6.1 の定義) | 同上: `CallExpr` の呼び先が、括弧と暗黙変換を外すと `FunctionDecl` を指す `DeclRefExpr` | 同上 |
| 関数ごとの分岐数・ループ数 | 同上: `IfStmt` `CaseStmt` `DefaultStmt` `SwitchStmt` `ForStmt` `WhileStmt` `DoStmt` の数 | 同上 |
| 構文ごとのノードと辺 | 期待値を固定 | `tests/graph/` の pytest |
| 図の実務規約 | §8.1 の各項 | `tests/graph/test_guidelines.py` |
| エンジン契約 | §10 | `tests/engine/test_contract.py` |

突き合わせは、同じ前処理済みテキスト(`.i`)を clang と Orion の両方に渡して行う。前処理系の違いを比較に持ち込まないため。
対象は、起点の `.c` ファイル自身で定義された関数(行マーカーで判定)。

コーパス: zlib 1.3.1、c-testsuite、Lua、SQLite amalgamation、beginners-C-program-examples、vscode-triview/samples。
取得は `tools/conformance/fetch_c_corpus.py`(版とハッシュを固定)。clang が拒否するファイルは、
理由を添えて比較対象から外し、件数を報告する。

## 12. 実装で確定した細部(2026-12-07)

§5〜§7 の表に書ききれない規則。`src/orionparser/graph/` の実装と `tests/graph/` はこの節に従う。

### 12.1 パーサの GNU 拡張(グラフ解析時のみ)

clang は `-std=c17` でも GNU 拡張を受理するため、コーパスの `.i` には利用者コードの GNU 構文がある。
`analyze_c_unit(…, gnu_extensions=True)`(既定)と `CPipeline.parse_with_positions(…, gnu_extensions=True)` の
ときだけ次を受理する。`orion-parser parse` と C17 適合検証(`check_c17_*`)は従来どおり厳密な C17 で、下記はすべて拒否する。

| 構文 | 実装 | 出る AST |
|---|---|---|
| `__attribute__((…))` `__asm__(…)` `__extension__` `__inline` など | システムヘッダ用の字句アダプタを全トークンに適用 | (読み飛ばし / 別名) |
| GNU 文式 `({ … })` | 同上(`GNU_BLOCK_OPEN`) | `GNUStatementExpression` |
| ファイルスコープの余分な `;` | 字句段で捨てる | (無し) |
| `&&label` | 生成規則 `primary : AND LABEL_NAME` | `GNULabelAddress{label}` |
| `goto *式;` | `statement : GOTO '*' expression ';'` | `GNUComputedGoto{target}` |
| 空の構造体・共用体 `struct S {}` | `aggregate : aggregate_keyword ['TAG'] '{' '}'` | `members: []` |
| 空の初期化子 `{}`、`(T){}` | `initializer : '{' '}'`、`postfix : '(' type_name ')' '{' '}'` | `elements: []` |
| 範囲指示子 `[a ... b]` | `designator : '[' conditional ELLIPSIS conditional ']'` | `IndexDesignator{index, last}` |

生成規則は 217 → 224、状態は 427 → 439、LALR 競合 0(`check_tables.py`)。追加規則の動作は `gnu_extensions` が偽なら
位置つきの `CParseError` を出す。

### 12.2 ID

| ノード | ID |
|---|---|
| File | `パス::@file` |
| ファイルスコープの Func/Var | `定義(無ければ最初の宣言)のパス::名前` |
| struct/union/enum | `パス::struct S`、無名は `パス::struct@行` |
| typedef・列挙定数(ファイルスコープ) | `パス::名前` |
| メンバ | `パス::struct S.名前`(無名メンバは `パス::struct S.struct@行`) |
| Macro | `パス::#define 名前` |
| Entry / Exit | `パス::関数#entry` / `パス::関数#exit` |
| 関数内のノード(局所変数・ブロック内の型も含む) | `パス::関数#連番` |
| 大域変数・列挙定数の初期化式の中 | `パス::変数名#連番` |
| 名前ごとの Unresolved | `起点のパス::?callee:名前` / `?symbol:名前` / `?symbol:.メンバ名` |
| 呼び出しごとの Unresolved(関数ポインタ) | `パス::関数#連番` |

パスは起点ディレクトリからの相対。`/mnt/<d>/…`(WSL の行マーカー)は `D:/…` と読む。起点の外は先頭の `/` やドライブを
落とした形(`/usr/include/stdio.h` → `usr/include/stdio.h`)。衝突したら `#2` `#3` … を付ける。

### 12.3 ノードと位置

- 位置の規則: AST の辞書から作るノードはその辞書の位置。`File` は 1 行目、`Entry` は関数定義の先頭行、`Exit` は関数定義の
  末尾行、`Var` は宣言子(`InitDeclarator`)、メンバ名の `Use` は `MemberExpression` の位置、`Unresolved` は最初に出会った
  箇所、組込み関数の `Func`(`builtin=True`)は最初の呼び出し箇所、`Macro` は `#define` の行(`col=1`)。位置表に無い辞書は
  直前に位置を取れたノードの位置を使う(実測ではコーパス全体で 0 件)。`validate_graph` が全ノードを検査する。
- `text` は前処理後テキストを行マーカーを除き空白を詰めたもの(120 文字で切る)。
- `Macro` はシステムヘッダ以外で定義されたものだけを作る。
- 宣言の初期化は `Ope(Init)` ではなく `Var -ast(init)-> 式` で表す(`Ope.type=Init` は使わない)。初期化子の並びと指示子は
  `Init`(`list`/`field`/`index`)。`(T){…}` は `Ope(CompoundLiteral) -init-> Init(list)`。
- `Ope(Builtin)`: `__builtin_va_arg`、`__builtin_offsetof`、clang が `CallExpr` にしない組込み(`__atomic_*` のうち
  `AtomicExpr` になるもの、`__c11_atomic_*`、`__builtin_choose_expr` など)。これらは `Call` ではない。
- 追加の属性: `Var.is_definition`(大域)、`Var.address_taken`、`Var.value`(列挙定数で値が解けたとき)、`Var.implicit`
  (`__func__`)、`Var.anonymous`(無名メンバ)、`Func.type`(関数型の綴り)、`Func.builtin`、`Use.partial`(§12.6)、
  `Ope.operand_type`(sizeof/alignof/va_arg/offsetof の型名)、`Type.type`(typedef の綴り)。
- 型のメンバは `Type -ast(member)-> Var` と `Type -type(member)-> Var` の両方を持つ。ビット幅は `bit_width`(整数、解けなければ綴り)。
- `_Generic` の各関連は `Ope(Generic) -ast(value)-> 式`、辺の属性 `association` に型名または `default`。

### 12.4 名前解決と呼び出し

- 関数の `direct`/`external` は翻訳単位の末尾で決める(後方に定義があれば `direct`)。ブロック内の関数宣言・`extern` 宣言は
  ファイルスコープの同名の実体を指す。
- `builtin` は宣言の無い `__builtin_*` / `__sync_*` / (`AtomicExpr` でない)`__atomic_*` / `__c11_atomic_*` の呼び出し。
- 関数ポインタの候補は、代入・初期化(構造体の初期化子の並び・指示子を含む)・この翻訳単位で定義された関数への引数渡し、
  および変数から変数への代入の推移(不動点)で集める。`(*f)(x)` や `(&f)(x)` の `f` が関数なら、それ自体が候補になる。
  呼び先が式で型も代入先も解けないときの `reason` は「呼び先の式の型・代入先を解決できない」。
- メンバの解決は基底式の型を追う(変数・メンバ・添字・`*`・`&`・キャスト・呼び出しの戻り値・`?:`・`,`・ポインタ演算・文式)。
  解けないメンバ名は `Unresolved(what=symbol, reason=メンバの属する構造体を解決できない)` へ `ref` を張る。

### 12.5 cfg

- `Block` は cfg の節点にしない。局所変数は初期化子の有無にかかわらず 1 つずつ cfg の節点(宣言順)。`for` の初期化と更新式も節点。
- `do`: 前 → 本体の先頭、本体の末尾 → 条件(`flow`)、条件 → 本体の先頭(`true`、これが戻り辺)、条件 → 次(`false`)。
- `while`/`for`: 本体末尾から条件(更新式)への辺のうち、もとが `flow` のものを `loop-back` にする(`if` の `false` などは元の分岐名を保つ)。
  `for(;;)` には `false` 辺を張らない。
- `case` に入る辺のうち、もとが `flow` のもの(直前の文からの落下、`case 1: case 2:` の連続を含む)を `fallthrough` にする。
- GNU の `goto *式`: アドレスを取られたラベル(`&&label`)すべてへ `goto`。
- GNU 文式の中の文は、それを含む文の直前に並べる(ループ条件の中の文式は初回の評価だけを表す)。

### 12.6 dfg

- 定義の箇所: 初期化子を持つ局所 `Var`、`Entry` での引数(引数の `Var`)、`write`/`readwrite` の `Use`。辺は定義の箇所 → 読む `Use`。
- 部分的な書き込み(`s.a = …` の `s`、配列 `a[i] = …` の `a`)は `Use.partial=True` で、殺さない定義(gen のみ)。
- 対象は関数の局所変数と引数だけ。1 つの文の中の評価順は区別しない(文の入口に届く定義を、その文の中の読みすべてが受ける)。

### 12.7 結合(§7 の補足)

`merge_graphs` は、外部結合の Func/Var は名前、File はパス、Type・Macro・ファイルスコープのメンバと列挙定数は
`file`+`line`+`name`、名前ごとの Unresolved は名前で 1 つにする。代表は `is_definition` の真なもの。それ以外の ID が
衝突したら(ヘッダで定義された `static` 関数の中身など)`@<翻訳単位のパス>` を付けて別ノードにする。
他の翻訳単位で定義された呼び先への `external` の Call は `direct` に直す。

### 12.8 §11 の検証の読み方

`tools/conformance/check_c_graph.py` は (a) 起点の File ノードからの `ast` 辺(`definition=True`)を `index` 順に、
(b) 関数の `body` 以下を `ast` 辺の `index` 順に前順で歩き、`resolved` が `direct`/`external`/`builtin` の Call について
`call` 辺(`certainty=direct`)の先の Func の `name` を、(c) 同じ走査で Sel/Loop の `type` を数える。

### 12.9 図・描画・エンジン(2026-12-07 追記)

`src/orionparser/graph/views.py`・`render.py`・`src/orionparser/engine/` と `tests/graph/test_views.py`
`test_render.py` `test_guidelines.py` `tests/engine/test_contract.py` はこの節に従う。

**共通形**: §8 の形に、Tri-View の `Graph`(`src/model/Graph.ts`)にある `defines`(常に `{}`)・`origin.trigger`
(`command`)を足す。コールツリーの箱は `wamei`(和名があるときだけ)と `signature`(Func.type)、ghost は `reason` を持つ。
`metrics.level` はコールツリーで中心からの層(呼び元は負)。コールツリーは `options: {depth, callerDepth}` を持つ。
`location.file` は `model.id_path(file, root)`(起点の外のシステムヘッダは先頭の `/` を落とした形)。

**フローチャート**
- 節点は関数の cfg 層の文と Entry(`start`、label=関数名、detail=和名、`metrics.complexity`)・Exit(`end`、「終了」)。
  並びは ast の前順(ソース順)。
- `case`/`default` の Sel と `break`/`continue`/`goto` の Jump は箱にせず辺にする: 入る辺と出る辺をつなぎ、
  ラベルを辺に移す(`case 1, case 2`、`default / goto out`、`真 (continue)`、`break`、`fallthrough`)。種類は
  入る辺が `flow` 以外ならそれ、`flow` なら出る辺のもの(`continue` は `loop-back`)。同じ 2 点・同じ種類の辺は 1 本にまとめる。
- ラベル: if は条件式、switch は `switch (条件)`、ループは `while (条件)` / `for (条件)` / `do-while (条件)`
  (for の初期化と更新式は別の箱)、局所変数は `型 宣言子`、Label は `名前:`(`merge`)、他は文の `text`(末尾の `;` を除く)。
- `io` は `IO_FUNCTIONS`(printf/puts/fopen/read/write など)のうち、解析範囲に定義が無いものを呼ぶ文。`function` はそれ以外の呼び出しを含む文。
- `variant`: (1) 関数の中の無効な `#if` 区間(File.inactive_regions)ごとに 1 つ。区間の後の最初の文へ入る辺のうち、
  区間より前から来るものを variant 経由にし、variant → その文に `false`「偽(この構成)」を張る。warnings に info で区間を出す。
  (2) 関数自身より `variants` が長い文の連なりの入口に 1 つ。variant → 先頭に `true`、連なりの出口へ `false`。

**コールツリー**: 呼び先は `depth` 層、呼び元は `caller_depth` 層を幅優先でたどる。上限の層にあり、まだ呼び先(呼び元)を持つ
定義済み関数を `cut=true` にし、名前を warnings に並べる(上限の層にある葉は切っていないので `cut` にしない)。
同じ 2 関数の間の呼び出しは 1 本(`weight`=回数、1 つでも確定なら `direct`)。Unresolved への呼び出しごとに warn
(理由と呼び出しの位置)、定義の無い関数は info で 1 行。`symbol` 省略時はファイル内の全定義関数と、その直接の呼び先。

**DFD**: 対象が変数なら Var が `store`、ref 辺の Use を含む文(ast を上へたどった最初の cfg 節点。大域の初期化子なら
その Var)が `process`。`write`/`readwrite` は process → store の `data-write`、`read`/`readwrite`/`addr`/`call` は
store → process の `data-read`(`addr`・`call` はラベル付き)。初期化子のある宣言は `<Var ID>@decl` の process。
局所変数・引数は dfg 層から process → process の `flow`「定義→使用」(同じ文から同じ文への流れは省き、件数を info で出す)。
`address_taken` の変数は warn。同名の変数は `scope`(関数名)で選び、選ばなかった候補を info に出す。
対象が関数なら、関数が `function`、引数と読み書きする大域変数が `store`、未解決の識別子が `ghost`。

**構造体関連図**: 対象の Type から幅優先で、メンバ(`store`、label `名前 : 型[ : ビット幅][ = 値]`、辺「メンバ」)と、
メンバ・typedef の type 辺の先の Type(辺のラベル「型」「ポインタ」「配列」「typedef」)をたどる。
参照の深さ `max_depth`(既定 3)を超える先とシステムヘッダの型の中身は展開せず `cut` + warn。不完全型は `ghost` + warn。

**差分**: `diff_views(old, new)` は、kind ごとの鍵(コールツリー=関数名、構造体=ID、DFD=(type,label,detail)、
フローチャート=(type,label))で、両方に 1 つずつしか無い鍵を先に対応づけ、残りを列の整列(difflib)で対応づける。整列の置換
区間で同じ type どうしは `changed`(`previous` に旧ラベル)、対応の無いものは `added`/`removed`(削除は旧図から残し、ID が
衝突したら `@old`)。辺も `change` を持つ。`diff: {baseline, added, removed, changed}` と `baseKind` を付ける。
フローチャートで差分ゼロかつ判断・呼び出しの並び・ループが同じなら info「図不要の条件を満たす(12_flowchart §5 …)」。

**描画**: SVG はランク(逆辺を除いた最長路)・ダミー節点・重心法の並べ替え・左右から詰めた平均による横位置で配置する。
長い辺は行の中を垂直に通り、斜めになるのは行の間だけなので箱を横切らない。1 ランクだけの逆辺は右側を回す。
通過点(ダミー節点)が 4000 を超える図(実測: Lua の `luaV_execute` は GNU の `goto *` で cfg 辺 7943 本)では通過点を作らず、長い辺と逆辺を直線で描き、その旨を SVG の注意に出す(箱は重ならないが、線が箱を横切ることがある)。
ノードの `<g class="node">` に `data-id` `data-type` `data-change` `data-bbox`、辺の `<g class="edge">` に `data-from`
`data-to` を付ける(テストが重なりと接続を検査する)。差分の文字は SVG がバッジ、Mermaid/DOT が「【追加】」などの接頭辞。
Mermaid のラベルは `" # < > & | { } [ ] ; \` と `` ` `` を実体参照(`#quot;` `#lt;` `#35;` など)にする。
DOT は `\` → `\\`、`"` → `\"`、改行 → `\n`。

**エンジン**: ファイルごとのグラフを mtime つきでキャッシュし、`workspace/invalidate {file}` で捨てる(file 省略で全部)。
`resolve/symbol` はカーソル位置の識別子を元ソースの行から切り出し、(1) その行の同名 Use の ref 先、(2) その行で宣言された
同名の Func/Var/Type/Macro、(3) 囲む関数の局所 → 大域・列挙定数 → 関数 → typedef → タグ → マクロ の順で引く。
未解決(Unresolved)を指す名前とキーワードは `null`。SymbolInfo は `{name, kind, scope, line, endLine, file, detail, range,
id, column}`(scope は局所・引数=関数名、メンバ=`struct S`、他=ファイルの相対パス)。`graph/build` の `mode`
(`child`/`parent`)は呼び元/呼び先の深さを 0 にし、`scope` が `(global)` 以外なら DFD の変数選びに使う。図を作れない
(symbol が無い等)ときは空の Graph に `level=error` の warning を入れて返す。`initialize` の戻りは
`{engine: {name, version}, schemaVersion, scripts(パッケージのディレクトリ), capabilities, preprocessor, warnings}`。
