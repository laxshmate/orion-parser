# Checker J1b の報告(原文。2026-12-25、クラウド)

対象は `cloud/six-langs` の `676c585a`(JavaScript のモジュール判定の差し戻し J1b を取り込んだ直後)。比較の基準は `ea6c63fc`。
検証役は司令塔・Maker と別のコンテキストの Checker(opus)で、固定した detached worktree を使いました。
以下は Checker J1b の最終報告をそのまま載せたものです(見出しの段だけ 1 つ下げています)。
生成物は別ブランチ `cloud/material-ckj1b`(`ckj1b.tar.gz`)にあります。報告の中のパスは検証時のものです。

---

### J1b(差し戻し後)検証報告 — 対象 `676c585a`、比較元 `ea6c63fc`、正解役 Node 24.20.0 / acorn 8.14.1 / TypeScript 5.9.3

#### 1. 判定: **PASS**(差が残っており、判定に迷った点がある。下の 3 番目と 4 番目)

- 前の検証役の FAIL の理由 (A)(B)(C)(E) と (G) の 3 形は、最小例でも事例の流し直しでも**全部直っています**。
- **`ea6c63fc` からの退行は 0 件**です。JavaScript 91,700 例(acorn の木 + V8)と TypeScript 17,660 例(受理 / 拒否、最初の診断、木)で調べました。JavaScript では、逆に「前は不一致、今は一致」が約 2,000 例あります。
- **判定に迷った点。** acorn と V8 がそろって Orion と違う形が **3 つ**見つかりました。どれも仕様の「残る差」にありません。
  - `class K { get⏎*m() {} }` の誤拒否
  - `async () => { x (b) => a }` の誤受理
  - `if (a) let⏎await b` の誤拒否
- PASS にした理由は次の 3 つです。
  - 3 形とも `ea6c63fc` と同じ挙動で、J1b が作ったものではない。
  - `get⏎*` は、手元の実在ファイル 23,195 本と Test262 の 50,784 本に、コードとして 1 件も無い(当たった 3 件はコメント)。
  - 残りの 2 形は、文法上誤りのコードと、`let` を変数名に使うコードで、普通に書かれるコードではないと見た。

  **「残る差に無い差が 1 つでもあれば FAIL」と読むなら、この 3 形で FAIL です。** 司令塔が決めてください。
- **TypeScript には、普通に書かれうる誤りがあります**(以前から。退行ではないので FAIL の理由にしていません)。セミコロンを省いた `if (!x) continue⏎await (x)` や `yield* x` を、受理したまま**黙って違う木にします**(§4 の T1)。次に直すべきものとして勧めます。
- 例外 0、時間切れ 0 です。Maker の数値で悪い方にずれたものはありません。

#### 2. Part 1: 再実測

