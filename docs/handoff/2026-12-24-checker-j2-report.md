# Checker J2 の報告(原文。2026-12-24、クラウド)

対象は `cloud/six-langs` の `d76e067a`(JavaScript の段階 J2: 名前解決を取り込んだ直後)。
検証役は司令塔・Maker と別のコンテキストの Checker(opus)で、固定した detached worktree を使いました。
以下は Checker J2 の最終報告をそのまま載せたものです(見出しの段だけ 1 つ下げています)。
生成物は別ブランチ `cloud/material-ckj2`(`ckj2.tar.gz`)にあります。報告の中のパスは検証時のものです。

---

## Checker 報告: JavaScript の名前解決(段階 J2、`d76e067a`)

### 1. 判定: **FAIL**

- **「名前の使用 → 束縛」の行き先そのものに誤りは見つからなかった。** 実行して観測した乱択は 30,064 本で、読み 88,468・書き 28,174。実コードは 2,749 本で、使用は約 35.5 万。
- FAIL の理由は、仕様 §6 が規則として書いている属性と辺が、規則どおりになっていない入力があること。4 件とも実行で確かめた。「残る差」「確かめていないこと」には書かれていない。
  1. **CommonJS の包みの 5 つの名前と同名のブロックの関数**に、張ってはいけない `annexb` の辺を張る(§6.3)。
  2. **`(0, eval)(…)` や `const e = eval` で `indirect-eval` の印が付かない**(§6.7)。仕様が例に挙げている形そのもの。
  3. **直接の `eval` のある関数の `arguments` に `written_by_eval` が付かない**(§6.7)。確度は `direct` のまま、値は eval で変わる。
  4. **分割代入の左辺の private 名**(`[this.#p] = [5]`)が `write` でなく `read` になる(§6.1)。
- 4 件とも Maker の `check_js_names.py` にその入力を直接渡しても、報告されない(検査の穴でもある)。
- 判断に迷ったもの: `var arguments` があると `aliased_by_arguments` が付かない件(差 5)。§6.5 に反するが「使う関数にだけ作る」の書き方に解釈の余地がある。1〜4 だけで FAIL なので判定には使っていない。
- Maker の数値に、悪い方への食い違いは無い。

### 2. Part 1: 再実測

| 項目 | Maker の主張 | 実測 | 差 |
|---|---|---|---|
| `tests/graph_js` | — | 262 passed | なし |
| `check_js_scopes.py` | 246 例、停止 163、スコープ 253、TDZ 22、const 5、this 43、ループ 8 | 同じ。failed=0 | なし |
| 変異 65 種 | 全部検出 | 65 / 65(390 秒) | なし |
| acorn の配布物 | 3 本、使用 9,057、差 0 | 同じ | なし |
| 事例集(names) | 246 例、475、差 0 | 同じ | なし |
| Test262 | 45,975 本、使用 650,761、差 0 / 答えなし 0 | 無作為 6,500 件(seed 20261224): 比べた 5,896、拒否 604、使用 83,848、**差 0 / 答えなし 0** | なし |
| 1 ファイルあたりの使用 | 14.15 | 14.22 | 合う |
| 入れ子で決めた割合 | 1.76 % | 1.83 %(1,535 件) | 合う |
| V8 の答えなし | 0.60 % | 0.52 %(special-name 324、no-code 106、export-list 4) | 合う |

Test262 の全件は流していない(指示どおり)。

#### `v8-agrees-by-nesting` の独立の判定
抜き取りの中のこの分類、**1,535 件すべて**を判定した。

- **クラスの内と外の名前 1,527 件**: 使用 1 つを `(C = 0)` に置き換え、V8 が `ThrowConstAssignError` を出すかを見た。内側の名前は書き換えられないので、出れば内側。結果は **1,527 / 1,527 が一致**(外 1,449、内 78)、答えなし 0。
- **残り 8 件**(関数と引数 6、関数と `let` 2): eslint-scope と一致。ソースも読んで正しいと確かめた。

「一番内側のスコープ」という決め方は、抜き取りの範囲で正しい。

#### 検査の検査(わざと間違えたグラフ 47 種)
Maker の事例集・`scopes`・`tests/graph_js` に流した。**33 種を検出、14 種を見逃し。**

