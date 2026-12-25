# JavaScript / TypeScript 属性つき統合グラフ 仕様書(案)

状態: **案**(2026-12-24)。段階 J2(名前解決: `ref` 層)と J3(残りの全ノードと `ast` 層、`list`、`analyze`)は実装済みで、
§5・§6・§9.1・§10・§14.1・§14.2・§15.2・§15.5.1 はその結果で直した。ほかの節は案のまま(決めていない点は §17)。
対象: `src/orionparser/languages/javascript` と `languages/typescript` の自作パーサが出す AST(ESTree の形)。
C の仕様 [c-property-graph-spec.md](c-property-graph-spec.md) と Python の仕様
[python-property-graph-spec.md](python-property-graph-spec.md) と同じ枠組み(ノード種別・辺の層・図の共通形・描画)を使う。
ここには JavaScript / TypeScript で違う点を書く。§1〜§11 が JavaScript、§12 が TypeScript の追補、§13〜§18 が両方に共通。

文中の印:

- **[確認]** この案を書くときに自分で動かして見たこと。条件は §16.1。**固定版(Node 24.20.0、TypeScript 5.9.3、acorn 8.14.1)では
  なく手元の版で動かしたものが多い**ので、採用する前に固定版で取り直す。
- **[固定版]** 固定版(Node 24.20.0、acorn 8.14.1、eslint-scope 9.1.2)で確かめたこと。§6 の表は全部これで取り直した。
- **[文書]** リポジトリの文書の記載。再実行していない。
- **[案]** これから決めること・推測。印の無い規則も案であり、実装と検査で確かめるまで正しいとは言わない。
- `ES §x` は ECMA-262 2024(第 15 版)の節番号。

**1 つの文書にした理由**: TypeScript は JavaScript の構文と実行時の意味をそのまま含み、名前解決・制御フロー・データフロー・図の
規則の大半が同じになる。分けると同じ規則を 2 か所で直すことになる。TypeScript だけの規則は §12 に集める。

## 1. 目的と原則

C / Python と同じ。ソースを 1 つの属性つきグラフ(`networkx.MultiDiGraph`)にし、コールツリー・フローチャート・DFD・クラス図を
そのグラフのビューとして出す。

1. 関係は辺、固有の値は属性。式は演算子 1 つを 1 ノード。
2. 全ノードが元ソースの `file` と `line` と `col` を持つ。
3. 解けないものは解けたと言わない。JavaScript はプロパティもプロトタイプも実行時に書き換えられるので、呼び先が決まらない箇所が
   Python と同じかそれより多い。辺は確定(`direct`)・候補(`candidate`)・未解決(`unresolved`)に分ける(§5.3)。
4. パーサの AST は変えない(外部パーサと全ノード差 0 の形を壊さない)。追加情報は AST の外に持つ。
5. C と Python のグラフ・図・キャッシュ・CLI の出力は変えない。
6. 「完成」の基準: 正解役が受理するコードを正しくグラフと図にし、構文エラーの位置を正解役と合わせるまで。
   意味の誤り(型の不一致など)の拒否の一致は範囲に入れない(後から足す)。

## 2. 範囲

### 2.1 対象の版

| 対象 | 版 | 正解役 |
|---|---|---|
| 言語 | ECMAScript 2024(Annex B を含む) | acorn 8.14.1(`ecmaVersion: 2024`)、V8(Node 24.20.0) |
| TypeScript | 5.9.3(TSX、宣言ファイルを含む) | TypeScript 5.9.3 の `tsc` とその API |
| モジュールの判定と解決 | Node 24.20.0、TypeScript 5.9.3 | それぞれ自身 |

ES2024 の外の構文は今のパーサが拒否する。`import … with {…}`、`using`、`accessor`、選択肢ごとの同名の名前つきグループが
`.mjs` で構文エラーになることを確かめた [確認]。`.ts` では `with` 節を受理する [確認]。扱いは §17 D6。

### 2.2 入力の種類

| 拡張子 | 言語 | ゴール(Script / Module / CommonJS) |
|---|---|---|
| `.mjs` | JavaScript | Module |
| `.cjs` | JavaScript | CommonJS |
| `.js` | JavaScript | §2.3 の判定 |
| `.jsx` | JavaScript + JSX | §2.3 の判定(Node は実行できない。§17 D4) |
| `.mts` / `.d.mts` | TypeScript | Module |
| `.cts` / `.d.cts` | TypeScript | 構文は TypeScript の規則、出力は CommonJS |
| `.ts` / `.tsx` / `.d.ts` | TypeScript | §12.1 の判定(tsc の規則) |

**ゴールは 3 種類ある。** 言語仕様のゴールは Script と Module の 2 つだが(ES §16)、Node は CommonJS のファイルを関数の本体として
読む(`exports` `require` `module` `__filename` `__dirname` を引数に取る関数)。

| 項目 | Script | CommonJS | Module |
|---|---|---|---|
| 最上位の `return` | 構文エラー | できる | 構文エラー |
| 最上位の `new.target`、`arguments` | 構文エラー / 大域の名前 | 関数の中と同じ | 構文エラー / 大域の名前 |
| 最上位の `let` / `const` / `class` で `exports` など 5 つの名前 | できる | 構文エラー(引数と重なる) | できる |
| 最上位の `var` / 関数宣言 | 大域オブジェクトのプロパティ | そのファイルの局所 | モジュールの局所 |
| 最上位の `this` | 大域オブジェクト | `module.exports` | `undefined` |
| 既定で strict | いいえ | いいえ | はい(ES §11.2.2) |
| `<!--` `-->` のコメント | ある | ある | ない |
| 最上位の `await` | 識別子 | 識別子 | await 式 |

実装(段階 J1):

- `JavaScriptPipeline`(Script)、`JavaScriptModulePipeline`、`JavaScriptCommonJSPipeline`。`JavaScriptPipeline("auto"|"script"|"commonjs"|"module")`
  でも指定できる。ファイルから作ったもの(`from_path`、`registry.get_pipeline`)の既定は `auto`。`get_pipeline(path, source_type=…)` で指定する。
- `auto` は、`analyze_file(path)` に渡したファイルごとに決める(`JavaScriptPipeline("auto").analyze_file("a.mjs")` も、`a.mjs` から
  作ったものに `b.cjs` を渡したときも、渡したファイルの規則で読む)。文字列だけを読む `parse(source)` は、作ったときのパスの規則で読む
  (パスが無ければ Script)。
- CLI は `parse` と `tokens` に `--source-type {auto,script,commonjs,module}`(既定 `auto`)。Test262 と、HTML の `<script>` で読む
  ファイルは `script` を使う(ファイルに対して `auto` が `script` を選ぶことは無い)。
- ファイルを渡さない使い方(`JavaScriptPipeline().parse(source)`)は、前と同じ Script。
- 結果は `ParseResult.stats` の `goal`(`script` / `commonjs` / `module`)と `goal_reason`(`extension` / `package-type` /
  `syntax-detection` / `default` / `option`)。グラフの `File` ノードの `goal` と `goal_reason` はこの値。
- グラフ(段階 J3): `build_js_file(パス)` は `auto` で読み、`build_js_graph(ソース, goal=…)` は指定したゴールで読む(ディスクを見ない)。
  CLI の `list` と `analyze` にも `--source-type` がある。
- ESTree の `Program.sourceType` は、CommonJS では `script`(acorn 8.15 以降の `sourceType: "commonjs"` と同じ)。

### 2.3 `.js` のモジュール判定

Node と同じ規則にする。以下はすべて固定版の Node 24.20.0 に聞いて確かめた(`tools/conformance/check_js_module_kind.py`。
規則の出どころは Node の `lib/internal/modules/{cjs/loader.js, esm/get_format.js}`、`src/node_modules.cc`、`src/node_contextify.cc`)。
正解役の答えは `node ファイル` の読み方とする。

**拡張子と場所**

1. シンボリックリンクは先に解決し、解決した先の名前と場所で決める(`l.mjs` が `x.cjs` を指せば CommonJS)。
2. `.mjs` は Module、`.cjs` は CommonJS。このとき `package.json` は読まない(壊れていてもよい)。
3. `.js` は、そのファイルのディレクトリから上へ、最初にある `package.json` を使う。`node_modules` という名前(大文字小文字を区別)の
   ディレクトリに着いたら、その中の `package.json` も見ずにやめる。`package.json` という名前のディレクトリは無いものとする。
4. `"type"` が `"module"` なら Module、`"commonjs"` なら CommonJS(中に `import` があれば構文エラー。判定し直さない)。
   ほかの文字列(`"Module"`、`""`、`"esm"`)は「無い」と同じ。
5. 使う `package.json` が壊れていれば、そのファイルは読めない(Node は `ERR_INVALID_PACKAGE_CONFIG`。Orion は `Invalid package config …` で失敗する)。
   「壊れている」の範囲は Node の読み方に合わせる(`node_format._PackageReader`)。Node は simdjson の on-demand で**最上位の項目だけ**を
   たどり、値は括弧の深さを数えて飛ばすので、中の誤りの多くを見ない:

   | 場所 | 検証されること |
   |---|---|
   | 文書の全体 | 正しい UTF-8、閉じた文字列、文字列の中に制御文字が無い、最初の文字が `{`、最後の文字が `}`(根を閉じた後の余分な文字は見ない) |
   | 最上位の項目 | `"キー"` `:` 値 `,` の並び、末尾のカンマが無い、括弧の数(`[1}` のような種類の食い違いは見ない) |
   | `name`、`type` | 値が文字列で、エスケープが正しい |
   | `main` | 何も(文字列でも不正なエスケープでもよい) |
   | `scripts` | オブジェクトなら、**最初の項目がキー(`"…"`)で始まるとき、その後に `:` がある**(`{"a" 1}` は誤り、`{"a":1,"b" 2}`・`{,}`・配列は誤りでない) |
   | `exports`、`imports` | 文字列ならエスケープ。オブジェクトなら `scripts` と同じ最初の項目 |
   | ほかの項目 | 何も(`{"a":[1,,],…}`、`"a": tru`、`"a":"\q"`、`"version":0"1.0"` は誤りでない) |

   - **ES モジュールとして読むときだけ**、`exports` と `imports` の中身を `JSON.parse` でも読む(値の文字が `{` か `[` で始まるとき。
     文字列の `"exports":"[1,"` も含む。同じキーが 2 回あれば後のほうだけ)。壊れていれば読めない(Node は JSON の `SyntaxError`)。
     `{"exports":[1,]}` の隣の `return` だけの `.js` は CommonJS として読め、`export {}` は読めない。`{"exports":[1,],"type":"module"}` はどちらも読めない。
   - キーはエスケープを解かずに比べる(`"t\u0079pe"` は `type` でない)。値は解く。`type` が 2 回あれば、後の `module` / `commonjs` が勝つ。
     BOM は 1 つだけ読み飛ばす。

**構文の検出(`"type"` が無い、または `package.json` が無い `.js`)**

まず CommonJS として読む。読めればそれで決まり。読めないとき、Node は V8 の誤りの文面で次のように決める。

| CommonJS としての最初の誤り | 結果 |
|---|---|
| `import` 文、`export`、`import.meta` | Module(Module として読めなければ、その誤りで拒否) |
| 包みの 5 つの名前の再宣言、最上位の `await` が原因で、文面が `await is only valid…` / `Unexpected …` / `missing ) after argument list` | Module として読めれば Module、読めなければ CommonJS の誤りで拒否 |
| ほかの文面 | CommonJS の誤りで拒否(Module として読める内容でも) |

「ほかの文面」で Module として読めるファイルになる例(Node の癖。Orion も同じにする):

| `.js` の中身(`"type"` なし) | 結果 |
|---|---|
| `` `${await 1}` ``、`` `${x = await 1}` ``(`${…}` の直下の await) | 拒否(`Missing } in template expression`) |
| `` `${f(await 1)}` ``、`` `${[await 1]}` ``、`` `${1 ? await 1 : 2}` `` | Module |
| `` `${await 1}`; export {} `` | 拒否(先の誤りで決まる) |
| `` export {}; `${await 1}` ``、`` const module = 1; `${await 1}` `` | Module |
| `await /\d/`、`await /'/`(CommonJS では割り算と読んで字句の誤り) | 拒否 |
| `await /^a/.source` | Module |

ほかの例: `const module = 1;` だけでも Module(`typeof require` が `undefined`)。`import('fs')` だけ、`return …` は CommonJS。
`var await = 1; import.meta;` は Module として読まれて拒否。`node_modules` の下の `.js` でも検出は働く。

**V8 の最初の誤りの求め方**(`languages/javascript/v8_commonjs.py`)。文面は「どの文法に反したか」だけでなく「V8 のどの関数が気づいたか」で
決まる。`await` を識別子として読むと、後ろの `/…/` は割り算になり、正規表現の中身が式として読まれるので、起きうる誤りは式の文法の全部になる
(`await /a=1/` は `Invalid left-hand side in assignment`、`await /a=>a/` は `Malformed arrow function parameter list`、
`await /super/` は `'super' keyword unexpected here`。どれも表の「ほかの文面」で、拒否)。形ごとの表では足りないので、CommonJS として読めなかった
ファイルだけを、V8 の構文解析器(parser-base.h、expression-scope.h、scanner)と同じ形の再帰下降で最初の誤りまで読み直す。木は作らない。合わせた点:

- 誤りの順番: 変数の再宣言はその名前まで読んだとき、クラスはその本体を読み終えてから。V8 は最初に報告した誤りを残すが、後から報告した誤りが
  それより前で終わっていれば置き換える(`({a = await 1} = x)` は `1` の誤りでなく `Invalid shorthand property initializer`)。
- `await` の直後で文が終わらないときだけ `await is only valid…`、引数の中は `missing ) after argument list`、`${…}` の直下は `Missing } in template expression`。
- 近似: `using` の for 文、strict の関数の重複した引数など、Module としても誤りになる形の一部は見ない(対象は Module として読めるファイルだけなので、
  読み違えた後の文字列に出てこない限り影響しない)。入れ子が約 3,000 段を超えると「拒否」にする(V8 もスタックの上限で拒否する。境目の深さは同じでない)。
- 突き合わせ: `check_js_module_kind.py detect`(乱数の種と数を指定できる)。

**ファイルの先頭**

`#!` の行はどのゴールでも使える(先頭の 1 文字目から)。BOM の後の `#!` は、`.mjs` と `"type":"module"` では使えるが、
CommonJS と構文の検出では拒否される(CommonJS の読み込みは BOM を残す)。

**Node の読み込み方で違う所**(正解役は `node ファイル`): BOM + `#!` のとき、`require` は ES モジュールを拒否し、`import` は
CommonJS のファイルを受理する。壊れた `exports` / `imports` は、CommonJS のファイルでも `import` は拒否する。

**Module の読み方で、V8(Node)と acorn が違う所**

Node として読む(`auto`)ときだけ、Module の中の `<!--`(例 `a <!--b`)を拒否する(V8 は「HTML コメントは使えない」。acorn 8.14.1 は `a < !(--b)`
と読んで受理する)。`--source-type module` で明示した読み方と `JavaScriptModulePipeline` は、§2.5 の通り acorn に合わせて受理する。

**行の終わりと `await` / `yield`**(どの読み方でも同じ)。改行の後の `await`・`yield`・`let`・`static`・`get`・`set`・`async` は、前の文がそこで終わる
(その語が続きになれず、セミコロンなら続けられる。ES §12.10.1)なら、**先にセミコロンを補ってから**分類する。そうしないと、式が本体のアロー関数
(`const g = () => 1⏎await g()`)やクラスのフィールドの初期値の中の語として分類してしまう。クラスのフィールドの初期値の中では、外側が async 関数でも
ジェネレータでも `await` / `yield` は式にならない(`async () => { class C { x = await } }` は識別子、Module の `class C { x = await 1 }` は誤り)。
計算されたキー(`[await 1] = 1`)と `extends` は外側の文脈のまま。

**残っている差**(どれも今のままにする。件数は事例の中の数で、実コードでの頻度ではない)