| 項目 | Maker の主張(後) | 実測 | 差 |
|---|---|---|---|
| `min` 53 例 | 4 | 4(`f() = 1`、`f()++`、`for (f() of [])`、`await ++x⏎(1)`) | なし |
| `asi` 1,999 例 | 0 | 0 | なし |
| `detect` 6,449 例 | 46(19 / 22 / 5) | 46。BOM + `#!` が 19、残り 27 は ES2024 の外と呼び出しへの代入 | 合計は一致(22 / 5 の内訳は数え分けていない) |
| `kinds` 2,669 例 | 58(50 / 8) | 58(大文字の拡張子 50、`\` 8)。別に未対応の拡張子 145(前回と同じ) | なし |
| `cjs` 2,049 例 | 14 | 14(全部、呼び出しへの代入) | なし |
| `check_js_module_kind.py kinds` | 0 | 0。`require` だけ違う 8、`import` だけ違う 3 | なし |
| `forms` | 198、木 130 本で差 0 | 同じ | なし |
| `pairs --seed 1` | 5,679 例、差 0 | 5,679 例、差 0 | なし |
| `lines` | 10,000 例で差 1 | 既定 3,000 例 + 種 5150 の 5,000 例で差 0(acorn だけ違う形が各 1) | 種と数が違う |
| `detect` | 差 0 | 既定 3,000 例 + 種 5150 の 5,000 例で差 0(ES2024 の外など 2 / 5) | 種と数が違う |
| `packages` | 差 0 | 既定 2,910 例 + 種 5150 の 4,848 例で差 0 | 種と数が違う |
| `tests/languages/javascript` | — | 376 passed | — |
| `test_reference_shapes.py` | — | 118 passed | — |

前の検証役の指摘ごとの結果(acorn、V8、Orion の 3 つの読み方で確認):

| 指摘 | 結果 |
|---|---|
| (A) アロー + 改行 + `await` / `yield` | 直った(最小例は全部一致。`\r`、U+2028 / 2029、複数行のテンプレート・コメントでも一致) |
| (B) 最初の誤りの文面 | 直った(`min` の (B) の例は全部一致) |
| (C) `package.json` の `scripts` / `imports` / `exports` | 直った(新しい 2,400 例でも差 0) |
| (E) 明示の Module の `class C { x = await 1 }` | 直った(拒否になった。`async () => { class C { x = await } }` は受理になった) |
| (G) の 3 形 | 3 つとも直った |

#### 3. Part 2: 新しい攻撃

| 攻めた所 | 例 | 正解役 | 差(acorn と V8 がそろうもの) | 退行 | acorn と V8 の食い違い | 例外 |
|---|---|---|---|---|---|---|
| 1. 改行 × 次の行(JS。3 組) | 32,000 | acorn の木 + V8 | 34(`get⏎*` 32、`x (b) => a` 1、`let⏎await` 1)と、acorn の誤りによる木の差 1 | **0** | 98 | 0 |
| 1. 改行 × 次の行(TS。2 組) | 10,000 | tsc + ts-estree | 誤受理 13、誤拒否 2、木 14。別に最初の診断の番号・位置・長さの差が約 3,500 | **0** | — | 0 |
| 1'. 上と 4 の JS を TS として読む | 6,000 | 同上 | 誤受理 7、誤拒否 3、木 8、診断 615 | **0** | — | 0 |
| 1''. 実在のファイルから行末の `;` を除き、一部に `await` 行などを挿入 | JS 1,200、TS 460 | 同上 | JS 0、TS は診断 39 だけ | **0** | 0 | 0 |
| 2. 構文の検出(実行時の印と inspector) | 8,000 | Node | 170(BOM + `#!` の見かけ 153、`import('a', )` 17) | — | — | 0 |
| 2. 同(別の種。コンパイルだけ) | 16,000 | Node | 26(`import('a', )` 25、呼び出しへの代入 1) | — | — | 0 |
| 2. 実在のファイル(公開 822 + `node_modules` の新しい 2,000) | 2,822 | Node(実行せず) | **0** | — | — | 0 |
| 2. 実在のファイルに最上位の `await`・`export`・`const module` などを足す | 1,800 | Node(実行せず) | **0** | — | — | 0 |
| 2. 最初の誤りの種類(`first_error`) | 58,824 | V8 | Module として読める入力で 17。内訳は `await using` 9、`\u0061rguments` 8 | — | — | 0 |
| 3. `package.json` | 2,400 | `node FILE` | **0** | — | — | 0 |
| 4. 文の位置の関数、再宣言、`for`、フィールド / static ブロック | 56,000 | acorn の木 + V8 | **0** | **0** | 341 | 0 |
| 5. 乱数で壊した入力 | JS 2,500、TS 1,200 | 上と同じ | JS 0、TS は診断 694 だけ | **0** | 0 | 0 |
| 5. 深い入れ子・長い入力 | 106 | Node | 下の説明 | — | — | 0 |

- **TS の診断の差**は、ほとんどが Orion の誤りに番号と長さが無い形です(`[None, 位置, 0]`)。受理 / 拒否は合っていて、`ea6c63fc` でも同じです。
- **`package.json` の入口**
  - `import()` は、CommonJS のファイルの隣の `exports` / `imports` が壊れているとき 11 例で拒否します(仕様に記載あり)。
  - **`require()` は、`exports` / `imports` の中身が JSON として壊れていても ES モジュールを受理します**(49 例)。`node FILE` と `import` は拒否します。これは仕様に書かれていません。
- **深さ(16 形 × 500 / 2,000 / 5,000 重)**
  - 落ちる入力は無く、時間も `ea6c63fc` 以下です(class 5,000 重で 18.3 秒 → 9.4 秒)。
  - 以前は受理していた 5,000 重などを拒否するようになりましたが、Node も拒否します。
- **長さ**: 1 MB の末尾だけに `await` がある例で CPU 35.9 秒(以前 34.9 秒)、848 MB(以前 847 MB)です。
- **入口の一貫性**
  - `parse` の `--source-type` 4 通り、API(`analyze_file`、`from_path`、`get_pipeline`)、`vscode_bridge` は 16 例で同じ結果です。
  - `analyze` と `graph` は、まだ JavaScript に対応していないので比べられません(`analyze` は「対応していない」と答えて終了コード 1)。

#### 4. 差の一覧

「前」は `ea6c63fc` の Orion です。

##### acorn と V8 がそろっていて、Orion が違うもの(仕様の「残る差」に無い)

| 最小例 | Node | acorn / V8 | Orion | 前 |
|---|---|---|---|---|
| `class K { get⏎*m() {} }`、`class Q { set⏎*[Symbol.iterator]() {} }`、`static get⏎*m() {}` | 受理(CommonJS) | 受理 / 受理 | **拒否**(unexpected '*') | 同じ |
| `await 1⏎class K { get⏎*m() {} }`(`.js`) | 受理(Module) | — | **拒否** | 測っていない |
| `async () => { x (b) => a }`、`f(async () => { log (b) => { } })` | 拒否 | 拒否 / 拒否 | **受理**(`x` を `async` と取り違え、`async (b) => a` の木を作る) | 同じ |
| `async function k() { if (a) let⏎await b }`、`l: let⏎await +a`、`function* k() { if (a) let⏎yield b }`(Script) | — | 受理 / 受理 | **拒否**(await as lexical binding) | 同じ |

- `get` の原因は、`get` / `set` をアクセサと見なさない条件(次のトークンの一覧)に `*` が無いことです(`pipeline.py` の `modifier`)。TypeScript の読み方では正しく受理します。
- `x (b) => a` は、async アロー関数のブロックの**最初の文**のときだけ起きます。原因は確定していません。

##### TypeScript の差(以前から。退行ではない)

**T1(普通に書かれうる)**。最小例(`.ts`。セミコロンなし):
```ts
async function f(xs: A[]) {
  while (1) {
    if (!xs) break
    await (xs)
  }
}
```
- TypeScript は `AwaitExpression`、Orion は `await` という名前の関数の呼び出し(`CallExpression`)です。どちらも受理するので、誤りに気づけません。
- 同じことが、`break` / `continue` の後に改行し、`await (…)`、`await +1`、`await /a/`、`` await `a` ``、`await <A>a`、`yield [x]`、`yield* x`、`yield /a/` で始まる行で起きます。
- `await g(x)`、`yield x`、`break l`、`break;` の後では正しく読みます。JavaScript の読み方でも正しく読みます。
- 原因: 改行のセミコロンを先に補う判定(`ends_statement`)は「語が続きになれないとき」だけ働きます。TypeScript の文法では `await` / `yield` が `break` のラベルになれるため、補う前に識別子として分類されます。
- 手元の実在ファイルと Test262 の計 73,979 本には、この形は 0 件でした。

そのほかの TS の差は、特殊な形だけです。
- `class K { a = 1⏎async in a }` のフィールドの範囲
- `static { 'use strict'⏎… }` の directive
- `{ abstract⏎get x() {} }`(型の中)の誤受理
- `static { new await }` の誤受理
- `for await (const [f] of a) with (a) { var f }` の誤拒否

##### 仕様の「残る差」に当たるもの
呼び出しへの代入、`import('a', )`、`using`、大文字の拡張子、`\` を含むパス、BOM + `#!`、深い入力、`a ? b : () => {}⏎? 1 : 2`、`class C { static x = await }`。

#### 5. ラベル `arguments:` の事実と、acorn と V8 が食い違う形

**事実(判定には使っていません)**
- **ES2024**(規格の本文は手元に無く、外部にも問い合わせていないので**記憶による**。節番号は要確認)
  - 早期エラーは「フィールドの Initializer / `ClassStaticBlockStatementList` の ContainsArguments が true」のときです。
  - ContainsArguments が true になるのは `IdentifierReference : Identifier` の名前が `arguments` のときです。
  - ラベルは `LabelIdentifier` で、`IdentifierReference` ではありません。**この読み方なら、ラベル `arguments:` は誤りになりません**(acorn も V8 も規格より厳しい)。
- **Test262**: ラベル `arguments:` のテストは**ありません**(全 50,784 本を検索)。近いのは `static-init-invalid-arguments.js`(計算されたキーの `argument\u0073` は誤り)、`static-init-arguments-functions.js`、`static-init-arguments-methods.js` です。

| 形 | acorn | V8 | TypeScript | Orion | 前 |
|---|---|---|---|---|---|
| `static { arguments: ; }`、`x = () => { arguments: ; }` | 拒否 | 拒否 | 受理 | 拒否 | 受理 |
| `static { () => { arguments: ; } }`(async アロー、入れ子のブロック、`argument\u0073:` も) | **受理** | 拒否 | 受理 | **拒否** | 受理 |
| `static { function f() { arguments: ; } }`、`[() => { arguments: ; }] = 1` | 受理 | 受理 | 受理(前者。後者は未測定) | 受理 | 受理 |
| 関数の中のクラスの `static { \u0061rguments: ; }` | 拒否 | **受理** | 測っていない | **拒否** | 受理 |

TypeScript の列は `.ts` / `.mts` の構文診断です。Orion の TypeScript の読み方は、測った形ではこれと一致しています。

**食い違うほかの形(司令塔の判断待ち)**

| 形 | acorn | V8 | Orion | 前 |
|---|---|---|---|---|
| `class K { static p = await }`(Script / CommonJS) | 受理 | 拒否 | 受理 | 受理 |
| 上を async ジェネレータや static ブロックの中に置いたもの | 受理 | 拒否 | **受理** | 拒否 |
| `static { function f(){} var f }`、`static { function f(){} function* f(){} }` | 拒否 | **受理** | 拒否 | 拒否 |
| 関数の中のクラスの `static { \u0061rguments }` / `p = () => { \u0061rguments }` | 拒否 | 受理 | 拒否 | 拒否 |
| `static { () => arguments }` | 受理 | 拒否 | 拒否 | 拒否 |
| `x = class arguments {}` | 受理 | 拒否 | 拒否 | 拒否 |
| `{ l: function f(){} var f }`、`let f⏎l: function f(){}` | 受理 | 拒否 | 拒否 | 拒否 |
| `async (p = class { q = await }) => 1` | 拒否 | 受理 | 拒否 | 拒否 |
| 明示の Module の `a <!--b` | 受理 | 拒否 | 受理 | 受理 |
| `() => {}⏎** a`、`() => {}⏎? 1 : 2` | 受理 | 拒否 | 拒否 | 拒否 |
| `let⏎this` | 拒否 | 受理 | 受理 | 受理 |

- 「前は V8 と同じ拒否、今は acorn と同じ受理」は、2 行目の `static p = await` の系統だけです。
- **`static { function f(){} var f }` は `.js` で Node が受理し、Orion は拒否します。** 規格も(記憶では)static ブロック直下の関数を `var` と同じに扱うので、V8 が正しいと考えます。「残る差」に記載がありません。

**acorn だけが誤っている木**: `var g = async function () {}⏎/a/g.exec(b)`。実行すると `NaN` になるので割り算が正しく、Orion が正解です。

#### 6. 仕様の記述と実態の食い違い、検査の穴

**仕様**
1. 「残っている差」に、§4 の 3 形と、static ブロックの `function f(){} var f`、`\u0061rguments` が書かれていません。
2. §2.3 の「行の終わりと `await` / `yield`」の規則は、TypeScript の `break` / `continue` の後では成り立ちません(T1)。
3. 「入れ子が約 3,000 段を超えると拒否」は括弧の値です(実測 3,560〜3,600)。**関数は約 1,300〜1,340 段、クラスは約 1,210〜1,250 段**で拒否します。Node は関数では 250 段を受理し 500 段を拒否するので、実害はありません。
4. `require()` は、壊れた `exports` / `imports` の下の ES モジュールを受理します。§2.3 には `import` の違いだけが書かれています。
5. §2.2 は `analyze_file("a.mjs")` と書いていますが、文字列を渡すと `AttributeError` になります(`Path` が必要)。`Path` なら、ファイルごとの判定は記述どおりです。

**検査の穴**
- `js_random_cases.py` の `lines` は、`get` / `set` だけのフィールドと、次の行の `*m() {}` を持っていません。`break` / `continue` / `do…while` の後の改行もありません。
- `lines` は JavaScript だけです。同じ形を TypeScript で比べる検査があれば、T1 は見つかります。
- async アロー関数の最初の文が「名前 + アロー関数」になる誤りの形が、どの検査にもありません。

#### 7. 範囲外で見つけた問題
- T1(§4)。
- TypeScript 5.9.3 自身が、`interface K { @d()⏎await { a } }` などで内部エラー(Debug Failure)になります(7 例。比較から除外)。
- TypeScript の最初の診断は、番号と長さが無いものが多くあります(以前から)。

#### 8. 測れなかったもの・限界
- 指示どおり、全ノード照合の全件、Test262 の受理の全件、公開プロジェクトの全件の照合は流していません。
- `tests/languages/typescript` は `test_reference_shapes.py` だけです。
- スタックが小さいスレッド(256 KB)は確かめていません。
- 実在のファイルの Node の答えは、実行せずに求めたものです(loader の `format` とコンパイル)。構文の検出の新しい 8,000 例は `import()` で聞いたので、BOM + `#!` の 153 例は見かけの差です。
- `ea6c63fc` との比較は `cmp.py` の組だけです。構文の検出と `package.json` の組は、今の版と Node だけを比べました。
- 乱数で壊した TS は 1,200 本です(JS と合わせて 3,700 本)。
- **手順の逸脱**
  - 05:46〜05:50 ごろ、重い測定が 3 本になりました。気づいて、自分の 1 本を PID で止めて並べ直しました。その後も、短い確認の実行は重なっています。
  - `find /` を 1 回、`nice` なしで約 2 分流しました(目的のファイルは無し)。
- 両方の worktree の `git status` は空で、残っているプロセスもありません。

#### 9. 生成物(`/home/user/ckj1b-new/`、91 MB)
- `README.md`: 道具の説明。
- 比較: `cmp.py`(+ `judge.py` `v8.cjs` `ts_oracle.cjs`)、`anc.py`、`probe.py` / `ts1.py` / `tree.py`、`msgcmp.py`、`deep.py` / `one.py`、`scan.py`、`req.py`。
- 生成(種は固定): `gen_lines.py` `gen_lines2.py` `gen_ts_lines.py` `gen_scope.py` `gen_det.py` `gen_pkg.py` `gen_real_asi.py` `make_files.py` `make_real.py`。
- `out/`: 結果。`probes/`: 最小例。**`third_party/`: 取り寄せたファイルの本文を含む(保存のとき除いてください)。**

```sh
. /home/user/ckj1b-new/env.sh
python probe.py e < probes/e.txt      # (A)(E)(G) と、get⏎*m・x (b) => a の最小例
python ts1.py h < probes/h.txt        # TypeScript の break / continue + 改行 + await / yield(T1)
python probe.py c < probes/c.txt      # ラベル arguments: と食い違う形
python gen_scope.py 7000 3 scope.json; python cmp.py js scope.json out/new.jsonl; python anc.py out/new.jsonl
python gen_lines.py 12000 1 lines_js.json; python cmp.py js lines_js.json out/new2.jsonl; python anc.py out/new2.jsonl
```
`anc.py` は、退行があれば `** REGRESSION` で始まる行に出します。