- **検出した主なもの**: クロージャを 1 段外へ、`catch` の引数と `var`、クラス名の内外、関数式の名前、`for` の `let`、`switch`、import、`arguments`、ブロックの関数、既定値の中の引数、`export` 一覧、TDZ 5 種、`eval` / `with` をまたぐクロージャ、引数の中の `this`、`global_object`。
- **`tests` だけが検出**(外部の正解役は見ていない)4 種: `annexb` の辺、`has_direct_eval`、`builtin`、`indirect-eval`。
- **見逃し 14 種**は次の表。

| 見逃した誤り | 実際のグラフにあるか |
|---|---|
| 既定値の直接の使用を本体の束縛に結ぶ | 無い。事例集に該当する入力が無いだけで、`(function(a = x){ var x })()` を足すと検出する |
| `super` の `binds_to` | 無い(値の乱択 2,718 件と acorn の木で確認) |
| `import.meta` の `binds_to` | 無い(acorn の木で確認)。使用を含む関数が無く、事例を足しても検出しない |
| `closure`、`uses_this`、`is_async` / `is_generator` | 無い(acorn の木から計算し直して差 0) |
| `imported` | 無い(1,295 件で確認) |
| 複合代入の辺の `access` | 事例の範囲では無い。ただし private の分割代入で `access` の誤りがある(差 4) |
| `param_index` | `(a, a)` で 0(差 7) |
| `bind` の `init` / `hoisted`、`uses_arguments`、`member` / `is_static`、`depth` | **網羅的には確かめていない** |

### 3. Part 2: 新しい攻撃

| 攻めた所 | 例の数 | 正解役 | 結果 |
|---|---|---|---|
| **値の乱択**(引数、分割代入、クラス、`catch`、`for`、`switch`、Annex B、TDZ、`this` / `super` / `new.target`、`eval`、`with`。Script / Module / CommonJS) | 30,064 本 | 実行。束縛ごとに違う値を入れ、読み書き・例外・`this` を記録してグラフ上で再生 | 食い違い 26 本。**グラフの誤り 15**(差 1 が 13、差 3 が 2)、V8 が仕様と違う入れ子の関数 6、V8 の文面だけの違い 3、私の道具の限界 2 |
| └ TDZ の付け漏れ | 実行時エラー 16,482 件 | 実行 | **付け漏れ 0** |
| └ TDZ の付けすぎ | 24,323 本 | 実行 | 印があって読めた: 別の関数 5,545、`switch` 351、同じ関数の中 9。§6.4 の規則 1〜3 のとおりで違反ではない |
| └ `this` / `new.target` / `super` | 14,622 / 4,243 / 2,718 | 実行した値の同一性 | 差 0 |
| └ `const` への書き込み | 2,471 | TypeError | 差 0 |
| **eval の範囲**(置き場所 14 × 宣言 × 読み方 × strict) | 3,584(実行 3,520) | 実行 | 落とし漏れ 0、落としすぎ 0 |
| **手書き**(9 分野) | 146 例・主張 185 | 実行 | 15 主張が不一致 → §4 |
| **import / export** | 600 モジュール | 別モジュールから値を観測 | `export` 一覧 1,875、import 1,295、差 0 |
| **値の乱択を Maker の道具へ** | 4,911 本、使用 404,367 | V8 と eslint-scope | 行き先の差 0。道具の誤報 117、答えなし 156 → §5 |
| **関数の属性** | 3,410 本、関数 16,619、`this` など 22,084、`ref` の辺 63,070 | acorn の木から計算 | 差 0(`strict`、`simple_params`、`uses_this`、`has_direct_eval`、`closure`、`captured`、`binds_to` ほか) |
| **実コード: 公開 10 本** | 726 本、使用 50,468 | V8 と eslint-scope | グラフの差 0、答えなし 0、作れない 1 |
| **実コード: `node_modules`** | 2,023 本、使用 305,052 | 同上 | グラフの差 0、答えなし 0、作れない 1 |
| **位置**(BOM、CRLF、U+2028、絵文字) | 427 本、5,202 か所 | acorn の `loc` | 差 0 |
| **決まった出力** | 242 本 + 246 例を別のハッシュ種で 2 回 | — | 同じ |
| **深い入れ子** | 関数 2,000 段、ブロック 5,000 段、連結 20,000 ほか | — | 全部作れて `validate` の問題 0 |
| **大きいファイル** | `typescript.js` 9.07 MB / `_tsc.js` 6.17 MB | — | 解析 208 秒 + グラフ 54 秒、3.5 GB / 119 秒 + 28 秒、2.3 GB。問題 0 |