| 形 | Node 24.20.0 | Orion | 件数 |
|---|---|---|---|
| 大文字の拡張子(`x.JS`、`x.MJS`、`x.CJS`) | `node x.JS` も `import` も `ERR_UNKNOWN_FILE_EXTENSION` | 小文字と同じに読む | 検証役の 2,669 例で 50 |
| 呼び出しへの代入: `f() = 1`、`f()++`、`await ++x⏎(1)`、`for (f() of [])` | 受理(実行時の誤りにする) | 拒否(acorn、Test262 も拒否) | 検証役の 2,049 例(`.cjs`)で 14、6,449 例(構文の検出)で 5 |
| ES2024 の外の構文: import attributes、`import(a, b)`、`import(a,)`、`import.source`、正規表現の修飾子・同名グループ、`using` | 受理 | 拒否(Script でも CommonJS でも) | Test262 の 88,192 件で 576 |
| CommonJS のクラスの静的フィールドの初期値の `await`(`class C { static x = await }`) | 拒否 | 受理(acorn も受理) | 最小例 1(`static x = () => await` は Node も受理) |
| Unicode 16 / 17 で増えた識別子の文字 | 受理 | 拒否(文字の表が Unicode 15.1 まで) | 検証役の 930 例で 9 |
| UTF-8 でないソース(UTF-16、Shift_JIS、Latin-1) | 常に UTF-8 として読む | 文字コードを推定して読む(共通の読み込み `core/encoding.py`) | 検証役の 930 例で 122 |
| 極端に深い・長い入力(括弧 3,000 重、`.b` が 20,000 個) | スタックの上限で拒否 | 受理(上限は深い) | 数えていない |
| `\` を含むディレクトリ名の下の ES モジュール | `ERR_INVALID_MODULE_SPECIFIER` | 読む | 検証役の 2,669 例で 8 |

- 両方の読み方で拒否されるファイルは、Node と Orion で「どちらの読み方の誤りとして報告するか」が違うことがある。受理 / 拒否は同じ。
  誤りの位置をそろえる段階(J11)で扱う。
- acorn 8.14.1 だけが違う形(V8 と Orion は同じ): `await /=a/`(`/=` で始まる正規表現を `await` の後で読めない)、`yield /a/` と `of function () {} / a`
  の一部(正規表現と割り算の取り違え)、`() => {}⏎? 1 : 2` の受理、`let⏎default` の拒否、
  `{ l: function f() {} function* f() {} }` の受理(重複を許すのは普通の関数宣言どうしだけ。ES §B.3.2.4)、`class C { static { () => arguments } }` の受理。木を acorn と比べる検査では、受理が食い違ったら V8 の答えを使う。
- acorn も V8 も受理するが、Orion は拒否する形: `a ? b : () => {}⏎? 1 : 2`(アロー関数の本体のブロックの後の `?`。ES §13.14 では
  アロー関数は条件式の左に来られない。`() => {}⏎? 1 : 2` は V8 も拒否)。改行の検査の 10,000 例で 1。

### 2.4 出力

- グラフ(メモリ上の `MultiDiGraph` とキャッシュ)、図(`calltree` / `flowchart` / `dfd` / `classgraph` を
  `json` / `mermaid` / `dot` / `svg`)、一覧(`json` / `csv` / `tsv` / `markdown`)。
- CLI は `graph` / `list` / `analyze` を同じ引数で使う。`--lang` に `javascript` と `typescript` を足す。JavaScript と TypeScript が
  混ざったフォルダは 1 つのプロジェクトとして扱う(`allowJs` の有無は §13.3)。
- 今の CLI は、`graph` と `list` が「対応していない言語」で終了コード 1、`analyze` は**中身が空の結果を終了コード 0 で返す**
  [確認]。後者は共通の土台の作業で明示のエラーにする(この仕様の前提)。

### 2.5 構文エラー

- JavaScript の正解役: **受理 / 拒否も位置も acorn を主**にする [案]。V8 は「ES2024 の範囲で受理する」側の確認と、
  位置の参考に使う。理由: 固定版の Node は ES2024 の外の構文(import attributes など)も受理する [文書: Test262 の差 499 件]ので、
  「ES2024 として拒否する」の正解役になれない。acorn は `ecmaVersion: 2024` で版を固定できる。
- TypeScript の正解役: `tsc` の最初の構文の診断(位置とコード)。
- 比べる項目: 最初の誤りの開始の行と桁。文言は比べない(acorn と V8 で違う)。
- **今の Orion は、早期エラーの多くを構文解析が終わってから検査するので、最初の誤りの選び方が違う** [確認]。5 例のうち 2 例で
  先に起きる誤りを報告しなかった。

| 入力 | V8(Node 22.24) | acorn(8.18.0) | Orion |
|---|---|---|---|
| `let x = 1;⏎let x = 2;⏎foo( ;` | 2:5 二重宣言 | 2:5 | **3:6** `;` |
| `break;⏎)` | 1:1 | 1:1 | **2:1** `)` |
| `class A { m(){ this.#q } }` | 1:20(`.` の位置) | 1:21 | 1:21 |
| `class A { constructor(){} constructor(){} }` | 1:27 | 1:27 | 1:27 |
| `a = 1;⏎if (x {` | 2:7 | 2:7 | 2:7 |

  (表の桁は 1 始まりに直した。V8 と acorn も一致しないことがある: 3 行目。)
- 寛容モード(壊れた所を飛ばす)は JavaScript / TypeScript に無い。C(§13)と Python(§15.2)の方式を移すのは最後の段階(J11)。
  それまで、構文エラーのあるファイルはグラフを作らず、位置つきで失敗する。

## 3. 構成

```
src/orionparser/graph/
  js_model.py      語彙(model.py と py_model.py に無いものだけ)
  js_builder.py    ESTree → 統合グラフ(スコープ、ノード、ref、type)。`build_js_graph(source, *, path, goal)` と `build_js_file(path)`
  js_globals.py    大域の名前の表(ES2024 / Node 24.20.0 / lib.dom.d.ts)。`tools/conformance/gen_js_globals.cjs` が作る
  js_flow.py       cfg と dfg
  js_project.py    モジュール解決、複数ファイルの結合、呼び先の解決
  js_lists.py      `list`(§14.1)
  js_analyze.py    `analyze` と、エンジン・VS Code の橋渡しの記号の一覧(§14.2)
  js_views.py / js_cache.py
  ts_types.py      TypeScript の追補(型の空間、宣言の併合、注釈から分かる受け手の型)
tools/conformance/
  check_js_graph.py ほか(§15)
tests/conformance/
  js_flow_cases/ js_runtime_cases/ js_projects/ ts_projects/
```

ファイルの分け方は目安で、受け入れ基準ではない。JavaScript と TypeScript は同じ生成器を使う(言語ごとに別の実装を持たない)。

## 4. 入力の AST について確かめたこと

グラフの作り方に影響する、今の AST(`parse --json` の既定の形)の性質。「AST の形」の欄はすべて [確認](動かすか、コードを読んだ)。

| AST の形 | 影響 |
|---|---|
| `range` は 0 始まり・終わりを含まない・**UTF-16 の単位**。`loc` は行が 1 始まり、桁が 0 始まりの UTF-16 | グラフの `col` は変換が要る(§5.2) |
| 行の区切りに `U+2028` / `U+2029` を含む | 行番号はエディタの数え方と違うことがある。ESTree に合わせる |
| **括弧は残らない**。`(x);` の式の範囲は `x` だけ | `(y) = function(){}` は名前が付かない(V8 で `y.name` は空文字列)が、AST では `y = function(){}` と同じ。`tokens` を見て区別する |
| `a?.b.c` は `ChainExpression` が全体を包み、`?.` の所の `optional` が `true`。`(a?.b).c` は包みの範囲が違う | 短絡の届く範囲は `ChainExpression` で決める |
| メソッドの `value`(`FunctionExpression`)は `(` から始まり、`id` は `null` | 名前と位置は `MethodDefinition` / `Property` から取る |
| 省略形 `{a}` の `key` と `value` は、同じ範囲を持つ別々のノード | `Use` を二重に作らない |
| `export default function(){}` は `id` が `null` の `FunctionDeclaration` | 束縛の名前は `*default*`(ES §16.2.3.7) |
| コメントは根の `comments` にだけあり、ノードに付いていない | `doc`(JSDoc の 1 行目)は位置で結ぶ |
| `arguments`、`undefined`、`eval` は普通の `Identifier` | 名前解決の規則で扱う |
| `if (a) function q(){}` は本体が直接 `FunctionDeclaration`(ブロックなし) | ES §B.3.3。暗黙のブロックを作る |
| `for (var i = 0 in {})` を受理する | 初期化子を持つ `for-in`(ES §B.3.5) |
| TypeScript の `private x: T`(引数プロパティ)は `TSParameterProperty` | 引数とフィールドの 2 つの束縛になる |
| TypeScript の本体の無いメソッドは `TSEmptyBodyFunctionExpression`、オーバーロードは `TSDeclareFunction` | `Func(is_definition=False)` |
| `Pipeline().parse()` を直接呼ぶと既定が `legacy`(位置なし) | グラフは `ast_shape="estree"` を明示する |

`estree_table.py` の `ALWAYS` に無い種類(`TaggedTemplateExpression`、`DebuggerStatement` など)もあるので、
種類の一覧はこの表からではなく文法から作る。

## 5. ノード

共通属性は Python と同じ(`kind`, `file`, `line`, `col`, `end_line`, `end_col`, `text`)に `range` を足す。
`variants`・`from_macro`・`in_system_header` は持たない。式文・変数の宣言の先頭の式は `stmt_range`(文の範囲)も持つ(§5.7)。

| kind | JavaScript での意味 | 固有の属性 |
|---|---|---|
| `File` | ソース 1 つ | `path`, `module`(プロジェクトでの識別子 = 根からの相対パス), `goal`, `goal_reason`, `strict`, `dynamic_scope`(§6.7) |
| `Func` | 関数。§5.1 の種類 | `name`, `qualname`, `func_kind`, `name_source`(`declared`/`inferred`/`none`), `is_async`, `is_generator`, `is_static`, `is_private`, `computed`, `strict`, `simple_params`, `params`(書かれたままの引数の列), `uses_this`, `uses_arguments`, `has_direct_eval`, `doc`, `complexity`(J4) |
| `Type` | `class`(式も) | `name`, `qualname`, `category`(`class`。TypeScript は §12), `extends`(書かれたままの式), `doc` |
| `Var` | 束縛 1 つ、またはプロパティ | §5.4 |
| `Block` | 本体・ブロック。スコープを作るものは `scope_kind` を持つ | `depth`(同じ関数かファイルの中で、囲む `Block` の数 + 1。関数の境目で数え直す), `scope_kind` |
| `Sel` | 選択 | `type`(`if`/`switch`/`case`/`default`/`try`/`catch`/`finally`)、`if` は `is_elif` |
| `Loop` | 反復 | `type`(`for`/`for-in`/`for-of`/`for-await-of`/`while`/`do`) |
| `Jump` | 飛び越し・中断 | `type`(`return`/`break`/`continue`/`throw`/`yield`/`yield*`/`await`), `label`(`break`・`continue`。無ければ `None`), `conditional`(`yield`・`await`) |
| `Label` | ラベル(C と共用) | `name` |
| `Stmt` | ほかの種類でない文 | `type`(`with`/`debugger`/`empty`/`directive`。`directive` は `name` に中身) |
| `Ope` | 演算子 1 つ | §5.5 |
| `Call` | 呼び出し | `callee_name`, `callee`(式なら `<expr>`), `call_kind`(`call`/`new`/`super`/`tagged`/`import`), `optional`, `conditional`, `resolved`, `reason` |
| `Use` | 名前の使用 | `name`, `access`, `maybe_tdz`, `typeof`, `partial`, `conditional` |
| `Num` / `Str` | 定数。数・BigInt・真偽・`null` は `Num`、文字列・正規表現・テンプレートの文字の部分は `Str` | `raw`, `value`。`Num` は `literal`(`number`/`bigint`/`boolean`/`null`)、`Str` は `regex`(`pattern`・`flags`)か `template=True` |
| `Import` | `import` 宣言、`require("…")`、`import(…)` | `form`(`static`/`require`/`dynamic`), `module`(文字列リテラルでなければ `None`), `names`(§5.8), `type_only` |
| `Export` | `export` 宣言、`module.exports = …`、`exports.x = …`、`Object.defineProperty(exports, …)` | `form`(`named`/`default`/`all`/`cjs`), `module`(再 export のとき), `names`(§5.8) |
| `Unresolved` | 解決できなかった対象 | `name`, `what`(`callee`/`type`/`symbol`/`module`), `reason` |
| `Entry` / `Exit` | `File` と `Func` の入口・出口。例外の出口は `Exit(how=raise)`。範囲は先頭・末尾の空の範囲 | — |

グラフに `complexity`(J4)と `call`・`cfg`・`dfg`・`type`・`include` 層はまだ無い。

**新しい種類は `Export` だけ**(Python の追加分 `Import`・`Stmt` は使う)。Python の `With` は文脈管理の意味なので、JavaScript の
`with` 文には使わない(`Stmt(type=with)` と `Block(scope_kind=with)`)。

### 5.1 関数の種類(`func_kind`)

| `func_kind` | 例 | 補足 |
|---|---|---|
| `declaration` | `function f(){}`、`async function* f(){}` | |
| `expression` | `const f = function g(){}` | `g` は式の中だけの束縛(§6.2) |
| `arrow` | `x => x` | `this`・`arguments`・`super`・`new.target` を持たない(ES §15.3)。外側へ解決する |
| `method` | `class C { m(){} }`、`{ m(){} }` | |
| `getter` / `setter` | `get x(){}` | 呼び出しの式が無くても実行される(§9.5) |
| `constructor` | `constructor(){}` | 書かれていないクラスには作らない(`Type` に `implicit_constructor=True`) |
| `field-init` | `x = this.y` の右辺 | 言語仕様は初期化子ごとに関数を作る(ES §15.7.10)。`this` はインスタンス |
| `static-block` | `static { … }` | 本体は関数と同じ扱い(ES §15.7.11) |

`async` とジェネレータは種類ではなく属性(どの種類とも組み合わさる)。フィールドの初期化子と `static` ブロックを `Func` にするのは、
外側の関数の制御フローやデータフローに混ぜないため。ESLint の code path も別の経路にする。V8 は 1 クラスのインスタンスの
フィールドをまとめて 1 つの関数に、静的なフィールドと `static` ブロックをまとめて別の 1 つの関数にする [固定版: バイトコード]。
突き合わせのときに合わせる(§15.3)。

位置と名前(J2 で決めた細部):

- メソッド・ゲッタ・セッタ・コンストラクタの `Func` の範囲は `MethodDefinition` / `Property`(キーを含む)。計算されるキーの式は
  その範囲の中にあるが、`ast` の親は外側(クラスかオブジェクトリテラル。役は `key`)で、中の `this` も名前も外側に属する。
- `static` ブロックの `Func` は、文を直接の子に持つ(本体の `Block` は作らない)。フィールドの初期化子は右辺の式の範囲。
- `doc` は、関数・クラスの直前の JSDoc(`/** … */`)の説明の 1 行目(タグで始まれば空文字列)。直前 = 間に空白とコメントだけ。関数の
  始まりのほか、それを入れる宣言・`export`・代入の文・`return`・オブジェクトのプロパティ・フィールドの直前も見る(`/** … */ const f = () => …`)。
  `f = g || function(){}` の関数にも付ける。正解役は typescript 5.9.3 の `getJSDocCommentsAndTags`。わざと変えた所が 3 つ:
  `{ /** … */ m(){} }` のように同じ行の前に字句があるコメントも取る、`/** … */ var a = …, b = …` は最初の変数だけに付ける、
  星が 3 つ以上のコメント(`/*** … */`)は JSDoc としない。
- 名前の付いた関数式は `Block(scope_kind=fn-name)` → `Func` の 2 段で、範囲は同じ。

### 5.2 位置

- `line` は 1 始まり、`col` は **1 始まりの文字数**(コードポイント)。`end_col` は最後の文字の位置。Python と同じにし、図と一覧の
  使い手が言語ごとに数え方を変えなくて済むようにする。
- `range` は ESTree のまま(UTF-16、終わりを含まない)。正解役(acorn、V8、tsc)がすべて UTF-16 なので、突き合わせはこれで行う。
- 例: `var a = "😀", b;` の `b` は `range` の始まりが 14、`col` は 14(文字数で 14 文字目)。UTF-16 の桁(1 始まり)なら 15。

### 5.3 確度

| 値 | 定義 |
|---|---|
| `direct`(確定) | **言語仕様が保証する**。その場所が実行されて結果を返すなら、必ずその相手になる。利用者のコードがどう書き換えても変わらない |
| `candidate`(候補) | なりうる相手として根拠を示せるが、保証は無い。`basis`(根拠)と `complete`(候補の集合が閉じているか)を付ける |
| `unresolved`(未解決) | 候補も示せない。`Unresolved` へ結び、`reason` に理由を書く |

`basis` の値: `rebound`(同じ束縛への複数の代入)、`flow`(到達定義)、`class`(クラスの階層)、`object`(オブジェクトリテラル)、
`annotation`(TypeScript の注釈)、`argument`(引数として渡した)、`implicit`(演算子などからの暗黙の呼び出し)、`dynamic-scope`
(`eval` / `with`)。`complete=True` と言ってよい条件は §9.4。確度は `call` 層だけでなく `ref` 層と `include` 層の辺にも付ける
(今の共通スキーマでは `call` 層だけ。§16.3)。

### 5.4 `Var`

言語仕様の環境レコードの束縛 1 つを 1 ノードにする。属性:

| 属性 | 値 |
|---|---|
| `role` | `global` / `local` / `param` / `import` / `attr`(クラスのフィールド、`this.x`)/ `enumerator`(TypeScript) |
| `decl_kind` | `var` `let` `const` `class` `function` `param` `catch` `import` `fn-name`(関数式の自分の名前)`class-name`(クラスの中から見える自分の名前)`arguments` `cjs-wrapper`(`require` など)`implicit-global` `undeclared`(既知の大域。宣言は無い)`default-export`(`*default*`)`private`(`#x`) |
| `scope` | 属するスコープの節点(`File` / `Func` / `Type` / `Block`)の ID |
| `mutable` | `const`・`import`・`class-name`・`fn-name`・`default-export` は `False` |
| `global_object` | Script の大域のとき。`var`・関数・宣言の無い名前は `True`、`let` / `const` / `class` は `False`(宣言の環境) |
| `per_iteration` | ループの先頭の `let`(`for`)、`let` / `const`(`for-in` / `for-of`)。`for (const …;;)` は反復ごとではない |
| `written_by_eval` / `aliased_by_arguments` | §6.7 / §6.5 |
| `builtin` | `undeclared` のとき `es` / `node` / `dom`(この順に調べる) |
| `imported` / `module` | `import` のとき。相手での名前(`default`、`*`)と指定子 |
| `member` / `is_static` | private 名のとき。`field` / `method` / `accessor`(get と set の組は 1 つの `Var`) |
| `captured` | 内側の関数から使われる |
| `default` / `annotation` / `param_index` | 引数のとき。同名の引数が 2 つあれば(strict でないとき)束縛は 1 つで、`param_index` は**最後のもの**(ES §10.2.11 の手順 25〜26。`(function(a,a){return a})(1,2)` は 2 [固定版])。`bind` の辺は両方から出す |
| `annexb` | §6.3 でできた関数スコープの束縛 |

Python は CPython の symtable に合わせて使う側のスコープにも `free` の `Var` を作るが、JavaScript には対応する正解の表が無いので
**作らない**。`Use` から束縛の `Var` へ直接 `ref` を張る(関数をまたぐときは辺に `closure=True`)。
同じスコープの同じ名前は 1 つの `Var` にまとめる(`var` の重複、`var` と関数、引数と本体の `var`)。`ast` の親は属するスコープの節点で、
`role` は `decl`、宣言が無いもの(`arguments`、包みの引数、既知の大域、暗黙の大域)は `symbol`。位置は最初の宣言。

### 5.5 `Ope.type`

`Assign`(`=`、宣言の初期化。`declared` に `let` など)、`AugAssign`(`+=` ほか)、`LogicalAssign`(`&&=` `||=` `??=`)、`Update`
(`++` `--`)、`Declare`(初期化子の無い宣言)、`Binary`、`Unary`、`Logical`(`&&` `||` `??`)、`Ternary`、`Member`(`a.b`、`a[b]`。
`computed`、`optional`、`private`)、`Chain`、`Sequence`、`Spread`、`Array`、`Object`、`Property`、`Pattern`(分割代入。
`name` = `object` / `array` / `rest` / `default`)、`Template`、`This`、`Super`、`Meta`(`new.target`、`import.meta`)、`Delete`、
`TypeAssert`(TypeScript)、`JSX`(§17 D4)。

テンプレート文字列 `` `a${x}b` `` は `Ope(Template)` の子に `Str` と式を順に置く。タグつき `` tag`c${1}` `` は
`Call(call_kind=tagged)` で、呼び先は `tag`、引数は文字列の並びと式(ES §13.3.11)。`Ope(Template)` は作らず、`Str`(役 `item`)と
式(役 `arg`)が `Call` の直接の子になる。`${…}` の間の空の文字列はノードにしない。

`name` は書かれた演算子(`=` `+=` `&&` `?:` `...` `[]` `{}` など)。`Member` は `.b` の `b`・`#p`・計算されるときは `[]`、`Property` はキー
(計算されるときは `[computed]`)、`Declare` は `var` / `let` / `const`。ほかの属性:

| `type` | 属性 |
|---|---|
| `Assign`(宣言の初期化)・`Declare` | `declared` = `var` / `let` / `const`。宣言子 1 つに 1 ノード。`for-in` / `for-of` の先頭の宣言は `Declare` |
| `Member` | `access` = `read` / `write` / `readwrite` / `call` / `del`、`computed`、`optional`(その所に `?.`)、`private` |
| `Update` | `prefix` |
| `Property` | `computed`、`shorthand`。クラスのフィールドは `declared=field` と `is_static`(初期化子が無くてもノードがある) |
| `Array`、`Pattern(array)` | `holes`(空きの番号。あるときだけ) |

オブジェクトリテラルのメソッド・ゲッタ・セッタは `Ope(Property)` を作らず、`Func` が `Object` の子になる(役 `member`)。
計算されないキー(`{1: x}`、`{"a": x}`)と、`import` / `export` の中の文字列は値ではないので、`Num` / `Str` を作らない。

### 5.5.1 `conditional`(文が走っても評価されないことがある)

`Call` は必ず持ち、`Use` と `Jump(yield / await)` は真のときだけ持つ。真になるのは、同じ文の中で次のどれかの内側にあるとき。関数・クラスの
初期化子の境目で偽に戻る。

- `&&` `||` `??` の右、`&&=` `||=` `??=` の右、`?:` の 2 つの枝、分割代入と引数の既定値。
- `a?.b.c(d)` の、最初の `?.` から後ろの全部(`.c(d)` の呼び出しと、計算されるキー・引数を含む)。`a` は入らない。`(a?.b).c(d)` の
  `.c(d)` は鎖(`ChainExpression`)の外なので入らない(ES §13.3.9)。
- `a ??= b` の `a` は偽(読みは必ず起きる)。書き込みが条件つきであることは `LogicalAssign` が表す。

`if` や `case` の枝は `conditional` にしない(制御フローの辺が表す)。

### 5.6 qualname と ID

ID の付け方は `model.py` の `IdAllocator` と Python の形をそのまま使う(`パス::qualname`、`パス::qualname#連番`、
`パス::スコープ:名前`、`パス::qualname#entry` / `#exit` / `#raise`、`パス::@file`)。絶対パスは入れない。

JavaScript に公式の修飾名は無いので、次で決める(J2 で実装)。同じ修飾名の 2 つ目からは `#2`、`#3` … を付ける。

| 入力 | qualname |
|---|---|
| `function f(){ function g(){} }` | `f`、`f.<locals>.g` |
| `class C { m(){} static m(){} #p(){} get x(){} set x(v){} }` | `C.m`、`C.static m`、`C.#p`、`C.get x`、`C.set x` |
| `const o = { k(){}, j: () => 1 }` | `o.k`、`o.j` |
| `const h = () => 1` | `h`(`name_source=inferred`) |
| `xs.map(x => x)` | `<arrow>`。同名が複数あれば `scope_key` の `#n` で分ける |
| `class C { ['a' + b](){} }` | `C.[computed]` |
| 最上位 | `<module>`(どのゴールでも) |
| 名前の無い関数・クラス・オブジェクト | `<anonymous>`、`<class>`、`<object>.k` |
| フィールドの初期化子、`static` ブロック | `C.<field x>`、`C.static <field x>`、`C.<static>` |

名前の推定は ES §8.4.5(NamedEvaluation)の範囲だけ: 変数の初期化、単純な代入、既定値、オブジェクトのプロパティ、フィールド。
`module.exports = function(){}` には名前が付かない [固定版: `name` は空文字列]。代入先が括弧つき(`(y) = function(){}`)なら付かず
[固定版]、右辺が括弧つき(`y = (function(){})`)なら付く [固定版: `y`]。括弧は AST に無いので代入先の前後の `tokens` で見る。
`{ __proto__: function(){} }` は付かず、`export default` は `default`。V8 が関数に付けた名前(バイトコードの見出し)と全ファイルで照合する(§15.2)。

### 5.7 `ast` 層

親子は ESTree の構造どおり。1 つの構文に 1 つのノードで、例外は次の通り。

| ESTree | グラフ |
|---|---|
| `ExpressionStatement` | ノードを作らない。式の一番上のノードが文を兼ね、`stmt_range` に文の範囲を持つ(括弧と `;` を含む)。ディレクティブは `Stmt(directive)` と子の `Str` |
| `VariableDeclaration` | ノードを作らない。宣言子ごとの `Ope(Assign / Declare)` が `stmt_range` に宣言全体の範囲を持つ(`for` の先頭の宣言は文ではないので持たない) |
| 宣言される名前(変数・引数・関数名・import) | ノードを作らない。`Var` と `bind` の辺が表す |
| `ClassBody`、`TemplateLiteral`(タグつき)、`ImportSpecifier` など | ノードを作らない |
| `for (let …)`、`catch (e)`、`switch`、`with`、名前つきの関数式、`if (a) function f(){}` | スコープの `Block` が 1 つ増える(§6.2): `Block(for)` → `Loop`、`Sel(catch)` → `Block(catch)` → 本体の `Block`、`Sel(switch)` → `Block(switch)` → `Sel(case)`、`Stmt(with)` → `Block(with)` → 本体 |
| `finally` | `Sel(finally)` → `Block`。範囲は `finally` の本体(ESTree に `finally` のキーワードの位置が無い) |
| `import(…)`、`require("…")`、CommonJS の export | 式の `Call` / `Ope(Assign)` の子に `Import` / `Export` が付く(役 `module`、範囲は親と同じ) |

役(`role`)は共通の語彙に `key`(計算されるキー)、`heritage`(`extends`)、`target` / `iter`(`for-in` / `for-of`)、`handler` / `finally`、
`case`、`object`(`with`)、`module`、`entry` / `exit` を足す。文の並びは `body`、式の並びは `item`、アローの式の本体は `value`。
子の `index` は親の中で一意で、同じ役の子は書かれた順に並ぶ。

### 5.8 `Import` / `Export` の `names`

`[相手での名前, こちらでの名前]`(`Import`)、`[こちらでの名前, 外から見える名前]`(`Export`)の列。書かれた順。

| 入力 | `names` |
|---|---|
| `import d, {a as b} from "m"` / `import * as ns from "m"` / `import "m"` | `[default, d], [a, b]` / `[*, ns]` / 空 |
| `const {a, b: c, ...r} = require("m")`(`await import("m")` も同じ) | `[a, a], [b, c], [*, r]`。`*` は残り全部。入れ子の分割代入の先は `None`、計算されるキーは `[computed]` |
| `const m = require("m")` / `const x = require("m").y` / 宣言の初期化でない `require("m")` | `[*, m]` / `[y, x]` / 空 |
| `export {x as y}` / `export {x as y} from "m"` / `export const {a} = o` | `[x, y]` / `[x, y]`(1 つ目は相手での名前)/ `[a, a]` |
| `export default 式` / `export default function f(){}` | `[*default*, default]` / `[f, default]` |
| `export * from "m"` / `export * as ns from "m"` | `[*, *]` / `[*, ns]` |
| `exports.a = b` / `exports.a = 1` / `exports[k] = 1` | `[b, a]` / `[None, a]` / `[None, *]` |
| `module.exports = {a, b: c, m(){}, ...r}` | `[a, a], [c, b], [None, m], [None, *]` |
| `module.exports = f`(オブジェクトリテラル以外) | `[f, module.exports]` |
| `Object.defineProperty(exports, "c", …)` | `[None, c]` |

## 6. 名前解決(`ref` 層)

### 6.1 辺にするもの・しないもの

| 辺 | 属性 |
|---|---|
| `Use` → `Var` | `access` = `read` / `write` / `readwrite` / `call` / `del`、関数をまたげば `closure=True` |
| 宣言の節点 → `Var` | `access=bind`、`range`(宣言の識別子の範囲)、`line`(その行)、`init`(そこで値が入るか)、`hoisted`(入口でできる)。変数は宣言子の `Ope(Assign / Declare)`(分割代入の中の名前も)、import は `Import`、`export default 式` は `Export`、private のフィールドは `Ope(Property)`、引数は `Func`、`catch` の引数は `Block(catch)` から出す |
| `Var(import)` → 相手のモジュールの `Var` | `access=alias`(プロジェクト結合の後。§10) |
| `Var`(ブロックの関数)→ `Var`(関数スコープ、`annexb`) | `access=annexb`(§6.3) |
| 宣言子の `Ope` → `Var` | `access=write`、`range`、`line`。`var x = 1` の書き込みが宣言した `var` と別の束縛へ行くときだけ(§6.3 の `catch`、`with`) |
| `Use(#p)` → `Var(attr)`(private 名) | ES §9.2。クラスの字句の入れ子で決まるので `direct`。メソッドの `Func` からはその `Var` へ `bind` |
| `Use` → `Unresolved` | 宣言が無い(§6.6)。`with` の中では、束縛への `candidate` に加えて張る(§6.7) |
| `Use(ラベル)` は作らない | `break lab` は cfg の辺で表す |

全部の `ref` の辺が `certainty` を持つ(`direct` / `candidate` / `unresolved`)。`delete x` は `access=del`、`typeof x` は `Use` に `typeof=True`、
`export { x }` は `access=read` で `Use` に `export=True`(そこで値を読むわけではない)。省略形 `{ a }` の `Use` は 1 つ。

プロパティ名(`a.b` の `b`、`{b: 1}` の `b`)は名前の使用ではない。`Use` にしない。受け手がそのクラスの `this` のときだけ、
`Ope(Member)` から `Var(role=attr)` へ `ref` を張る(確度は §8.4)。

### 6.2 スコープ

| スコープ | 節点 | 入る束縛 | 根拠 |
|---|---|---|---|
| 大域(Script) | `File` | 最上位の `var`・関数は大域オブジェクト、`let`/`const`/`class` は宣言の環境 | ES §9.1.1.4、§16.1.7 |
| モジュール | `File` | 最上位のすべてと import | ES §9.1.1.5、§16.2.1.6.4 |
| CommonJS | `File` | 最上位のすべてと、包みの引数 5 つ | Node |
| 関数の引数 | `Func` | 引数、`arguments`(アロー以外)、引数に式が無ければ本体の `var` も | ES §10.2.11 |
| 関数の本体 | `Block(scope_kind=function-body)` | **引数に式(既定値など)があるときだけ**別のスコープ。本体の `var` と `let`(アローの式の本体も。中の `eval` が作る束縛は引数から見えない) | ES §10.2.11 の手順 27〜30 |
| 関数式の名前 | `Block(scope_kind=fn-name)` | `function g(){}` の `g`(書き換えられない) | ES §15.2.5 |
| ブロック | `Block(scope_kind=block)` | `let` `const` `class` 関数宣言 | ES §14.2.3 |
| `switch` | `Block(scope_kind=switch)` | 全 `case` で 1 つ | ES §14.12.4 |
| `for` の先頭 | `Block(scope_kind=for)` | `let` / `const`。反復ごとに新しい束縛 | ES §14.7.4.4、§14.7.5 |
| `catch` | `Block(scope_kind=catch)` | 引数。本体のブロックは別 | ES §14.15.2 |
| クラス | `Type` | 自分の名前(書き換えられない)と private 名 | ES §15.7.14 |
| `static` ブロック・フィールド | `Func` | §5.1 | ES §15.7.10、§15.7.11 |
| `with` | `Block(scope_kind=with)` | 静的には分からない | ES §9.1.1.2、§14.11 |

補足(J2 で決めた細部):

- 「引数に式がある」は ContainsExpression(ES §15.1.2)= 既定値か計算されるキーが、入れ子のどこかにある。分割代入だけ(`{a}`)や残余引数だけ
  なら分けない。V8 は「単純でない引数」なら全部分けるが、式が無ければ外から区別できない [固定版: `scopeChain`]。
- 名前の付いた関数式のスコープは関数の外側に 1 つ。同名の引数・`var` があれば内側が勝つ。
- `switch` の判断の式、`with` の対象の式、`for-in` / `for-of` の `var` の先頭は外側のスコープ。`for (let x of x)` の右の `x` は内側(TDZ)。
- `extends` の式はクラスのスコープの中(自分の名前は TDZ)だが、private 名は外側のクラスのもの(ES §15.7.14)。
- `export default` の束縛は `*default*`。名前のある関数・クラスなら、その名前の束縛だけを作る。
- CommonJS は、包みの引数 5 つを常に `File` の `Var` にする。最上位の `arguments` は包みの関数のもの。包みの引数は引数なので、同名の
  ブロックの関数(`{ function require(){} }`)は `var` に写らない(ES §B.3.2.1)[固定版: `vm.compileFunction` で確かめた。J3 で直した]。

例と結果(すべて V8 で動かして確かめた [固定版]):

| 入力 | グラフ |
|---|---|
| `var x=1; (function(a=()=>x){ var x=2; return a() })()` | 既定値の `x` → 大域の `Var`、本体の `x` → 別の `Var(function-body)`(実行結果 1) |
| `(function(x, a=()=>x){ var x; x=5; return a() })(1)` | 引数の `x` と本体の `x` は別の `Var`。本体側は引数の値で始まる: 引数 → 本体へ `dfg(copy=True)`(実行結果 1) |
| `(function g(){ g=1; return typeof g })()` | `g=1` は `Var(fn-name, mutable=False)` への `write`。strict でなければ黙って無視(実行結果 `function`)、strict なら TypeError |
| `class C { static m(){ return C } }; const D=C; C=null;` | 中の `C` → `Var(class-name)`、外の `C` → 外側の `Var(class)`(`D.m()===D` が真) |
| `for (let i=0;i<2;i++) fs.push(()=>i)` | `Var(let)` は 1 つ、`per_iteration=True`(実行結果 0,1) |

### 6.3 巻き上げと Annex B

- `var` と関数宣言は関数(またはファイル)の入口で束縛ができる。`var` の初期値は `undefined`、最上位の関数宣言は入口で関数になる
  (ES §10.2.11、§16.1.7)。関数宣言の束縛の定義の位置は「入口」とし、`bind` の辺に `hoisted=True` を付ける。
- **ブロックの中の関数宣言**(ES §B.3.2): strict でなく、普通の関数(`async`・ジェネレータでない)で、外側のブロックの
  `let`/`const` や引数名と衝突しないときだけ、関数スコープにも `var` の束縛ができる。宣言の文を実行した時点で、ブロックの束縛の値が
  関数スコープの束縛へ写る。`Var` を 2 つ作り、`ref(access=annexb)` と `dfg` で結ぶ。関数スコープに `var` か関数の束縛が既にあれば、
  新しく作らずにそれへ結ぶ(`annexb` の印は、この規則だけでできた `Var` に付ける)。
- CommonJS の最上位では、包みの 5 つの名前(`require` など)が関数の引数に当たるので、同名のブロックの関数は写らない。`var require;` を
  足しても、`if (1) function exports(){}` でも同じ [固定版]。
- 衝突として見るもの: 間にあるブロック・`for`・`switch` の `let` / `const` / `class` / **ブロックの関数**、分割代入の `catch` の引数、関数の引数、
  関数の最上位の `let` など。単純な `catch (f)` の引数は妨げない(ES §B.3.4)。同じブロックの中の同名の関数 2 つは、両方とも写す(V8 と同じ)。
- `arguments` という名前のブロックの関数は、新しい束縛を作らず `arguments` の束縛へ写る。

| 入力(strict でない) | 結果 [固定版] |
|---|---|
| `{ function g(){} } typeof g` | `function`(外の `g` は関数スコープの `Var`) |
| `var a = typeof g; { function g(){} } a` | `undefined`(束縛はあるが、まだ写っていない) |
| `(function(){ { let g=1; { function g(){} } } return typeof g })()` | `undefined`(外側の `let` と衝突するので束縛を作らない) |
| `(function(g){ { function g(){} } return typeof g })(1)` | `number`(引数と同名なので作らない) |
| `{ async function g(){} } typeof g` | `undefined` |
| `{ g=1; function g(){} } typeof g` | `number`(`g=1` はブロックの束縛への書き込み) |
| `'use strict'; { function g(){} } typeof g` | `undefined` |
| `{ function g(){return 1} { function g(){return 2} } } g()` | 言語仕様では 1、**V8 は 2** |

  最後の行は V8 が言語仕様と違う: 内側の `g` を `var g` に替えると外側のブロックの関数 `g` とぶつかる(ES §B.3.2.1、§14.2.1)ので写らない。
  Test262 の `annexB/language/function-code/block-decl-nested-blocks-with-fun-decl.js` が 1 を期待する。グラフは言語仕様に合わせ、内側から
  関数スコープへの `annexb` の辺を張らない。外の `g` が関数スコープの `var` に結ばれることは、どちらでも同じ。

- `catch (e) { var e = 1 }`(ES §B.3.4): `var e` の束縛は関数スコープにできるが、初期化の書き込みは `catch` の引数へ行く。
  宣言と書き込みで行き先が違う(ほかは `with` の中の `var x = 1` だけ)。`bind` は関数スコープの `Var`(`init=False`)、`write` は `Var(catch)`
  [固定版: `var e=0; try{throw 9}catch(e){var e=1} e` は 0]。`for (var e in …)` も同じ。

### 6.4 TDZ

`let` / `const` / `class` の束縛は、宣言が実行されるまで読めない(ES §9.1.1.1、§14.3.1)。読みが宣言より前に実行されうるとき、
`Use` に `maybe_tdz=True` を付け、その文から暗黙の例外の辺を出す(§7.3)。

- `{ x1; let x1 = 1; }` → `maybe_tdz=True`。
- `let b = 1; const c = b;` → 付けない。
- 別の関数から外側の `let` を読む → 静的に順序が決まらないので付ける。
- `switch(1){ case 0: let z=1; case 1: z=2 }` → `z=2` に付ける [固定版: ReferenceError]。

Python の `maybe_unbound`(`LOAD_FAST_CHECK`)に当たる。**規則は V8 が `ThrowReferenceErrorIfHole` を出す条件と同じにした** [固定版: 全ファイルで
束縛ごとの個数が一致。§15.2]。対象は `let` / `const` / `class`、クラスの中から見える自分の名前、import(名前空間 `* as ns` は除く)、単純でない引数、
分割代入の `catch` の引数。次のどれかなら `maybe_tdz=True`:

1. 束縛と別の関数にある(フィールドの初期化子・`static` ブロックも別の関数)。後から必ず呼ばれる関数でも付く。
2. 束縛が `switch` のスコープにある。
3. 初期化が終わる位置(宣言子の終わり、`for-in` / `for-of` は右の式の終わり、クラスは本体の終わり)より前に書かれている。
   `let x = x`、`(a = b, b)`、`class A extends A` がこれ。`let { a, b = a } = o` の `a` は実際には読めるが、V8 も検査を出すので付ける。

`delete x`、`export { x }`、import への書き込み(いつでも TypeError)には付けない。Script の最上位の `let` も同じ規則。

V8 は既定では、**先に通った検査に支配される 2 回目以降の検査を省く**(`--ignition-elide-redundant-tdz-checks`、既定で有効)。上の比較は
これを切って行う(`--no-ignition-elide-redundant-tdz-checks`)。

### 6.5 `this`・`super`・`arguments`・`new.target`

- `this` は名前ではない。`Ope(This)` に `binds_to`(解決したスコープの節点の ID)を持たせる。アローと直接の `eval` は外側へたどる
  (ES §9.4.4)。行き先は `Func`(普通の関数・メソッド・フィールド・`static` ブロック)か `File`。`super` は `Ope(Super)`、`new.target` は
  `Ope(Meta, name=new.target)` で同じ規則、`import.meta` は `Ope(Meta, name=import.meta)` で `File`。計算されるキーと `extends` の中は外側。
  途中のアローも含めて `Func.uses_this=True` にする。
- 受け手の型が分かるのは、クラスのメソッド・ゲッタ・コンストラクタ・フィールドの `this`(そのクラスかサブクラスのインスタンス。
  `static` ならクラス自身)。普通の関数の `this` は呼び方で決まるので型を言わない。メソッドも `const m = c.m; m()` のように
  取り出せるので、`this` から作る呼び先は `candidate` までにする(private を除く。§9.2)。
- `arguments` は `Var(decl_kind=arguments)`。使う関数にだけ作る。`arguments` という名前の束縛に最初に入るのが関数の引数オブジェクトであれば、
  その関数の `uses_arguments=True`: 宣言が無いときと、`var arguments`(初期化子があってもなくても)だけのとき。同名の引数・関数宣言・
  最上位の `let` / `const` / `class` があれば、オブジェクトは作られない(ES §10.2.11 の手順 15〜22)。
- **引数とのつながり**: `uses_arguments` の関数が strict でなく引数が単純なとき、`arguments[0]` と引数は同じ値を指す(ES §10.4.4)
  [固定版: `(function(a){ arguments[0]=9; return a })(1)` は 9]。その関数の**全部の引数**の `Var` に `aliased_by_arguments=True` を付け、
  dfg が不完全であることを示す(C の `address_taken` と同じ考え)。アローの中から外側の `arguments` を使うときも同じ。
  `var arguments; arguments[0]=9` も 9 [固定版]。CommonJS の最上位も strict でなければ同じで、`arguments[0]=5; exports` は 5 [固定版]。
  このとき包みの引数 5 つに付ける。

### 6.6 宣言の無い名前

どのスコープにも束縛が無い名前は、大域オブジェクトの名前として扱う。

- 既知の名前(ES の組込み、Node の大域、`lib.dom.d.ts` の名前): `Var(role=global, decl_kind=undeclared, builtin=es|node|dom)`。
- 大域オブジェクトが `Object.prototype` から継承する 12 の名前(`hasOwnProperty` `valueOf` `constructor` `toString` `__proto__` など)も、裸で書いて
  例外にならない [固定版]ので既知の名前(`builtin=es`)にする。表は固定版の Node の大域オブジェクトのプロトタイプの鎖から作る。
- strict でない所での `q = 1`: `Var(decl_kind=implicit-global)` を作る(J2 では 1 ファイルに 1 つ。プロジェクト結合で全体に 1 つ)。
  そのファイルの `q` の使用は全部(strict の所も)これに結ぶ。strict なら例外の辺。
- 読みだけで既知でもない: `Unresolved(what=symbol, reason=宣言が見つからない)`。その文に暗黙の例外の辺。`typeof q` は例外にならない
  (ES §13.5.3)。

### 6.7 `eval` と `with`

| 形 | 扱い |
|---|---|
| 直接の `eval(…)`、strict でない | 呼び出した関数の `var` スコープに新しい束縛ができうる(ES §19.2.1.3)[固定版]。そのスコープを**通って外へ**解決する名前(内側の関数の中も)の `ref` を `certainty=candidate, basis=dynamic-scope, dynamic=["eval"]` に落とす。そのスコープや内側のブロックに束縛がある名前は変わらないので落とさない。スコープの節点に `dynamic_scope=["eval"]` |
| 引数の既定値の中の直接の `eval` | 引数の外側に専用の環境ができる(ES §10.2.11)。引数の名前は落とさず、関数の外へ出る名前だけ落とす |
| Script の最上位の直接の `eval` | できるのは大域の束縛なので、名前の行き先は変わらない。落とさない(V8 も実行時の探索にしない)。`File` に `dynamic_scope=["eval"]` |
| 直接の `eval(…)`、strict | 新しい束縛は外へ漏れない [固定版]。落とさない。節点に `dynamic_scope=["strict-eval"]` |
| 直接の `eval` 全部 | 外側の変数への書き込みがありうるので、その場所から見えている全束縛に `written_by_eval=True` を付け、dfg を不完全とする。内側の同名の束縛に隠れているものには付けない。`arguments` にも付ける(`eval('arguments = 5')` [固定版])が、strict の `eval` からは付けない(strict のコードは `arguments` に代入できない。ES §13.15.1)。private 名には付けない |
| 間接の `eval`(`(0,eval)(…)`、`eval?.(…)`)、`Function(…)` | 大域のスコープだけに影響する(ES §19.2.1.1、§20.2.1.1.1)。同じ名前の大域ができても行き先は同じなので落とさず、`File` の `dynamic_scope` に `indirect-eval` を入れる。**印にするもの**: 大域の `eval` を直接の呼び出し以外で**読んだ**とき(`(0,eval)`、`const e = eval`、`[eval]`、引数に渡す、`eval?.()`。その後に呼ばれるかは見ない)、`globalThis` / `window` / `self` / `global` の `.eval`、`Function(…)` と `new Function(…)`。**印にしないもの**: `typeof eval`、`eval` への代入、局所の束縛の `eval` / `Function`。`Function` の別名(`const F = Function`)、`f.constructor("…")`、`setTimeout("…")`、CommonJS の `require("vm")` は見つけない |
| `with (o) { x }` | 本体の中の名前は `o` のプロパティかもしれない(ES §14.11)。字句の束縛へ `candidate`(`dynamic=["with"]`)、加えて `Unresolved(what=symbol, reason=with の対象のプロパティかもしれない)` へ。`with` の中で宣言された束縛は落とさない。`with (o) { var x = 1 }` は、宣言は関数、書き込みは `o.x` かもしれないので `write` の辺を別に張る |

直接かどうかは、呼び先が識別子 `eval` で `?.` でないこと。`(eval)(…)` も直接(V8 も同じ [固定版])。`eval` が局所の束縛でも直接とみなす
(値が本物の `eval` なら直接の `eval` になるため)。

文字列リテラルの `eval("…")` の中身は解析しない(§17 D3)。

## 7. 制御フロー(`cfg` 層)

関数・モジュール・フィールドの初期化子・`static` ブロックごとに、`Entry` から `Exit`(正常な出口)と `Exit(how=raise)`(例外による
出口)までをつなぐ。`branch` の語彙は `py_model.py` のものを使い、JavaScript の `catch` は `except`、`throw` は `raise` と書く
(図では「catch」「throw」と表示する)。

### 7.1 単位

文を節点とする。次は文より細かく分ける(評価の順と位置が別々に決まり、V8 も別の停止位置を持つため)。

- `let a = f(), b = g();` は宣言子ごとに 1 節点。
- `for (init; test; update)` は 3 つの部分。`for-of` / `for-in` は、対象の評価(1 回)と、次の要素の取り出し(反復ごと)。
- `switch` は、判断の値と、各 `case` の比較。
- 関数の引数の既定値と分割代入は、`Entry` の次の 1 節点(`part=params`)。

**式の中の分岐は、文の節点の中に閉じる**(C・Python と同じ)。`a && f()`、`a ?? f()`、`a ? f() : g()`、`a?.b(f())` では:

- 評価されないことがある `Call` / `Use` に `conditional=True`。`a?.b(n++).c` の `n++` は `a` が `null` なら評価されない
  [確認]。範囲は `ChainExpression` の終わりまで(ES §13.3.9)。
- dfg はこれを見る(条件つきの書き込みは前の定義を消さない)。
- フローチャートの箱は分けない。分けて描く選択肢は §17 D10。

### 7.2 文ごとの形

| 文 | 辺 |
|---|---|
| `if` | 条件から `true` / `false` |
| `while` / `do` / `for` | 条件から `true` / `false`、本体の終わりから `loop-back`。`continue` は更新式か条件へ |
| `for-of` / `for-in` / `for-await-of` | 取り出しから `true`(要素あり)/ `false`(尽きた)。`false` の辺は代入の前の状態を運ぶ |
| `switch` | 判断 → 最初の `case` の比較 → 合えば本体へ `case`、合わなければ次の比較へ `false`。どれも合わなければ `default`(途中に書いてあっても最後に選ばれる)。`break` が無ければ次の本体へ `fallthrough`。ES §14.12.2 |
| ラベル | `break lab` はラベルの文の後へ、`continue lab` はそのループの次の反復へ |
| `return` / `throw` | `Exit` へ `return`、処理先か `Exit(how=raise)` へ `raise` |
| `try` | 下の節 |
| `with`、`debugger`、式文 | 次へ `flow` |
| 宣言だけの `var x;`、関数宣言、`import` | `no_code=True`(実行時に何も起きない)。透過の節点 |

**定数の条件**は V8 と同じに畳む。V8 で確かめた例 [確認]:

| 畳む(取られない側へ辺を張らない) | 畳まない |
|---|---|
| `if (0)`、`if ('')`、`if (null)`、`if (!1)`、`if (true)`、`if (-1)`、`` if (`x`) ``、`while (true)`、`while (1)`、`for (;;)` | `if (1 && 0)`、`if (void 0)`、`if (undefined)`、`if (1 === 2)`、`if (a \|\| true)` |

固定版で取り直し、畳む条件の一覧を仕様に確定する。到達しない文は辺を持たず `reachable=False`(`return` の後、`for(;;)` の後など)。
到達しない所の `var` と関数宣言の束縛は残す(巻き上げは到達に関係ない)。

### 7.3 例外の辺

例外を起こしうる節点から、最も内側の処理先(`catch`、`finally` の例外用の写し)へ、無ければ `Exit(how=raise)` へ。
`exc=True`。`throw` 文以外は `implicit=True`。文の束縛の前の状態を運ぶ。

**起こしうる** [案]: 関数の呼び出し・`new`・タグつきテンプレート・`import()` の引数の文字列化、プロパティの読み書き・`delete`
(受け手が `null` / `undefined`、ゲッタ、Proxy)、宣言の無い名前の読み、`maybe_tdz` の読み書き、`const` への書き込み、分割代入、反復
(`for-of`、スプレッド)、`yield` / `await`、算術・比較・テンプレートの変換(オブジェクトの `valueOf` / `Symbol.toPrimitive`、
BigInt と数の混在、Symbol)、`in`、`instanceof`、クラスの `extends`、計算されるプロパティ名。

**起こさない**: 定数、束縛の確定した局所の読み、代入、`typeof`、`void`、`!`、`===` / `!==`、`&&` `||` `??` `?:` の判定、
関数・アローの生成、`return`、オブジェクト・配列リテラルの組み立て(スプレッドと計算されるキーを除く)、`this`(派生クラスの
コンストラクタの `super()` より前を除く)。

数えない例外: メモリ不足、スタックあふれ、外部からの終了。

### 7.4 `try` / `catch` / `finally`

- `finally` は Python と同じく、横切る出口の種類ごとに写し(`copy_of`、`copy_reason` = return / break / continue / raise)を敷く。
- `finally` の中の `return` / `break` / `throw` は、元の出口を上書きする(ES §14.15.3)
  [確認: `try{return 1}finally{return 2}` は 2]。その写しから本来の行き先への辺は無い。
- `return f()` は、`f()` を評価してから `finally` を通り、評価済みの値を返す。
- `catch` は例外の種類を選ばない(必ず入る)。Python の「合わない `except`」に当たる辺は無い。`catch` の引数の分割代入は
  例外を起こしうる。

### 7.5 反復子の後始末

`for-of` を `break`・`return`・`throw`・外側への `continue` で抜けると、反復子の `return()` が呼ばれる(ES §7.4.9、§14.7.5)。
分割代入 `[a] = it` も同じ。V8 のバイトコードにもその経路がある [確認]。節点は増やさず、抜ける辺に `closes_iterator=True` を付け、
その所から例外が起きうることを例外の辺で表す。`for-in` と、尽きて終わった場合には無い。

### 7.6 中断点(`yield` / `await`)

- `yield` を含む節点に `suspends=["yield"]`。再開は 3 通り(ES §27.5.3): `next()` → 次へ `flow`、`throw()` → 例外の辺
  (`implicit=True`)、`return()` → `finally` を通って `Exit` へ `return`(`implicit=True`)
  [確認: 中断中に `return(5)` を呼ぶと `finally` が走る]。
- `await` は `suspends=["await"]`。再開は値(`flow`)か拒否(例外の辺)の 2 通り。`for-await-of` の取り出しと後始末も含む。
- 入口: ジェネレータの本体は最初の `next()` まで走らない。引数の評価は呼び出しの時に走る。`Entry` → 引数 → 本体の順は変えず、
  `Func` の `is_generator` で表す。
- `async` 関数の `Exit(how=raise)` は「呼び元へ投げる」ではなく「Promise の拒否」なので、`rejects=True` を付ける。

### 7.7 循環的複雑度

`complexity` = 1 + `if`・`for`・`for-in`・`for-of`・`while`・`do`・`case`(`default` を除く)・`catch`・`?:`・`&&`・`||`・`??`・
`&&=`・`||=`・`??=`・`?.` の数。正解役は ESLint の `complexity` 規則。手元の ESLint 10.1.0 の規則は、上の項目のほかに**既定値
(`AssignmentPattern`)も数える** [確認: 規則のソースを読んだ]。C と Python は既定値を数えない。どちらに寄せるかは §17 D9。

## 8. データフロー(`dfg` 層)

### 8.1 定義と使用

関数ごとに cfg の上で到達定義を解く。`Entry` から到達できる文だけが加わる。定義は: 宣言の初期化、代入・複合代入・論理代入・`++` / `--`、
引数、`catch` の引数、`for-of` / `for-in` の変数、分割代入の各束縛、関数宣言(入口、または §6.3 の写し)、クラス宣言、import。

- 初期化子の無い `var x;` は定義ではない。`let x;` は `undefined` を入れる定義。
- 論理代入 `a ??= b` は、`a` の読みと、条件つきの書き込み(前の定義を消さない)。
- 例外の辺・`for-of` の尽きた辺は、束縛の前の状態を運ぶ。

### 8.2 分割代入

`const {a, b: {c = f()}, ...r} = o;`

- `a`、`c`、`r` がそれぞれ別の定義。`Ope(Pattern)` の辺に `path`(`.a`、`.b.c`、`...`)を持ち、右辺のどの部分かが分かる。
- 評価は書かれた順。`c` の既定値 `f()` は、値が `undefined` のときだけ評価される → `f()` の `Call` は `conditional=True`、
  `c` の定義は 1 つ。
- `[x, y] = [y, x]` の右辺の読みは、代入の前の定義を見る。
- `({a: o.p} = v)` の `o.p` はプロパティへの書き込み(§8.4)。

### 8.3 クロージャ

関数をまたぐ流れは、`dfg` ではなく `ref` 層で表す(Python の §17.7 と同じ)。ある `Var` の書き込み箇所は、その `Var` への `ref` の
入り辺のうち `write` / `readwrite` / `bind` のもの。捕まえた変数を内側の関数で読む `Use` には、関数内の定義が無ければ `dfg` の辺を
付けない。外側の関数の中で捕まえられた変数は、呼び出しの間に内側の関数が書き換えうる。書き換える内側の関数があるとき、
`Var` に `written_in_closure=True` を付け、dfg が不完全であることを示す。

### 8.4 プロパティ

**追う範囲**(Python と同じ所で止める):

| 形 | 扱い |
|---|---|
| `a.x = …`、`a[i] = …` | `a` の部分的な書き込み(`Use(partial=True)`)。`a` の定義を消さない |
| クラスの中の `this.x`、フィールド `x = …`、`#x` | `Var(role=attr, scope=クラス)` への `ref`。`#x` は `direct`、ほかは `candidate, basis=class` |
| 受け手の型が分からない `obj.x = …` | プロジェクトの全クラスの `Var(attr, name=x)` へ `access=maybe-write` |
| オブジェクトリテラルのプロパティ | `const o = {k: …}` の `o` が書き換えられず外へ渡らないときだけ、`o.k` の読みと結ぶ。それ以外は追わない |
| 別名(`const p = o; p.x = 1`)、配列の要素、`Object.assign`、`Map` | 追わない。追っていないことを `Var` の `escapes=True` で示す |

ヒープの解析(別名解析)は範囲に入れない。

## 9. 呼び出し(`call` 層)

### 9.1 `Call`

1 つの `CallExpression` / `NewExpression` / `TaggedTemplateExpression` / `ImportExpression` に 1 ノード。

- `callee` は書かれた呼び先。名前か、名前・`this`・`super`・`new.target`・`import.meta` から始まるプロパティの並びなら、その綴り(`a.b`、
  `this.#p`、`a?.b`、`super`)。間の空白とコメントは入れず、`(a?.b)()` の括弧も入れない。計算されるキーやほかの式を含めば `<expr>`。
  `import(…)` は `import`。`callee_name` は同じ値で、`<expr>` のときだけ空文字列(Python と同じ)。
- `call_kind` = `call` / `new` / `super`(`super(…)` だけ。`super.m()` は `call`)/ `tagged` / `import`。
- `optional` は `f?.()`(その所に `?.`)。`a?.b()` は `Member` の側が `optional`。`conditional` は §5.5.1。
- 子の役は `callee`、`arg`(書かれた順)。

`resolved` は Python の語彙を使う(`direct` / `class` / `method` / `imported` / `builtin` / `dynamic` / `unknown` / `candidate`)。
**J6 までは `None`**(`reason` は空文字列)で、`call` 層の辺も無い。

### 9.2 確定(`direct`)にする条件

言語仕様が保証するものだけ(§5.3)。1 つの `Call` から出る `direct` の辺は 1 本まで。

| 形 | 条件 | 辺 |
|---|---|---|
| `f()`、`f` は関数宣言 | 束縛がその 1 つの宣言だけで、どこからも書き込まれない。`eval` / `with` の影響を受けない。Script の大域なら、ほかのファイルからも書けるので `candidate` | `Func` |
| `f()`、`const f = …関数…` | `const` で、初期化子が関数式・アローそのもの(括弧は可) | `Func` |
| `let` / `var` の `f` | 書き込みがその初期化だけで、読みの前に必ず初期化される | `Func` |
| `import {f} from './m.js'; f()` | §10 で 1 つの束縛に決まり、その束縛が上の条件を満たす | `Func` |
| `new C()` | `C` が同じ条件で 1 つのクラス(または関数)に決まる | `Type`。書かれたコンストラクタは `Type` の子なので、別の辺は張らない |
| `this.#p()`、`C.#p()` | private メソッド。書き換えも上書きもできない(ES §9.2、§7.3.31) | `Func` |
| `(() => …)()`、`(function(){…})()` | 呼び先が関数式そのもの | `Func` |
| `super()` / `super.m()` | — | `candidate`(`Object.setPrototypeOf` で変わる) |

### 9.3 候補(`candidate`)

| 形 | 候補 | `basis` |
|---|---|---|
| 複数の書き込みがある束縛の呼び出し | 書き込まれうる各関数。到達定義で絞る | `rebound` / `flow` |
| `this.m()` | そのクラスから上へ最初に見つかる `m` と、プロジェクト内のサブクラスの上書き | `class` |
| `c.m()`、`const c = new C()` | `C` から上へ最初の `m` | `class` |
| `C.s()` | `static` のメソッド(継承を含む) | `class` |
| `super.m()` / `super()` | 親クラスの `m` / コンストラクタ。`extends` が式なら未解決 | `class` |
| `o.k()`、`const o = { k(){}, j: a }` | リテラルのプロパティ | `object` |
| `const {k} = o; k()` | 同じ | `object` |
| `f.call(…)`、`f.apply(…)`、`f.bind(…)()`、`Reflect.apply(f, …)` | `f` の候補。`via=call` など | 元と同じ |
| `xs.map(f)`、`setTimeout(f)`、`p.then(f)`、`emitter.on("e", f)` | 引数に渡した関数。`via=argument` | `argument` |
| `import("./m.js")` | 呼び先は `import` 自身。取り込みは §10 | — |

### 9.4 `complete` と未解決

`complete=True` と言えるのは、候補が **束縛への書き込みの全部**から作られ、どの書き込みも関数そのもので、束縛が `eval`・大域・`export` を
通じて外から書けないときだけ。プロパティ経由の候補は、プロトタイプの書き換えを否定できないので常に `complete=False`。

未解決の理由(`reason` の決まった文言): 引数に束縛された値の呼び出し / 受け手の型が決まらない / 計算されるプロパティ名 / 呼び先が名前でも
プロパティでもない式 / プロジェクト外のモジュール / `eval`・`with` の影響 / `extends` の式を解決できない / 宣言が見つからない。

組込み(`console.log`、`Math.max`、`[].map`)は、名前が書き換えられていなければ `resolved=builtin`(辺は無い)。`xs.map()` のように受け手の型が
分からないものは、名前が組込みと同じでも `dynamic` のままにする。

### 9.5 呼び出しの式が無い呼び出し

受け手のクラスが分かるときだけ `candidate, basis=implicit` の辺を出す。分からなければ辺を出さず、件数を `File` の `implicit_unknown` に
数える。

- ゲッタ / セッタ: `c.g`、`c.s = 1`(`Ope(Member)` から)
- 反復: `for-of`・スプレッド・分割代入・`yield*` → `[Symbol.iterator]` と `next` / `return`
- 変換: `+o`、`` `${o}` ``、比較 → `[Symbol.toPrimitive]` / `valueOf` / `toString`
- `await` → `then`、`instanceof` → `[Symbol.hasInstance]`、`new.target` を通る `Reflect.construct`
- フィールドの初期化子・`static` ブロック: `Type` から `Func(field-init)` / `Func(static-block)` へ。順序と回数が言語仕様で決まるので
  `direct, via=class-eval` / `via=construct`

### 9.6 プロトタイプの書き換え

`C.prototype.m = …`、`Object.assign(C.prototype, …)`、`Object.defineProperty(C.prototype, "m", …)`、`Object.setPrototypeOf(…)` を、
その名前が見えるファイルの中で探す。

- `function F(){}; F.prototype.m = function(){}` は古い書き方のクラス。`F` が関数宣言で、`F.prototype.<名前> = 関数` の形なら、
  `Func(F)` に `prototype_class=True` を付け、`m` を `candidate, basis=class` の候補にする。クラス図には「関数によるクラス」として
  出す。
- 書き換えが見つかったクラスは `Type` に `prototype_mutated=[…]`。書き込まれた関数を候補に足す。
- どちらも `direct` にはしない。`Proxy` は追わない(§17 D3)。

## 10. 取り込み(`include` 層)

`File` → `File` / `Unresolved`。属性は `line`、`names`、`form`(`static` / `require` / `dynamic` / `reexport`)、`certainty`。

### 10.1 ES モジュール

| 入力 | グラフ |
|---|---|
| `import {a as b} from "./m.js"` | `Var(b, decl_kind=import)` → 相手の `a` の `Var` へ `ref(access=alias)`。値の写しではなく**同じ束縛**(ES §16.2.1.6.4)。相手の書き換えが見える [確認] |
| `import * as ns from "./m.js"` | `ns` は名前空間オブジェクト。`ns.a` は `a` の `Var` へ `direct`(ES §10.4.6。書き換えられない) |
| `import d from "./m.js"` | 相手の `default`。`export default 式` は `*default*` という名前の束縛 |
| `export {x as y} from "./m.js"` | 局所の束縛は作らない。`y` は相手の `x` を指す |
| `export * from "./m.js"` | `default` を除く全部。2 つの相手に同じ名前があり別の束縛なら、その名前は無い(ES §16.2.1.6.3)[確認: 名前空間に出ず、名前で import すると「conflicting star exports」] |
| 循環 | 束縛の解決は循環しても決まる。読みは TDZ に当たりうるので `maybe_tdz=True` |
| `import("./m.js")` | 文字列リテラルなら `candidate, form=dynamic`。式なら `Unresolved` |

解決できない名前(相手に export が無い)は、V8 ではリンクの段の構文エラーになる。グラフは `Unresolved(what=symbol)` にして続ける。

### 10.2 CommonJS

| 入力 | グラフ |
|---|---|
| `const m = require("./m")` | `Import(form=require)` と `include(form=require)`(J7)。`require` が包みの引数のままで、最初の引数が文字列リテラルのときだけ。関数や `if` の中は `candidate` |
| `const {a} = require("./m")` | `a` → 相手の `exports.a` の値へ `candidate`(束縛の共有ではなく、その時点の値の写し) |
| `exports.a = …`、`module.exports.a = …`、`module.exports = {a, b}` | `Export(form=cjs)`、`names=[a, b]` |
| `module.exports = class {…}` | 相手の `require(…)` の結果がそのクラス。`candidate` |
| `Object.defineProperty(exports, "c", …)`、`exports[k] = …` | 前者は名前つき、後者は `names=["*"]`(静的に分からない) |

**`Import(form=require)` と `Export(form=cjs)` を作る条件**(1 ファイルで分かる分。J3 で実装): ゴールが CommonJS で、`require` / `module` /
`exports` がその場所で包みの引数に結ばれ(同名の引数や変数で隠れていない。`with` の中と、途中の関数に strict でない直接の `eval` が
あるときも作らない)、そのファイルのどこにもその名前への代入が無い。

- 代入のうち `exports = module.exports = …`、`module.exports = exports = …`、`var exports = module.exports` は、`exports` が同じ
  オブジェクトのままなので数えない。`exports = {}` があれば、そのファイルの `exports.x = …` は外へ出ないとみなす(前後の順は見ない)。
- 対象の形: `exports.a = …`、`module.exports.a = …`、`module.exports = …`(どれも `=` だけ。`module["exports"]`、`exports["a"]` も同じ)、
  `Object.defineProperty(exports / module.exports, …)`。
- 数えない形: `exports.a ||= …`、分割代入の先(`[exports.a] = …`)、最上位の `this.a = …`、`Object.assign(exports, …)`、`new require("m")`、
  `const r = require; r("m")`、`createRequire`、`require(`…`)`(テンプレート)。
- Script と Module のゴールの `require` / `exports` は大域の名前で、ノードを作らない。

`exports` は普通のオブジェクトで、後から書き換えられる。CommonJS を通る呼び先は、相手の `module.exports` への書き込みが
1 つだけで、関数・クラスそのものでも `candidate, complete=False` にする [案]。

ES モジュールから CommonJS を `import` したときの名前は、Node が静的に調べた一覧になる。`if (0) exports.never = 1` の `never` は入り、
`exports[k] = 5` は入らない [確認]。グラフもこの一覧に合わせる。

### 10.3 モジュール解決

正解は Node の解決(ES モジュールと `require` で規則が違う)。`require` は拡張子の補い・フォルダの `index.js`・`package.json` の
`main` を試すが、ES モジュールの相対 import は試さない(Node の文書の規則。この案では動かしていない)。範囲は §17 D2。どの案でも、解決した先がプロジェクト外なら
`Unresolved(what=module)` に `external_module`(パッケージ名)と `builtin`(`node:fs` など)を付ける。

## 11. 型(`type` 層、JavaScript の分)

| 辺 | 条件 |
|---|---|
| `Type` → `Type`(`relation=inherits`) | `extends` が名前で、1 つのクラスに解決できる。確度は名前の解決と同じ |
| `Type` → `Unresolved` | `extends mixin(B)` のような式、プロジェクト外のクラス |
| `Var(attr)` は `Type` の子(`ast(role=member)`) | フィールドの宣言、メソッドの中の `this.x = …` |

JSDoc の型(`@param {Foo} x`)は使わない(§17 D1 の範囲の外)。

## 12. TypeScript の追補

§1〜§11 はそのまま当てはまる。違う点だけを書く。

### 12.1 ゴールとスコープ

- `.ts` / `.tsx` / `.d.ts` は **tsc の規則**で判定する: 最上位に `import` / `export` / `import.meta` があればモジュール、無ければ
  スクリプト(大域)。`moduleDetection`、`module`、`jsx` の設定で変わるので `tsconfig.json` を見る。今のパーサは中身から `sourceType` を
  決めている [確認]。
- Node が `.ts` を直接実行するときの判定(型を剥がして §2.3 と同じ)とは違う [確認: `import` も `export` も無い `.ts` を Node 22.24 は
  CommonJS として動かした]。グラフは tsc を取り、`File` の `goal_reason=tsc` とする。
- **スクリプトの `.ts` は全ファイルで大域のスコープを共有する**。`a.ts` の `var g1` を `b.ts` から読める [確認]。
- 値の空間と型の空間は別。同じ名前が両方にありうる。`Var` / `Type` に `space`(`value` / `type` / `namespace` の集合)を持ち、
  `Use` には `space`(どちらの空間で引いたか)を付ける。クラスと列挙は両方、インターフェースと型エイリアスは型だけ。

### 12.2 ノード

| 構文 | グラフ |
|---|---|
| `interface I { m(): void; x: number }` | `Type(category=interface)`。メンバは `Func(is_definition=False, func_kind=signature)` と `Var(role=attr)` |
| `type T = …` | `Type(category=alias)` |
| `enum E { A = 1, B }` | `Type(category=enum, const=…, declare=…)`、列挙子は `Var(role=enumerator, value=…)`(値は定数式のときだけ) |
| `namespace N { export … }` | `Type(category=namespace)` + `Block(scope_kind=namespace)`。入れ子の名前 `A.B` は 2 段 |
| `declare module "m" { … }` | `Type(category=ambient-module, name="m")` |
| `declare global { … }` | 中の宣言は大域のスコープに入る |
| ジェネリクス `<T extends A = B>` | `Block(scope_kind=type-params)` に `Type(category=type-param)`。Python の PEP 695 と同じ置き方 |
| 引数プロパティ `constructor(private x: T)` | `Var(param)` と `Var(attr)` の 2 つ。引数からプロパティへの書き込みを `dfg` で結ぶ |
| `abstract` / 本体の無い宣言 / `declare function` | `Func(is_definition=False)`。cfg は無い |
| `x as T`、`<T>x`、`x satisfies T`、`x!` | `Ope(TypeAssert, name=…)`。実行時には何もしない(cfg・dfg では透過) |
| `import type`、`import {type A}`、`export type` | `Import(type_only=True)`。実行時の取り込みではないので `include(type_only=True)` |
| `import x = require("m")`、`import a = N.b`、`export = x` | `Import(form=import-equals)`、別名の `ref(access=alias)`、`Export(form=export-equals)` |
| デコレータ | `type(relation=decorated-by)`。旧仕様(`experimentalDecorators`)と標準の別を `File` に持つ。デコレータつきのクラスの `new` は `candidate`(置き換えられうる) |

型だけの文(`interface`、`type`、`declare …`)は `no_code=True`。

### 12.3 `type` 層

| `relation` | 例 |
|---|---|
| `inherits` | `class A extends B`、`interface I extends J, K` |
| `implements`(新) | `class A implements I` |
| `annotation` / `returns` | `x: Foo`、`f(): Foo`。型の式の中の名前ごとに 1 本 |
| `alias` | `type T = Foo` |
| `constraint`(新) | `T extends A` |
| `decorated-by` | デコレータ |

型の式(条件型、写像型、`infer` など)は、`text` と、出てくる名前への辺だけを持つ。**計算はしない**。
`import type` を使っただけの型の参照も辺にする。

### 12.4 宣言の併合

`interface X` が複数、`namespace` と `class` / `function` / `enum`、大域への追加、モジュールへの追加(`declare module "./m"`)は、tsc では
1 つの記号に複数の宣言が付く。グラフは宣言ごとに `Type` / `Func` を残し(位置を失わないため)、最初の宣言を代表にして、ほかから
`type(relation=merged-with)` を張る。名前の `Use` は代表へ `ref` を張り、メンバは全宣言から探す。
2 つのスクリプトにまたがる `interface X` の併合は tsc の checker で見えた [確認: 宣言が 2 つ返る]。

### 12.5 オーバーロード

`function ov(a: string): void; function ov(a: number): void; function ov(a: any) {}` は、宣言 2 つ(`is_definition=False`)と
実装 1 つ。実行時に走るのは必ず実装なので、`ov(1)` の `call` の辺は**実装へ `direct`**、選ばれた宣言は `Call` の `signature` 属性に
持つ(選べたときだけ)。tsc の `getResolvedSignature` は宣言のほうを返す [確認]ので、比べるときは記号を介して実装へ直す。
宣言しか無いもの(`declare function`、`.d.ts`)は、その宣言へ結ぶ。

### 12.6 型を使って呼び先を決める範囲

§17 D1 の勧め(段階 2)の場合の規則:

- 受け手の型は、**書かれた注釈**(引数・変数・フィールド・戻り値)が名前(ジェネリクスの引数は無視)のとき、`new C()` の初期化、
  `this`、から決める。
- `x: C`(クラス)の `x.m()` → `C` から上へ最初の `m` と、プロジェクト内のサブクラスの上書き。`candidate, basis=annotation`。
- `x: I`(インターフェース)→ プロジェクト内で `implements I`(継承・インターフェースの継承を含む)と書いたクラスの `m`。TypeScript は構造で
  型を合わせるので、`implements` と書いていないクラスやオブジェクトも渡せる。**だから `complete=False`**。
- `x: A | B` → それぞれの候補の和。`T extends A` → `A` の候補。
- 注釈は実行時に保証されないので、どれも `direct` にしない。
- 推論した型(注釈の無い `const x = f()` の `f` の戻り値の推論、文脈から決まるアローの引数の型、条件による絞り込み)は使わない。

### 12.7 `.d.ts`

- 本体は無い。`Func(is_definition=False)`、cfg / dfg なし。`declare` の付かない最上位の宣言も周囲の宣言として扱う。
- プロジェクトの中の `a.js` と `a.d.ts`: 呼び先は `a.js` の実装を優先し、`a.d.ts` は型だけに使う。
- 標準の `lib.*.d.ts` は、既定では読まない(名前の一覧だけを同梱して `builtin` の判定に使う)[案]。

## 13. プロジェクト結合

`build_js_project(target, root=None, jobs=1, use_cache=True, cache_dir=None, tsconfig=None)`。流れは Python の `py_project.py` と同じ:
ファイルを集める → 1 つずつグラフにする → モジュールを解決する → 束縛と呼び先を結ぶ。

### 13.1 ファイルの集め方

- `tsconfig.json` があれば `files` / `include` / `exclude` / `references` に従う(正解役は tsc のファイル一覧)。無ければフォルダを
  再帰で走査し、対象の拡張子を取る。
- 飛ばす: `node_modules`、`.` で始まるフォルダ、`dist` / `build` / `out` / `coverage`、`*.min.js`。飛ばしたものは `units` に理由つきで
  残す。同じ場所に `a.ts` と生成物の `a.js` があれば `a.ts` を取り、`a.js` を理由つきで飛ばす。
- 一部のファイルが失敗しても残りで結合し、`units` に `error`(位置つき)を残す。

### 13.2 `package.json`

使う項目: `type`(§2.3)、`name` と `exports` / `imports`(自分自身の参照、`#名前`)、`main`、`types` / `typesVersions`、`workspaces`
(複数パッケージの構成。ほかのパッケージへの import をプロジェクト内として解決する)。`exports` と `typesVersions` を読む部品は、
今の `languages/typescript/options.py` に `tsconfig` の `extends` の解決用としてある [確認]。

### 13.3 `tsconfig.json`

使う項目: `extends`(既にある)、`files` / `include` / `exclude` / `references`、`baseUrl`、`paths`、`rootDirs`、`module`、`moduleResolution`、
`moduleDetection`、`allowJs`、`resolveJsonModule`、`jsx`、`experimentalDecorators`、`customConditions`。それ以外は無視する。
`paths` は実行時の解決を変えない(バンドラか実行時の道具が要る)ので、`include` の辺に `via=paths` を付ける。

### 13.4 キャッシュ

- 1 ファイル: 絶対パス、内容の SHA-256、根、**決まったゴール**、文法に効く設定(`experimentalDecorators`、`jsx`)、
  `JS_GRAPH_SCHEMA_VERSION`。ゴールは `package.json` で変わるので、内容だけでは足りない。
- プロジェクト: ファイルの集合と各ハッシュ、使った全 `package.json` / `tsconfig.json`(`extends` の先を含む)のハッシュ、
  **解決のときに「無かった」ことを確かめたパス**(後から `a.ts` が増えると `./a` の行き先が変わる)、`JS_PROJECT_VERSION`。
  最後の項目は C のキャッシュ(`recorded_absent`)と同じ考え。
- 置き場所は `javascript/`。壊れた項目・別の版は消して作り直す。`cache.py` の補助関数を使う。

## 14. 図と一覧

共通形(`schemaVersion` 1.0、`nodes` / `edges` / `warnings`、`language: "javascript"` / `"typescript"`)と `render.py` をそのまま使う。
対象の指定、20 ノードの警告、`cut`、差分は Python(§14.1)と同じ。

| kind | JavaScript / TypeScript での形 |
|---|---|
| `calltree` | `direct` 実線、`candidate` 破線、`unresolved` 点線。`via=argument` は描かない(Python と同じ)。無名のアローは `<arrow> 行番号`。箱の 1 段目は JSDoc の 1 行目。`new C()` は `C` の箱。暗黙の呼び出し(§9.5)は既定では描かない |
| `flowchart` | `if` / `switch` / `case` は判断、ループは `loop-start`、`console.*` などは `io`、`throw` は `return` の形で文字「throw」。例外の辺は種類 `exception`、暗黙の例外は `catch` に入るものだけ(`show_implicit` で全部)。`await` / `yield` を含む箱は `detail` に「中断: await」。`finally` の写しは `detail` に経路。到達しない文は `ghost` |
| `dfd` | 局所(`dfg`)、モジュールの変数・捕まえた変数(`ref`)、フィールド `C.x`。`export` された束縛は、書き込みを全ファイルから集める |
| `classgraph` | クラス、親、直接の派生、メンバ(メソッド・ゲッタ・`static`・private・フィールド)。TypeScript はインターフェース(箱の見出し `interface`)と `implements`(破線)、列挙、名前空間。解決できない親は `ghost` |

`render.py` に足すのは `implements` の線種だけの見込み [案]。C の `structgraph` は使わず、指定されたら理由を出して終了コード 1。

### 14.1 `list`(段階 J3)

`orion-parser list ファイルかフォルダ --kind 種類 [--format json|csv|tsv|markdown] [--source-type …]`。種類は `functions`、`classes`、`globals`、
`imports`、`exports`(新)、`calls`、`all`。TypeScript は `types`(インターフェース・エイリアス・列挙・名前空間)を足す(T3)。
共通の列(`name` `kind` `file` `line` `col` `type` `storage` `definition` `refs` `callers` `callees`)は C / Python と同じで、`type` と
`storage` は空。行はファイルごとに書かれた順。

| 種類 | 行 | 固有の列 |
|---|---|---|
| `functions` | 書かれた関数の全部(アロー・無名・メソッドも。フィールドの初期化子と `static` ブロックは除く)。無名は `(anonymous)`。`kind` は `method`(メソッド・ゲッタ・セッタ・コンストラクタ)か `function` | `qualname` `func_kind` `scope` `class` `params`(書かれたまま)`async` `generator` `static` `doc` |
| `classes` | クラスの宣言と式 | `qualname` `scope` `bases`(`extends` の式)`methods`(数)`fields` `doc` |
| `globals` | 最上位のスコープの `var` / `let` / `const`(ブロックの中の `var` も)。関数宣言と同名の `var`、関数・クラス・import、宣言の無い名前は除く | `decl_kind` `mutable` |
| `imports` | 取り込む名前ごとに 1 行。名前を取らない `import "m"`・`require("m")` も 1 行(`name` は空) | `statement`(= `form`)`module` `imported` `alias` `scope` `origin` `resolved_file`(J7 まで空) |
| `exports` | 外から見える名前ごとに 1 行 | `local` `statement` `module` |
| `calls` | `Call` の全部 | `caller`(囲む関数。最上位とクラスの本体は `<module>` か外の関数)`callee` `call_kind` `optional` `conditional` `resolved` `certainty`(J6 まで空) |

- `refs` は、そのファイルの中で名前が読まれる・呼ばれる回数。関数とクラスは、宣言した名前か `const f = () => …` の `f` のもので、名前の
  束縛が無いもの(メソッドなど)は空。`callers` / `callees` は呼び先の解決(J6)まで空。
- `origin` は綴りから: `relative`(`./` `../` `/`)、`builtin`(`node:` か Node 24.20.0 の組込みの名前)、`package-imports`(`#…`)、`external`。
  `module` が文字列リテラルでなければ空。
- フォルダは §13.1 のファイルを読む(`node_modules`、`.` で始まるフォルダ、`dist` / `build` / `out` / `coverage`、`*.min.js`、`.ts` の隣の `.js` を
  飛ばし、数を標準エラーに出す)。読めないファイルは `[FAIL] パス: 位置と理由` を出し、残りを一覧にして終了コード 1。
- `--lang auto` のフォルダは、C のファイルがあれば C、`.py` があれば Python、それ以外で JavaScript。C か Python に決まったときは、
  JavaScript を一覧に入れていないことを標準エラーに出す(`--lang javascript` で出せる)。

### 14.2 `analyze`、エンジン、VS Code の橋渡し(段階 J3)

`analyze` の形は Python と同じキー: `call_tree`(`functions` `calls` `function_details` `call_details`)、`data_flow`(`variables` `flows`)、`symbols`
(`functions` `classes` `variables` `imports`、新しく `exports`)。加えて `goal` と `goal_reason`。まだ無いものは空にして黙らず、`unavailable` に理由を書く:

- `call_targets`(J6): `calls` の 2 番目は書かれたままの呼び先(`<expr>` は入れない)。`call_details` の `resolved` と `certainty` は `null`。
- `flows`(J5): `flows` は空の列。`variables` は変数ごとの定義と使用の行(同じ関数に同名の変数が複数あれば `f.x#2` …)。
- フォルダは、ファイルごとの結果の後に、ほかの言語と同じ「(cross-file merged)」の項目が付く。JavaScript はファイルをまたいで結合していない(J7)
  ので、その項目の `cross_file.unavailable.javascript` に書く。

`graph`(図。J8)は「まだ対応していない」のメッセージと終了コード 1。エンジンは `document/symbols`・`workspace/list`・`workspace/analyze` に答え、`graph/build` は
`{unsupported: true}`、`resolve/*` は `unsupported-language`。橋渡しは `symbols` と `calltree` がグラフから、`flowchart` / `dfd` / `classdiagram` は
`success: false` と `unsupported: true`。

## 15. 検証

### 15.1 考え方

- 正解役は外部の実装。自分のテストだけで「できた」と言わない。
- 「全ファイル」は「正解役が受理する全ファイル」。除外は 1 件ずつ理由を出す。
- **差 0** の定義は層ごとに決める(下の表)。正解役が答えを持たないものは「差 0」に含めず、**件数と理由の一覧**を出し、別の正解役で
  確かめる。「比較不能」とだけ書いて終わらせない。
- 比較はグラフのノードと辺から取る(AST を数え直さない)。正解側の変換は Orion のコードを使わない。
- 各層の検査に変異の検査を付ける(実装をわざと壊し、検査が気づくことを確かめる。Python の `check_py_mutations.py` の方式)。

### 15.2 名前解決

道具: `tools/conformance/check_js_names.py`(正解役 1 と 3。全ファイル)、`check_js_scopes.py`(正解役 2。事例集)、
`check_js_mutations.py`(変異)。どれも固定版の Node 24.20.0・acorn 8.14.1・eslint-scope 9.1.2 で動く。事例集は
`tests/conformance/js_scope_cases/`(期待値は書かない。正解役が答える)、正解役が確かめた答えの写しが `tests/graph_js/answers.json`。
乱択の入力は `js_scope_fuzz.py`(6 つの名前を、スコープを作る構文に入れ子に置く。acorn が拒否するものは落ちる)。

**正解役 1: V8 のバイトコードと改名**(静的・全ファイル)。Python の `py_bytecode_names.py` に当たる。V8 のバイトコードは局所をレジスタ番号で
持ち、名前が出ない。そこで名前を付け替えて比べる。1 ファイルにつき次の形をコンパイルする(識別子の場所は acorn の木から取り、Orion の木は使わない)。

| 形 | 作り方 | 分かること |
|---|---|---|
| 元 | そのまま。`eval` / `with` があれば、直接の `eval` の呼び先を別の名前に、`with (o)` を `while (eval_, o)` に替える | 静的な答え(名前の行き先)だけを見る |
| 改名 | グラフの `ref` に従い、束縛ごとに一意な名前(`x` → `x$_5_`)へ、宣言と全使用を書き換える。省略形 `{a}` は `{a: a$_3_}`、`import {a}` は `{a as a$_3_}`、`export let a` は `let a$_3_` + `export {a$_3_ as a}`、`#p` は `#p$_4_` | 命令の列(名前の印を消したもの)が元と同じ = 使用が全部同じ束縛に結ばれている |
| 目印 | 使用 1 つずつに `x` → `x.u$_12_`(12 は位置)、`o.#p` → `o.w$_30_`。関数の本体の先頭に `F$_終わりの位置_;` | 目印が定数として出た使用 = V8 がコードを作った使用。出ない使用には V8 の答えが無い。`arguments` のオブジェクトを作る関数がどれか |
| 書き下し | 1 つの識別子が 2 つの束縛に関わる所(下の表)を、言語仕様の手順どおりに文で書く | 2 つの束縛を別の名前にして比べられる |
| 動的 | 改名した形で `eval` / `with` を残す | 実行時に名前で探す使用(`LdaLookup*Slot` など)が `certainty=candidate` の使用と、束縛ごとの個数まで同じ |

比べる手順:

1. 改名した形と元の命令の列が同じ。定数の番号・命令の幅(`.Wide`)・飛び先は、改名で定数の表が変わるとずれるので、番号を中身に、飛び先を
   命令の番号に直してから比べる。レジスタと文脈の番号はそのまま比べる。モジュールの変数の番号は局所名の順で決まるので、違えば出た順に付け直す。
2. **大域の読み書き(`LdaGlobal` / `StaGlobal`)に出る名前が、グラフで大域に結んだ束縛の新しい名前であること**。省けない: 既定値の中の `x` を
   本体の `x` に結ぶ誤りは、1 では一致してしまい、これで見つかる。
3. TDZ: `ThrowReferenceErrorIfHole` の束縛ごとの個数 = `maybe_tdz` の使用(V8 がコードを作ったもの)の個数(読み書き両方なら 2)。
4. 関数の名前(ES §8.4.5): V8 が付けた名前がグラフの名前にあること。`arguments` の種類: 引数とつながるもの(`CreateMappedArguments`)の数。

V8 の指定: `--print-bytecode` を実行中に入れ(`v8.setFlagsFromString`)、`vm.Script` / `vm.SourceTextModule` / `vm.compileFunction`(CommonJS)で
**実行せずに**コンパイルする。`--no-lazy`(遅延コンパイルの抑止)、`--no-flush-bytecode`、`--no-compilation-cache`、
`--no-ignition-elide-noneffectful-bytecodes`(既定では値を使わない局所の読み `a;` が消える。これを切ると答えが出る)、
`--no-ignition-elide-redundant-tdz-checks`(§6.4)、`--no-ignition-reo`。使われない内側の関数宣言はこれでもコンパイルされないので、
どの形でも宣言の直後に `f;` を足す。

V8 が答えを持たない範囲(道具が理由ごとに数える):

| 理由 | 中身 | 答える正解役 |
|---|---|---|
| `no-code` | 到達しない文 | eslint-scope |
| `special-name` | `eval`、`__proto__`(名前を替えると意味が変わる)、`arguments` のオブジェクトと同じ束縛になる `var arguments`。オブジェクトそのものへの使用は、V8 がその関数で作ったかどうかで答えが出る | eslint-scope |
| `two-bindings` | 1 つの識別子が 2 つの束縛に関わり、書き下しても入れ子でも決まらないもの | eslint-scope |
| `delete` | 局所の `delete x` はどの局所でも同じ命令 | eslint-scope |
| `export-list` | `export { x }` は命令にならない(改名した形がコンパイルできることだけ分かる) | eslint-scope |
| `rejected` | V8 が受理しないファイル | eslint-scope |

1 つの識別子が 2 つの束縛に関わる形(クラス宣言の名前の外と中、`catch(e){ var e }`、Annex B の関数、衝突で写らないブロックの関数、引数と同名の本体の
`var`)は、改名した形では同じ名前にする。V8 が決めるのは「そのどれか」までで、どちらかは次で決める: (1) 書き下した形で命令の列が同じ、
(2) だめなら**入れ子**(`v8-agrees-by-nesting`): 使用を囲む一番内側のスコープの束縛。スコープの範囲は acorn の木のノードの範囲と照合する。

書き下すもの: Annex B の関数(ブロックの関数の直後に `g_外 = g_中;`。中の名前が別に写らないよう、同名の引数か、Script の終わりの `let` で妨げ、
その分は比べる前に除く)と、引数と同名の本体の `var`(本体の先頭に `x_本体 = x_引数;`)。

届かないコード: V8 は `return` の後や `if (0)` の中の命令を作らないので、そこの使用には答えが無い。eslint-scope も既知の理由で違うときは、
同じファイルを**全部の文に届く形**(`return x` → `{if (reach_) return x}`、条件 `c` → `(reach_, c)`)に書き換えてグラフを作り直し、もう一度 V8 に聞いて、
元の使用と同じ束縛であることを確かめる(`v8-agrees-when-reached`)。

**正解役 3: `eslint-scope` 9.1.2**(静的・全ファイル、独立した第二の答え)。全部の使用・宣言・初期化の書き込みと、使用の読み書きの種別
(`isRead` / `isWrite` と `access`。`call` と `del` は読み)を比べる。private 名の `access` は acorn の木と比べる(§15.5.1)。
`optimistic: true`(大域の `var` と `with` の中も静的に結ぶ)、`ignoreEval: true` を付ける。暗黙の大域の集合も比べる(`q += 1` は読みが先に失敗するので作らない)。既知の違いは、**その違いだけがあるときの
eslint-scope の答えをグラフのスコープから計算し、それと一致したものだけ**を理由つきに数える:

| 理由 | eslint-scope の答え | 言語仕様 |
|---|---|---|
| `annexb` | ブロックの関数の `var` を作らない | ES §B.3.2 で作る(V8 も) |
| `if-function` | `if (a) function f(){}` の `f` を外側のスコープに置く | ES §B.3.3 でブロックを補う(V8 も) |
| `param-shadow` | 引数と本体の `var` を 1 つにする | 引数に式があれば別(ES §10.2.11。V8 も) |
| `arguments-in-default` | 引数の既定値の中の `arguments` を、その関数ではなく外側(外の関数か大域)に結ぶ | その関数の `arguments`(ES §10.2.11 の手順 22。V8 も) |
| `cjs-wrapper` | `require` などを大域にする | Node の包みの引数(V8 も) |
| `private` | private 名を扱わない | ES §9.2 |

この 6 つは、どれも V8 と言語仕様が一致し、eslint-scope が違う。`cjs-wrapper` には、`exports = module.exports = …` の `exports` を暗黙の大域に
数えること(`eslint-implicit:cjs-wrapper`)も入る。`arguments` は改名できない(V8 の `special-name`)ので、`if (a) function arguments(){}` のように
eslint-scope も既知の理由で違う使用は、「その理由だけがあるときの答えと一致」までしか言えない。`known-difference-only` に別に数える。

V8 が言語仕様(= グラフ)と違う所。道具は、この違いだけのときに理由つきに数える:

| 記録の名前 | V8 | 言語仕様 |
|---|---|---|
| `v8-hoists-nested-function` | 外側のブロックに同名の関数があっても、ブロックの関数を `var` に写す(§6.3) | 写さない(ES §B.3.2.1)。Test262 も |
| `v8-looks-up-parameters` | 引数が単純でなければ本体を別スコープにするので、本体の `eval` が引数を隠しうるとみなす | 引数に式が無ければ同じ環境で、隠せない(ES §10.2.11、§19.2.1.3)。動かして区別はできない |
| `v8-unchecked-const-writes` | export した `const` への書き込みは、初期化の前でも TypeError | 先に初期化を見て ReferenceError(ES §9.1.1.1.5)。グラフは `maybe_tdz` を付ける |
| `v8-looks-up-its-own-names` | `eval` / `with` のそばの `new.target` などを、`.new.target` という内部の名前で実行時に探す | 名前ではない |
| (数えない) | 単純でない引数の関数は、引数や本体に `arguments` という名前があっても、使われないオブジェクトを作る | 作らない(ES §10.2.11 の手順 17・18)。観測できない |

**正解役 2: V8 の実行時のスコープ**(Inspector の `Debugger.paused` の `scopeChain`)。事例集を実行し、`debugger` で止まった所ごとに、
スコープの種類・順・名前を比べる。走っている関数の中は全部の名前、外側の関数は「内側の関数が使う名前と `eval` が見うる名前」だけが見えるので、
`captured` / `written_by_eval` と比べる。印(§6.3・§6.5〜§6.7)は事例集の `marks/` で見る: プログラムが「起きたか」を値で答え、グラフの印(`indirect-eval`、
`aliased_by_arguments`、`written_by_eval`、`annexb` の辺、既知の名前、`param_index`)がちょうどそのときだけ付いていること。V8 は使われない `var`・関数と、名前が残らないスコープを落とす。同じ道具で次も見る: 実行時の
ReferenceError(TDZ、宣言なし)と `const` への書き込みの TypeError の位置、反復ごとの束縛(`per_iteration`)、`this` / `new.target` の値と `binds_to`。

**差 0** = 正解役 1・2・3 のどれかが答えを持つ全ての名前の使用で、束縛が一致する。どの正解役も答えを持たない名前は 0 件であること。

**結果**(`aa70299a` の版):

| | Test262(`d2596e26`) | acorn 8.14.1 の配布物 | 事例集 | 参考: `tools/conformance/node_modules` の JS |
|---|---|---|---|---|
| ファイル(比べた / acorn が拒否) | 45,975 / 4,610 | 3 / 0 | 246 / 0 | 187 / 1 |
| 名前の使用 | 650,761 | 9,057 | 475 | 44,102 |
| V8 が一致(うち入れ子で決めたもの) | 646,844(11,451) | 9,035(0) | 446(43) | 43,855(168) |
| V8 の答えなし | 3,917: `special-name` 2,447、`no-code` 1,416、`export-list` 50、`delete` 4 | 22: `export-list` | 29: `special-name` 25、`no-code` 2、`export-list` 1、`delete` 1 | 247: `export-list` |
| eslint-scope が一致 | 638,313 | 9,057 | 439 | 42,160 |
| eslint-scope の理由つきの差 | 12,448: `private` 12,138、`annexb` 147、`annexb+if-function` 80、`arguments-in-default` 43、`if-function` 40 | 0 | 36: `annexb` 16、`private` 7、`annexb+if-function` 5、`cjs-wrapper` 4、`arguments-in-default` 3、`param-shadow` 1 | 1,942: `cjs-wrapper` 1,149、`private` 793 |
| 理由の無い差 / どちらも答えの無い名前 | **0 / 0** | **0 / 0** | **0 / 0** | **0 / 0** |

- 一緒に比べたもの(Test262): eslint-scope の宣言 246,619 と初期化の書き込み 102,600、`maybe_tdz` の使用 20,180、`eval` / `with` に左右される使用 1,616、
  関数の名前 144,427、`arguments` のオブジェクト 1,331。差は全部 0。V8 が拒否したファイルは 0。グラフの整合(`validate_js_graph`)と位置の誤りも 0。
- 実行時のスコープ(正解役 2): 事例 246 のうち `debugger` で止まった 163 か所・スコープ 253 個が一致。TDZ の実行時エラー 22 件、`const` への書き込み 5 件、
  `this` / `new.target` 43 か所、ループ 8 例も一致。
- 変異 65 種を全部検出(`names` だけで分かるもの 52、`scopes` が要るもの 13)。
- 段階 J3 と検証役の指摘の直しの後(`47e62f1a`。`access` の比較、届かないコードの聞き直しを足した道具)に取り直した: Test262 45,975 本は上の表と
  全部の数が同じ(使用 650,761、V8 646,844、eslint-scope 638,313)で、`access` 638,623 件の差 0。acorn の配布物(使用 9,057)、公開プロジェクトの
  726 本(50,494)、`node_modules` の抜き取り 2,023 本(305,064)も、理由の無い差 0・答えの無い名前 0。
- 独立した検証役の値の乱択(束縛ごとに違う値を入れて実行し、読まれた・書かれた束縛をグラフの上で再生する)を新しい種(101〜103)で 15,000 本流した: 実行できて比べた 14,305 本・読み 42,104 で、グラフの誤り 0。
  分類した差は、V8 が言語仕様と違う入れ子の関数(§6.3)3 本と、`eval` / `with` の先の TDZ を V8 が「not defined」と書く 14 件。
- 乱択(`--count 60000 --seed 5 --depth 3`): acorn が受理した 15,504 本のうち 406 本は Orion の構文解析が拒否(うち 44 本は `(class arguments {})` の類で、
  V8 も拒否する = acorn の側の誤り。残りは §16.2)、比べた 15,098 本・使用 261,323 で、理由の無い差 0、答えの無い名前 3
  (最小例 `(function (arguments = x) { var arguments; { function f() {} } arguments })`。`arguments` は改名できず、引数に式がある関数に Annex B の
  関数が同居すると書き下しも一致せず、eslint-scope は引数と `var` を分けない)。
- 所要時間(4 コアに他の測定がある状態、`nice 19`、2 並列): Test262 の全件 57 分、変異 9〜19 分、事例集 1 分以内。

**TypeScript**: `checker.getSymbolAtLocation` と `getAliasedSymbol`(値と型の両方)。JavaScript にも使えるが、Annex B の外の `g` と
`with` の中の名前には答えを返さない [確認]。`.ts` の値の名前は、`tsc` が型を剥がした出力で正解役 1 も使う。

### 15.3 制御フロー

**正解役 1: V8 のバイトコード**(静的・全ファイル)。`--no-lazy --print-bytecode` の出力から、命令、ジャンプ先、例外の表
(Handler Table)、ソースの位置の表が取れる [確認]。Python の `check_py_cfg_bytecode.py` と同じく、文をラベルにして
`(A, B, 例外か)` の三つ組の集合を両側で作り、一致を求める。

Python と違い、設計が要る点:

- `finally` は写しが無く、出口の種類を番号(レジスタ)に入れて 1 つの本体を通り、最後に番号で分かれる(`SwitchOnSmiNoFeedback`)
  [確認]。番号の値を追って、グラフの写しと同じ経路に分ける。
- 「例外を起こしうる命令」の公開の表が無い(CPython にはある)。V8 のソースを見て自分で表を作り、正解役 2 で裏を取る。
- 位置の表は疎で、命令の全部に位置は付かない。位置の無い命令は前後をつなぐ(透過)。
- 表示の書式は版で変わる。固定版の Node に限る。

**正解役 2: 実行の記録**(小さな事例集、辺の被覆 100%)。Inspector の `Debugger.stepInto` で 1 停止位置ずつ進め、行と桁の遷移と関数の
戻りを取る。`try` / `finally` / `for-of` / `??` を含む関数で、期待どおりの並びが取れた [確認]。例外は `Debugger.setPauseOnExceptions`、
条件つきの式の実行の有無はブロック単位のカバレッジ(`Profiler.startPreciseCoverage`、`detailed: true`)[確認: `if` の中・`catch`・
`??` の右辺ごとの回数が出る]。

**正解役 3: ESLint の code path analysis**(静的・全ファイル、独立した第二の答え)。到達できるか、正常な辺、ループ、`finally` の合流に使う。
分かっている違い [確認]: 例外の辺は `try` の中の最初の候補からしか出さない。`if (1)` の定数を刈らない(`while (true)` は刈る)。
ジェネレータの中断を辺にしない。例外の辺の正解役にはしない。

差 0 = 全コード(関数・モジュール・フィールド・`static` ブロック)で、正解役 1 の三つ組の集合と一致。事例集では、実行で観測した遷移が
全部グラフにあり、グラフの全部の辺がどれかの実行で起きる。

**複雑度**: ESLint の `complexity` 規則の値と一致(§17 D9 で決めた差を除く)。

### 15.4 データフロー

**正解役 1: 実行の記録**。事例集のソースに、正解側の道具(acorn の木と、§15.2 で確かめた束縛)で記録の関数を埋め込む。束縛への書き込みごとに
番号を残し、読みの時点の「最後に書いた番号」が、その `Use` に入る `dfg` の定義元(関数をまたぐなら `ref` の書き込み箇所)に
含まれることを確かめる。事例集では全 `dfg` の辺が実行で起きること。埋め込んでいない元のコードと、事例の出力が同じことも確かめる。
この道具はまだ試していない [案]。

**正解役 2: 実コードの実行**。公開プロジェクトのテストを同じ方法で走らせ、説明できない読み 0。被覆は求めない(数を報告する)。

**変異の検査**: 定義を 1 つ落とす、前の状態を運ぶ辺を後の状態にする、条件つきの書き込みで前の定義を消す、など。

答えを持たない範囲: 実行されない経路。静的に全ファイルを比べる正解役は見つけていない。ESLint の `no-useless-assignment` や
TypeScript の未初期化の検査(TS2454)は一部にだけ答えるので、補助に使えるかを段階 J5 で調べる。

### 15.5 呼び出し

**正解役 1: 実行の記録**。Inspector で全停止位置に止め、呼び出しの直後の 2 段のフレームから「呼び出しの位置 → 呼ばれた関数の位置」を取る。
普通の呼び出し、`super()` / `super.m()`、ゲッタ、ジェネレータ、`[3].map(a)`、`Symbol.toPrimitive`、タグつきテンプレートで取れた
[確認]。`Promise.then` から呼ばれた関数には呼び元のフレームが無い [確認]。Python の `check_py_calls_runtime.py` と同じ 3 つを
確かめる:

- (i) 観測した呼び先が、グラフの `direct` / `candidate` の辺か、理由の合う `Unresolved` で説明できる
- (ii) `direct` の辺が実行と食い違わない(`complete=True` の候補の外が呼ばれないことも)
- (iii) 書き換えの無い関数宣言・`const` の関数を名前で呼ぶ所は `direct` になっている

**正解役 2: TypeScript の checker**(`getResolvedSignature`、静的・全ファイル)。JavaScript のファイルにも答える(関数宣言、アロー、メソッド、
オブジェクトリテラル、分割代入の先まで)[確認]。ただし tsc は型から 1 つの宣言を答えるだけで、実行時の全部の候補ではない:
`z: A | B` の `z.m()` は `A.m` だけ、インターフェース経由は宣言だけが返る [確認]。向きを決めて比べる:

- グラフが `direct`: tsc が答えるなら同じ関数であること(差 0)
- グラフが `candidate`: tsc の答えが関数の本体なら、候補に含まれること(差 0)
- グラフが `unresolved`: 差には数えない。**tsc が答えた件数と割合を報告する**(型の段階を上げる判断の材料。§17 D1)

**呼び出しの一覧**: `Call` の位置と種類が、acorn / typescript-estree の木の `CallExpression` / `NewExpression` / `ImportExpression` /
`TaggedTemplateExpression` と一致(§15.5.1 で確かめた)。

### 15.5.1 ノードの一覧(段階 J3)

道具: `check_js_graph.py`(グラフのノード)、`check_js_lists.py`(CLI の `list` と `analyze` の出力)、正解の側は `js_graph_oracle.cjs`、変異は
`check_js_mutations.py --stage j3`。事例集は `tests/conformance/js_graph_cases/`(93 例。期待値は書かない)、その答えの写しが
`tests/graph_js/graph_answers.json`(`check_js_graph.py --answers`)。乱択の入力は `js_graph_fuzz.py`(§5 の構文を互いの中に入れ子に置く。
acorn が拒否するものは落ちる)。

- 正解役は acorn 8.14.1 の木。`js_graph_oracle.cjs` は Orion のコードを使わずに、ノードを持つべき構文を §5 の規則で数え上げる: 種類、範囲、
  属性(`type` `name` `callee` `call_kind` `conditional` `names` など)、文の範囲、囲む構文とその中での役。グラフのノード(`Var` / `Unresolved` は
  §15.2、`Entry` / `Exit` は整合の検査)と **1 対 1 で、親と役まで**比べる。
- 関数の属性(`is_async` `is_generator` `strict` `simple_params` `uses_this` `uses_arguments` `has_direct_eval`)、`this` / `super` / `new.target` / `import.meta` の
  `binds_to`、`Block.depth`、全部の宣言の `bind` の辺(出どころ・`init`・`hoisted`)と `Var` の `param_index` `default` `imported` `module` `member` `is_static` `mutable` も、
  acorn の木から数え直したものと比べる。`closure` と `captured` は、確かめた `ast` 層の上で数え直す。`arguments` を宣言するファイルの
  `uses_arguments` だけは V8 に任せる(§15.2)。
- CommonJS の `require` / `exports` が包みの引数のままかは eslint-scope 9.1.2 の結び付きで決める。`doc` は typescript 5.9.3。
- `list` は、独立に数えた一覧とコマンドの出力(json)を比べ、10 本に 1 本は全種類 × 全形式を読み戻して同じ行があることを見る。`refs` は比べていない。
- 規則そのものの誤り(仕様の読み違い)は、同じ仕様から書いた 2 つの実装の一致では分からない。`conditional` の範囲は、実行の記録(§15.4、§15.5)で
  もう一度確かめる。

**結果**(`47e62f1a` の版。Node 24.20.0。差は全部 0):

| 数えたもの | Test262 | acorn の配布物 | 公開プロジェクト | `node_modules` の抜き取り |
|---|---|---|---|---|
| ファイル(比べた / acorn が拒否) | 45,975 / 4,610 | 3 / 0 | 713 / 4 | 2,023 / 0 |
| 構文(ノード)の合計 | 3,130,846 | 48,028 | 212,530 | 1,156,550 |
| `Call` | 347,074 | 3,534 | 33,594 | 80,761 |
| 式文・宣言子(`stmt_range`) | 413,982 | 4,459 | 26,173 | 74,944 |
| `Sel` / `Loop` / `Jump` / `Label` / `Stmt` | 27,690 / 6,554 / 62,864 / 161 / 4,596 | 1,878 / 170 / 1,209 / 2 / 4 | 2,938 / 376 / 2,599 / 4 / 174 | 27,915 / 3,441 / 27,274 / 25 / 1,192 |
| `Import` / `Export` | 693 / 315 | 0 / 1 | 1,460 / 757 | 4,656 / 5,842 |
| `Func` / `Type` | 94,397 / 9,628 | 706 / 0 | 7,809 / 22 | 21,816 / 454 |
| `Num` / `Str` | 418,798 / 261,390 | 4,861 / 1,472 | 13,808 / 22,527 | 86,238 / 90,274 |
| `Ope` / `Block` / `Use` | 1,075,008 / 124,942 / 650,761 | 22,442 / 2,689 / 9,057 | 65,794 / 9,871 / 50,084 | 453,465 / 46,110 / 305,064 |
| 宣言(`bind` の辺) | 341,491 | 2,380 | 15,496 | 77,261 |
| ノード / 辺(`Var` などを含む) | 4,026,164 / 4,975,158 | 52,571 / 64,005 | 257,433 / 322,306 | 1,318,653 / 1,698,955 |

- 公開プロジェクトは Node の読み方(CommonJS 489 本、Module 224 本)で読む。acorn が拒否する 4 本は、import の属性(`assert {type: "json"}`。ES2024 の外)を使う 1 本と、
  `"type": "commonjs"` の下で `import` を使う(ほかの道具で変換して動かす)3 本。
- `doc` が typescript と違うのは §5.1 に書いた 3 つの形だけ。
- 一覧(`check_js_lists.py`): Test262 の 20 本に 1 本(2,530 本中、acorn が受理する 2,301 本・25,927 行)、公開プロジェクト 713 本・45,572 行、acorn の配布物 3 本・
  4,379 行、事例集で差 0。acorn が拒否するファイルは `list` も `analyze` も終了コード 1。
- 変異: J2 の 76 種と J3 の 99 種を全部検出(`names` 56、`scopes` 20、`graph` 89、`lists` 10)。
- 乱択(`js_graph_fuzz.py --count 12000 --seed 1 --depth 3`): 比べた 3,314 本で差 0。ほかに 25 本は、今の構文解析が拒否する既知の形(§16.2)。

### 15.6 取り込み・プロジェクト

| 何を | 正解役 |
|---|---|
| ゴールの判定 | 固定版の Node で実際に読み込む。`package.json` の形 × 拡張子 × 中身の組み合わせ |
| `import` / `export` の一覧 | `vm.SourceTextModule` の `moduleRequests` と、名前空間の名前 [確認: 取れる] |
| 束縛の行き先(再 export、`*`、循環) | 名前空間の値と、相手のモジュールの値の同一性 |
| モジュールの解決(JavaScript) | `import.meta.resolve`、`require.resolve` |
| モジュールの解決(TypeScript) | `ts.resolveModuleName`、`ts.parseJsonConfigFileContent` のファイル一覧 |
| CommonJS の名前 | ES モジュールから読んだときの名前空間の名前 [確認: 取れる] |

差 0 = 全 import の行き先のファイルと束縛が一致。

### 15.7 型(TypeScript)

| 何を | 正解役 |
|---|---|
| 型の空間の名前の解決 | `getSymbolAtLocation`(全 `Identifier`) |
| 継承と `implements` | `getSymbolAtLocation` を `extends` / `implements` の式に |
| 宣言の併合 | `symbol.declarations` の集合 |
| 列挙子の値 | `getConstantValue` |
| オーバーロードの選択 | `getResolvedSignature`。`signature` を付けた所だけ比べ、付けなかった件数を報告 |

### 15.8 構文エラーの位置

`check_py_rejections.py` の形を移す: 正しいファイルのトークンを 1 つ消す・重ねる・入れ替える変異(固定の種)と、Test262 の
`negative: {phase: parse}`、自作の不正な入力。比べるのは受理 / 拒否と、最初の誤りの位置。TypeScript は tsc の `parseDiagnostics` の最初の位置。

### 15.9 コーパス

| コーパス | 数 | 使う層 | 備考 |
|---|---|---|---|
| Test262(固定コミット `d2596e26…`) | 45,975 ファイル [文書: 全ノード照合] | 名前、cfg、呼び出し(実行できる) | 小さく、変わった形が多い。実行には補助ファイル(harness)が要る |
| acorn 8.14.1 の配布物 | 3 ファイル [文書] | 全層 | |
| TypeScript `tests/cases/conformance` / `compiler` | 6,357 / 7,690 [文書] | 名前、型、解決 | 型の誤りを含むファイルが多い。構文の誤りが無いものだけ |
| TypeScript 5.9.3 の `src/compiler` | 77 [文書] | 全層(TypeScript) | 大きい実コード |
| `lib.*.d.ts` と API の宣言 | 101 [文書] | 型の空間、併合 | |
| 公開プロジェクト(固定版。`tools/conformance/js_corpus.json`、`setup.sh jscorpus`) | 10 本・ソース 1,951 ファイル: express 4.21.2、stylus 0.59.0、commander 14.0.0、d3-array 3.2.4、yaml 2.8.1、zustand 5.0.6、zod 4.1.0、vscode-languageserver-node(jsonrpc 8.2.0)、preact 10.26.9、hono 4.9.0 | 全ノード照合、呼び出し、データフロー、取り込み | テストを Node で実行するのは前の 6 本。CommonJS 特有の構文(最上位の `return` など)を使うファイルは無い |
| 自作の事例集 | 層ごとに作る | 実行の記録 | Python は 17 モジュール 235 関数 |

文書にある node_modules の標本(2,995 本ほか)とアプリ(1,072 本、473 本)は出所の記録が無く、再現できない
(`docs/handoff/2026-12-24-six-languages-survey.md` §3)。基準に使わない。

### 15.10 まとめ

| 層 | 主の正解役 | 第二の正解役 | 正解役が答えを持たない範囲と扱い |
|---|---|---|---|
| 名前解決 | V8 バイトコード + 改名 | `eslint-scope`、Inspector の `scopeChain`、tsc | V8 が消すコード → `eslint-scope`。Annex B・`catch` の `var`・`eval`・`with` → 実行時のスコープ |
| 制御フロー | V8 バイトコード | 1 停止位置ずつの実行、ESLint | 例外を起こしうる命令 → 自分の表 + 実行で裏取り |
| データフロー | 実行の記録 | 変異の検査 | 実行されない経路。静的に全ファイルを比べる正解役は無い |
| 呼び出し | 実行の記録 | tsc の `getResolvedSignature` | 候補が全部そろっているか(`complete`)→ `False` と言う。`True` の所だけ実行で反証を探す |
| 取り込み | Node、tsc の解決 | — | 式で作る指定子 → `Unresolved` |
| 型 | tsc の checker | — | 計算した型 → 作らない |

## 16. 確かめたことと、確かめていないこと

### 16.1 この案を書くときに動かした条件

- Node **22.24.0**(固定版は 24.20.0)、TypeScript **6.0.2**(固定版は 5.9.3)、acorn **8.18.0**(固定版は 8.14.1、
  `ecmaVersion: 2024` を指定)、ESLint 10.1.0、eslint-scope 9.1.2。固定版は手元に無かった。
- どれも数行の自作の入力で、**道具が答えを出せるかと、答えの形を見ただけ**。コーパスでは 1 本も流していない。
- Orion 側は `105930b9` の `parse --json` / `graph` / `list` / `analyze`。

§2.2 と §2.3 は、段階 J1 で固定版の Node 24.20.0 に聞き直して書き直した(`tools/conformance/check_js_module_kind.py`)。
独立した検証(`docs/handoff/2026-12-24-checker-j1-report.md`)の後の手直し(J1b)で確かめた範囲:

| 検査(種は固定) | 例 | 差 |
|---|---|---|
| `kinds`(拡張子・場所・`package.json`・中身) | 647 | 0 |
| `forms`(CommonJS の形、木も) | 198(受理 130) | 0 |
| `pairs`(中身 2 つの連結 `⏎;` と `⏎`、最上位の `await` の位置 × 被演算子)、種 3 つ | 5,679 × 3 | 0 |
| `detect`(V8 の最初の誤りの種類、読み方、受理した木) | 5,000 × 2 | 0(別に ES2024 の外 3) |
| V8 の最初の誤りの種類だけ(Test262・acorn・公開プロジェクトの正規表現 4,583 個 × 8 か所、乱数の 2 組) | 112,910 | 0 |
| `packages`(壊れた `package.json`) | 1,958 + 1,971 | 0 |
| 同じ生成器を `node ファイル` で実行 | 1,500 | 0 |
| `lines`(行の終わりと次の行の語、木も) | 5,000 × 2 | 1(上の `a ? b : () => {}⏎? 1 : 2`) |

### 16.2 確かめていないこと

- 固定版での同じ結果。特に §2.3 の判定、§7.2 の定数の畳み込み、§15.3 のバイトコードの書式。
- 例外を起こしうる命令の表(§7.3、§15.3)。(TDZ の検査を省く条件と、改名の検査の範囲は J2 で確かめた。§6.4、§15.2)
- 記録の埋め込み(§15.4)。Inspector で全位置に止める方法の、実コードでの速さ。
- 固定版の Node が受理する、ES2024 の外の構文の一覧。
- ESLint は固定版が決まっていない(`eslint-scope` は 9.1.2 に固定した)。`tools/conformance/package.json` に足して固定する必要がある。
- `indirect-eval` の印は綴りで決めている(§6.7)。見つけない形の一覧は §6.7 に書いた。
- 関数が深く入れ子になると、修飾名が段数に比例して長くなり、ID の文字数の合計は段数の 2 乗になる(`function f(){` を 1,000 段で 6,004 ノード・3,300 万文字、2,000 段で 12,004 ノード・1 億 3,200 万文字)。
  ID の形を変える案は決めていない。
- `list` の `refs` の数(束縛は §15.2 で確かめたが、数え方を別の正解役と比べていない)。
- 正解役が受理するのに今の構文解析が拒否する形(J2 の乱択で見つけた。Test262 には無い): `if (a) function g(){ 'use strict' }`、
  `{ function f(){} function f(){ 'use strict' } }`、`for (const a in f) { class b { static { var a } } }`。`languages/javascript/` で直す。
- CommonJS の最上位の `return` / `new.target` があるファイルは、自作の事例でだけ確かめた(固定した公開プロジェクトに 1 本も無い)。

### 16.3 共通スキーマで足りない所

| 足りないもの | 影響 |
|---|---|
| `ref` / `include` の辺に確度の属性が無い(`certainty` は `call` だけ) | `eval` / `with` / CommonJS を表せない。JavaScript 側の追加で済み、C / Python の出力は変えない |
| `Export` に当たるノードが無い | 新しい種類 |
| `type` の `relation` に `implements`・`constraint`・`merged-with` が無い | `js_model.py` に足す |
| `Unresolved` の根拠・候補の根拠を表す決まった属性が無い(C は `evidence`、Python は `reason`) | `basis` / `complete` を JavaScript で足す |
| CLI とエンジンの分岐が「C か Python」 | 共通の土台の作業(先に終わっていること) |
| `list` に `exports` / `types` の種類が無い | 一覧の追加 |

## 17. 決めていないこと

作業量は相対の目安(小・中・大)で、測ったものではない。

| # | 決めること | 選択肢 | 作業量と効果 | 勧め |
|---|---|---|---|---|
| D1 | 型をどこまで使って呼び先を決めるか | (1) 使わない(`this`・`new` だけ)/ (2) 書かれた注釈まで(§12.6)/ (3) 式の型の推論 / (4) `tsc` を呼んで答えをもらう | (1) 小、メソッド呼び出しの多くが未解決 / (2) 中、Python と同じ深さ / (3) 大、tsc の再実装に近づく / (4) 小だが、外部のプログラムが要り、正解役と答えの出どころが同じになって検証にならない | **(2)**。§15.5 の「tsc が答えたのに未解決」の割合を測ってから (3) の一部を足すか決める |
| D2 | モジュール解決の範囲 | (1) 相対だけ / (2) + `package.json` の自己参照・`imports`・`workspaces`、`tsconfig` の `paths` / `baseUrl` / (3) + `node_modules` の中のファイルまで行き先を決める(中身は解析しない)/ (4) 中身も解析 | (1) 小 / (2) 中 / (3) 中、`exports` の条件が要る / (4) 大、グラフが巨大になる | **(3)**。中身の解析は `--include-external` の指定があるときだけ |
| D3 | 動的な機能(`eval`、`with`、`Proxy`、プロトタイプの書き換え) | (1) 見つけたら確度を落とす / (2) + 静的に読める形は追う(`F.prototype.m = 関数`)/ (3) + 文字列リテラルの `eval` の中身も解析 | (1) 小 / (2) 中、古い書き方の実コードに効く / (3) 中、実コードにはまれ | **(2)**。`Proxy` は追わず、例外と未解決の理由にも特別扱いしない |
| D4 | JSX | (1) `.tsx` だけ / (2) + `.jsx` を TSX の文法で読み、正解役は typescript-estree / (3) + `.js` の中の JSX | (1) 0 / (2) 小〜中、型の構文を `.jsx` で拒否する必要がある / (3) 小、Node が拒否するファイルを受理することになる | **(2)**。`.js` の中の JSX は `--jsx` の指定があるときだけ。`<Foo/>` は `Foo` への `candidate, via=jsx`(React が後で呼ぶため)、`<div>` は辺なし |
| D5 | 実コードのコーパス | (A) Test262 + TypeScript + acorn だけ / (B) + 公開プロジェクトを数本固定 | (A) 小、取り込みと呼び出しの実例が足りない / (B) 中 | **(B)**。選ぶ条件: 許諾が明確、依存が少ない、テストが Node だけで動く、CommonJS・ES モジュール・TypeScript・古いプロトタイプの書き方を 1 本ずつ以上。候補(版と中身は未確認): `semver`、`express`、`commander`、`lodash`、`preact`、`zod` |
| D6 | ES2024 の外の構文 | (1) 拒否のまま / (2) import attributes だけ足す / (3) ES2025 以降へ上げる | (1) 0 / (2) 小、JSON の import に効く / (3) 中、Test262 と全ノード照合の基準を全部取り直す | **(1) で始め、(2) を段階 J10 で**。版を上げるのは別の決定にする |
| D7 | `direct` の意味 | (1) 言語仕様が保証するものだけ(§5.3)/ (2) 「書き換えが見つからなければ」クラスのメソッドも `direct` | (1) 図の破線が増える / (2) 見やすいが、外からの書き換えで誤りになりうる | **(1)**。見やすさは図の側で補う(候補が 1 つだけの `basis=class` は、破線のまま濃く描くなど) |
| D8 | 構文エラーの位置の正解役(JavaScript) | (1) acorn / (2) V8 / (3) 両方が一致した所だけ | (1) 中、早期エラーの検査の順を構文解析と合わせる / (2) 中〜大、版の外の構文で使えない / (3) 中、差の一覧が残る | **(1)**。V8 との一致率は参考に報告する |
| D9 | `complexity` の数え方 | (1) ESLint と同じ(既定値も数える)/ (2) C / Python に寄せ、既定値を数えない | どちらも小 | **(2)**。同じ図で言語を比べられる。ESLint との比較では既定値の数を引く |
| D10 | 式の中の分岐を図に出すか | (1) 出さない(C / Python と同じ)/ (2) `?:`・`&&`・`??` の右辺に呼び出しがある文だけ分ける | (1) 0 / (2) 中、JavaScript は式の中の分岐が多い | **(1)**。`detail` に「条件つき: f()」と書く |
| D11 | `.ts` のゴールの判定 | (1) tsc / (2) Node(型を剥がして実行) | どちらも小 | **(1)**(§12.1) |

D1・D2・D5 はユーザの判断、ほかは司令塔の判断でよいと見る。

## 18. 段階の切り方

1 つの段階 = 仕様の確定(この文書の該当する節を直す)+ 実装 + 検査 + 独立した検証役の監査。前の段階の検査を流し直してから次へ進む。
前提: 正解役の固定版がそろっている(`npm ci`)。共通の土台(言語の登録表)は J3 の図・一覧の接続までに要る。

| 段階 | 中身 | 受け入れ基準 |
|---|---|---|
| **J1** | ゴールの判定(§2.3)、CommonJS のゴール(最上位の `return`、`new.target`)、`--source-type` | 判定の組み合わせ表(拡張子 × `type` × 中身 × `node_modules` の境界)で固定版の Node と差 0。既存の照合(Test262 の受理 43,654 件、Annex B 888 件、全ノード照合)の結果が変わらない |
| **J2** | 名前解決(§5、§6)。`File` / `Func` / `Type` / `Var` / `Use` / `Block` と `ast`・`ref` 層だけ | 改名の検査と `eslint-scope` で、Test262 の受理する全ファイルと acorn の配布物が、理由の無い差 0・答えの無い名前 0。§6.2・§6.3 の事例が実行時のスコープと一致。変異を全部検出。C / Python のテストが不変 |
| **J3** | 残りのノード(式・呼び出し・import)、`list`、`analyze` の接続、位置と ID の検査 | `Call`・文・import の一覧が acorn の木と全ファイル差 0。`validate_graph` に当たる検査を全ファイルが通る。`analyze` が空の成功を返さない |
| **J4** | 制御フロー(§7) | 三つ組が V8 のバイトコードと全コードで差 0。事例集で説明できない遷移 0・辺の被覆 100%。ESLint との差は理由つきだけ。`complexity` が一致 |
| **J5** | データフロー(§8) | 事例集で説明できない読み 0・`dfg` の辺の被覆 100%。変異を全部検出 |
| **J6** | 1 ファイルの中の呼び出し(§9) | (i)(ii)(iii) の失敗 0(事例集と、Test262 のうち実行できるもの)。tsc との比較で `direct` / `candidate` の差 0、未解決の割合を報告 |
| **J7** | 取り込みとプロジェクト結合(§10、§13)、キャッシュ | 解決した行き先が Node と差 0(事例のプロジェクトと公開プロジェクト)。1 ファイルの変更・追加・削除で、作り直した結果と、最初から作った結果が同じ |
| **J8** | 図(§14)、エンジンの接続 | 4 種類 × 4 形式が事例の全部で作れ、実務規約(C §8.1)の検査を通る。C / Python の図が不変 |
| **J9** | 実コード: 公開プロジェクト(D5)で全層の検査とテストの実行の記録 | 説明できない呼び出し・読み 0、`direct` の食い違い 0。時間とメモリの実測 |
| **T1** | TypeScript のゴール、値の名前解決、型の空間、併合(§12.1〜§12.4) | `getSymbolAtLocation` と、conformance 6,357・compiler 7,690・src/compiler 77・宣言 101 で差 0(理由つきの除外は 1 件ずつ) |
| **T2** | `type` 層、オーバーロード、`tsconfig` と解決(§12.3、§12.5、§13.3) | `resolveModuleName`・ファイル一覧・継承・列挙子の値で差 0 |
| **T3** | 注釈を使った呼び先(§12.6)、図と一覧 | tsc との比較で差 0、未解決の割合の報告。`src/compiler` の実行の記録で (i)(ii) の失敗 0 |
| **J10** | `.jsx`、import attributes(D4、D6) | typescript-estree の木と差 0。既存の照合が不変 |
| **J11** | 構文エラーの位置(§2.5、§15.8)、寛容モード | 変異と Test262 の拒否例で、最初の誤りの位置が正解役と差 0。寛容モードは壊れていない部分のグラフが、その部分だけのファイルと同じ |

順番の理由: 名前解決は、ほかの全部の層の土台になる。制御フローは名前解決(TDZ、確定した局所)を使い、データフローは両方を使う。
T1 は J2 の後ならいつでも始められ、JavaScript の J4〜J6 と並行できる。J11 の「位置」は J1 の後ならいつでも始められる
(完成の基準に入っているので、最後に残さないほうがよい)。