- 公開プロジェクトの JS は 822 本。除いた 96 本は、acorn が今の読み方で拒否するもの(主に `.js` の中の JSX)。
- 読み方の判定は、対象のコミットの `file_goal`(拡張子と `package.json`)に、acorn による検出を合わせた。`auto` のパイプラインそのものは全ファイルでは通していない。

### 4. 差の一覧

#### FAIL の条件に当たるもの

**差 1. CommonJS の包みの名前と Annex B(§6.3「引数名と衝突しないときだけ」、ES §B.3.2.1)**
```js
{ function require(){return 1} }  require   // commonjs
```
- 正解役: `node x.cjs` で `require` は Node の `require` のまま(`require.name` が `require`)。`{ function __dirname(){} }` の後も `typeof __dirname` は `string`。
- グラフ: ブロックの `require` → `Var(cjs-wrapper)` へ `ref(access=annexb, direct)` を張る。`if (1) function exports(){}` も同じ。
- 原因: `annexb_conflict` の種類の一覧に `D_WRAPPER` が無い(`js_builder.py:884`)。使用の行き先は正しいが、この辺を使う dfg が間違う。

**差 2. 間接の `eval` の印(§6.7)**
```js
(0, eval)('var iv = 1'); typeof iv          // 実行: number
const e = eval; e('var iv = 1')             // 実行: 大域に iv ができる
```
- グラフ: `File.dynamic_scope` に `indirect-eval` が無い。付くのは `eval?.()`、`new eval`、`Function()` だけ(`on_call`)。
- テスト `test_eval_marks` は `(0, eval)(s); eval?.(s)` を 1 つの入力で見ているので、後ろの形だけで通る。

**差 3. `arguments` の `written_by_eval`(§6.7「見えている全束縛」)**
```js
function f(){ eval('arguments = 5'); return arguments }  f()   // 実行: 5
```
- グラフ: `Var(arguments)` に印が無く、使用は `direct`。CommonJS の最上位も同じ。
- 原因: `mark_evals` が、`arguments` の `Var` を作る `resolve_uses` より前に走る。

**差 4. 分割代入の左辺の private 名(§6.1 の `access`)**
```js
class A { #p = 0; m(){ [this.#p] = [5]; return this.#p } }  new A().m()   // 実行: 5
```
- グラフ: 左辺の `Use(#p)` が `access=read`。`({k: this.#p} = …)`、`= 既定値` つき、`[...this.#p]` も同じ。`for (this.#p of …)` と `this.#p = 1` は正しく `write`。
- 原因: `bind_pattern` がメンバ式を既定の `read` で積む。

#### 規則との差だが、判定には使っていないもの

**差 5. `var arguments` と引数の別名(§6.5)**
- `(function(a){ var arguments; arguments[0] = 9; return a })(1)` は実行すると 9。グラフは `a` に `aliased_by_arguments` を付けない。
- CommonJS の最上位の `arguments[0] = 5; exports`(実行結果 5)にも印が無い。

**差 6. 大域オブジェクトが継承する名前(§6.6)**
- `hasOwnProperty`、`valueOf`、`isPrototypeOf`、`propertyIsEnumerable`、`toLocaleString`、`constructor`、`__proto__` ほか(計 11)が「宣言が見つからない」になる。
- 実行すると `Object.prototype` から見つかり、例外にならない。§6.6 は「例外の辺」を張ると書いているので、J3 で誤った辺になる。
- 実コードに裸の `hasOwnProperty` の使用が 55 か所(正規表現で数えた)。`toString` だけは `dom` 扱い。

**差 7. 重複した引数** `(function(a, a){ return a })(1, 2)` は 2。グラフの `param_index` は 0(値は 2 番目の引数)。仕様に記載なし。

#### 仕様に書いてあるもの
- **最上位の `return` / `new.target` のある CommonJS はグラフが作れない**(§16.2)。J1 は取り込み済みだが、`parse_js` は今も Script として読む。実コードで 2 本が例外(`vscode-languageserver-node/build/bin/all.js`、`@babel/plugin-proposal-private-property-in-object/lib/index.js`)。J1 の木を `tree=` で渡すと、試した形は作れて問題 0。
- 同じ理由で、Node が拒否する `const module = 1` や `let exports` を CommonJS として受理する。
- V8 と仕様が違う `{ function g(){return 1} { function g(){return 2} } } g()` は、**グラフ(= 言語仕様)が正しい**。Test262 の `block-decl-nested-blocks-with-fun-decl.js` が 1 を期待する。
- `(function({a, b = a}){ … })` の `a` に `maybe_tdz` が付く。実際は必ず読めるが、§6.4 の 3 と同じ種類の付けすぎ。

### 5. 仕様と実態の食い違い、検査の穴

**見逃す形**
- eslint-scope は読み書きの種別を返すが、`check_js_names.py` は `access` を比べていない。差 4 が見つからない理由。
- 差 1〜4 に当たる事例が無い。

**道具の誤報(グラフは正しいのに「理由の無い差」になる)**
- CommonJS の `exports = module.exports = …`: eslint-scope の暗黙の大域に包みの名前が入ることを見込んでいない。実コードで 10 本。
- `#!` で始まる CommonJS の最上位の `arguments`(`esvalidate.js`)。目印を入れないため。
- `with` / `eval` のそばの `new.target`: V8 の内部の `.new.target` の探索を差に数える(乱択で 49 本)。
- `if (1) function exports(){}` で eslint-scope の 2 つの癖が重なる形。

**答えの無い名前**: 値の乱択で 156 件 / 404,367(82 本)。ほとんどは、到達しないコードにあり、eslint-scope も既知の理由で違うもの。Maker の主張「0」は Test262・acorn・事例集の範囲では正しい。

**そのほか**
- `depth` は、仕様に定義が無い。
- `(0, eval)` は §6.7 に「入れる」とあるが、実装がそうなっていない(差 2)。

### 6. 範囲外で見つけた問題

- 構文解析が正しいコードを拒否する(§16.2 に既出): `if (a) function g(){ 'use strict' }`。値の乱択で 865 本を Orion が拒否した。理由は抜き取りで見ただけで、見た中のほとんどがこの形。
- **速さ**: 同じ修飾名(`<arrow>` など)が 1 つのスコープに多いと、`IdAllocator.scoped` が件数の 2 乗で遅くなる。`x.map(x=>x);` を 2,000 / 4,000 / 8,000 / 16,000 行で 0.9 / 3.3 / 14.5 / 64.7 秒(負荷の高いマシン)。`typescript.js` では問題にならなかった。
- 関数を 2,000 段入れ子にすると、ID の文字数の合計が 8,800 万になる(段数の 2 乗)。

### 7. 測れなかったもの・限界

- Test262 の全件は流していない(抜き取り 6,500)。
- 値の乱択は、到達しないコードと例外で止まった先の使用を確かめられない。private 名は入れておらず、手書き 14 例と V8 の改名だけで見た。
- `bind` の `init` / `hoisted`、`uses_arguments`、`member` / `is_static`、`depth` は網羅的に確かめていない。
- `builtin` は Node の実行時の一覧とだけ比べた。`dom` の表は確かめていない。
- 循環する import は、1 ファイルで見える形だけ。
- 時間の数値は、ほかの測定が回っている状態のもの。
- 手順の報告: 自分のキューを `pgrep` の名前指定で止めようとし、権限の判定で拒否された。何も止めておらず、キューは最後まで走った。短時間、3 本目の小さなコマンドを並べたことがある。

対象の worktree は変更なし(`git status` は空、`d76e067a` のまま)。取り寄せたコードは実行していない。

### 8. 生成物(`/home/user/ckj2/`、説明は `/home/user/ckj2/README.md`)

最初に `. /home/user/ckj2/env.sh`。

| 目的 | コマンド |
|---|---|
| 差 1〜7 の再現 | `python hand.py`(`GRAPH` の行が不一致)、1 例ずつは `python show.py -g commonjs '{ function require(){} } require'` |
| 値の乱択 | `bash vf.sh SEED 件数`(結果は `state/vf*.txt`、中身は `python one.py SEED 番号`) |
| eval の範囲 / import・export | `python scoped_eval.py` / `python modfuzz.py` |
| 検査の検査 | `python ck_mut.py [名前]`(結果 `state/ckmut.jsonl`) |
| 入れ子の独立判定 | `python nesting.py; node --experimental-vm-modules nesting.cjs`(結果 `state/nesting.txt`) |
| 属性の照合 | `python attrs.py`(結果 `state/attrs.txt`) |
| 実コード | `python real_cases.py; bash real.sh`(結果 `state/real-proj.log`、`state/real-deps.log`) |
| 深さ・位置・決まった出力・大きいファイル | `python robust.py deep` / `pos` / `det`、`bash bigq.sh` |
| Part 1 一式 | `bash part1.sh`、抜き取りの結果は `state/sample262.log` |

差し戻すときは、差 1〜4 の修正に加えて、それぞれの事例と、`access` を eslint-scope と比べる検査を足すことを勧める。
