# OrionParser

ソースコードの構造を丸ごと抜き出す多言語パーサエンジン。

コードの中の関数・クラス・変数は**星**。呼び出し関係やデータフローでつなぐと**星座**が浮かび上がる。OrionParser はコードの星座を描くツール。名前の由来はオリオン座 — 北半球からも南半球からも見える星座のように、どの言語から見ても同じ構造が見えるパーサを目指している。

## 何ができるか

- **コード構造の完全抽出** — 関数・クラス・変数の定義と関係をAST（抽象構文木）として取得
- **コメント追跡** — `ast` 標準モジュールが捨てるコメントをASTノードに紐づけて保持
- **シンボル一覧** — 関数・クラス・変数・importをスコープ付きで抽出
- **コールツリー生成** — 関数の呼び出し関係を自動で可視化
- **データフロー追跡** — 変数の定義・使用・伝播パスを追跡
- **エラー耐性** — 構文エラーがあるコードでも最大限の構造情報を抽出

## 対応言語

| 言語 | Lexer | Parser | 解析 | 実コードテスト | 状態 |
|------|-------|--------|------|--------------|------|
| Python 3.13（3.10 以降の構文を含む） | CPython とトークン列が一致 | CPython と構文木・全ノードの位置が一致 | AST 出力・[統合グラフと図](#python-の統合グラフと図) | CPython が受理する 3,800 余りのファイル（標準ライブラリ全体ほか） | [検証した範囲](#python-の検証) |
| JavaScript (ECMAScript 2024) | 一部対応 | 一部対応 | AST 出力・[一覧とシンボル解析](#javascript-の一覧とシンボル解析)（図はまだ） | Test262 で検証中 | [実装・検証状況](docs/conformance/README.md) |
| TypeScript 5.9（TSX・宣言ファイルを含む） | 一部対応 | 一部対応 | AST 出力 | TypeScript 5.9.3 と比較中 | [実装・検証状況](docs/conformance/README.md) |
| C17（.c と前処理済みの .i） | 検証済み | 標準文法581選択肢を検証 | AST 出力・[統合グラフと図](#c-の統合グラフと図) | zlib 1.3.1 の 15 ファイル・152 関数（ホスト環境） | [実装・検証状況](docs/conformance/README.md#c17-checkpoint) |
| Java SE 21（.java） | 検証済み | 標準文法811選択肢を検証 | AST 出力 | OpenJDK 全15,405ファイルの受理・トップレベル構造を照合 | [実装・検証状況](docs/conformance/README.md#java-se-21-checkpoint) |
| C++20（.cpp・.cppm・.ii ほか） | 検証済み | 標準文法1,020選択肢を検証 | JSON AST 出力 | fmt 10.2.1 の実装3ファイルと公開ヘッダーの利用例3件を Ubuntu・Alpine で照合 | [実装・検証状況](docs/conformance/README.md#c20-checkpoint) |

C17 の `.c` は組込みのプリプロセッサで前処理し、PLY yacc で解析します。ヘッダーの探索先やマクロは `orion-parser parse main.c -I include -D SIZE=8 --json` のように指定できます。前処理済みの `.i` は直接解析できます。

TypeScript の構文解析にはプロジェクト設定も指定できます。

```bash
orion-parser parse src/view.tsx --json --tsconfig tsconfig.json
```


### Python の検証

Python の解析は、CPython 3.13 自身を正解役にして突き合わせています。対象は、CPython が受理するファイルすべて（標準ライブラリ全体、実コードのサンプル、このリポジトリ自身）です。CPython が拒否するファイル（エンコーディングが不正な試験用ファイルなど 6 本）は対象外です。

| 何を比べるか | 正解役 | 結果 |
|---|---|---|
| トークン列（種類・綴り・位置） | `tokenize` | 全ファイル一致 |
| 構文木の構造と、全ノードの行・桁・終端 | `ast` | 全ファイル・全ノード一致 |
| 構文エラー（例外の種類・行・桁・終端・文言）と警告 | `compile` | 約 1.3 万個の入力で全件一致 |
| 名前の束縛先（局所・大域・クロージャ・クラス） | バイトコード、`symtable` | 全ファイル不一致 0 |
| 関数ごとの呼び出しの列・文の数・import・クラスの継承 | `ast` | 全ファイル不一致 0 |
| 制御フローの辺 | バイトコードの分岐・ジャンプ・例外表 | 全コードオブジェクトで不一致 0 |
| 制御フローとデータフロー | 小さな関数 235 個を実際に実行した記録 | 行の遷移と値の流れをすべて説明、辺の被覆 100% |
| 呼び出しの解決 | 実行時の呼び出しの記録 | 「確定」とした辺が実行時と食い違う件数 0 |

以前この欄に載せていた「2,458 ファイル 100%」は、パーサが何らかの木を返したかどうかだけを数えたもので、構文エラーから回復した木も合格に含んでいました。構文木の正しさを確かめた数字ではなかったため、上の表に置き換えました。

手順と道具は [docs/conformance/README.md](docs/conformance/README.md#python-verification) にあります。構文エラーの判定には CPython の文法から生成したコードを含みます（`src/orionparser/languages/python/syntax_errors/`、PSF ライセンス。リポジトリ本体は MIT）。

## インストール

```bash
git clone https://github.com/KoyoYeager/orion-parser.git
cd orion-parser
pip install -e ".[dev]"      # 方法A: pip install（推奨）
```

pip install できない環境では `run.py` を直接実行できる（インストール不要）。

```bash
python run.py parse example.py   # 方法B: pip install なしで実行
```

## 使い方

```bash
# ファイルを解析（AST出力）
python -m orionparser parse example.py           # pip install 済みの場合
python run.py parse example.py                   # pip install なしの場合

# JSON出力
python -m orionparser parse --json example.py

# トークン一覧
python -m orionparser tokens example.py

# ディレクトリを再帰解析
python -m orionparser parse src/
python -m orionparser analyze --symbols src/

# コールツリー・データフロー・シンボル解析
python -m orionparser analyze example.py
python -m orionparser analyze --call-tree example.py
python -m orionparser analyze --data-flow example.py
python -m orionparser analyze --symbols example.py

# 対応言語一覧（拡張子）。--json で言語ごとの「できること」(parse / graph / views / list / project)
python -m orionparser langs
python -m orionparser langs --json
```

`analyze` / `graph` / `list` が使えるのは、統合グラフのある言語（C と Python）です。JavaScript は `analyze` と `list` まで使えます（`graph` はまだ）。TypeScript・Java・C++ はまだ `parse`（と `tokens`）だけです。使えないものは「まだ対応していない」と標準エラーに出して終了コード 1 になります（空の結果は返しません）。C / Python と混ざったフォルダでは、C / Python の分を出し（終了コードはその結果で決まります）、解析していないファイルは言語ごとに 1 行で標準エラーに数を出します。JavaScript とこの 3 言語では、構文エラーのあるファイルに対する `tokens` も終了コード 1 です。エンジンは、この 4 言語の `graph/build` に `{unsupported: true}` を、ほかの問い合わせに `-32001`（`kind: "unsupported-language"`）を返します（JavaScript の `document/symbols`・`workspace/list`・`workspace/analyze` には答えます）。

### JavaScript の一覧とシンボル解析

```bash
# 関数・クラス・最上位の変数・import / require・export・呼び出しの一覧（json / csv / tsv / markdown）
orion-parser list app.js --kind all --format csv
orion-parser list src/ --kind exports

# 関数・呼び出し・変数・シンボル
orion-parser analyze app.js
```

- `.js` / `.mjs` / `.cjs` を、Node と同じ規則で CommonJS か ES モジュールとして読みます。`--source-type script|commonjs|module` で指定もできます。
- 呼び先の解決、データの流れ、ファイルをまたぐ結合はまだありません。`analyze` の出力では `unavailable` に、一覧では空の列（`callers`・`callees`・`resolved`・`resolved_file`）になります。`.jsx` と TypeScript は対象外です。
- フォルダでは `node_modules`・`dist` などのビルドの出力・`*.min.js` を飛ばし、数を標準エラーに出します。
- 仕様は [docs/specs/javascript-property-graph-spec.md](docs/specs/javascript-property-graph-spec.md)（§14.1、§14.2）。

## C の統合グラフと図

C のソースを 1 つの属性つきグラフ（構文・制御フロー・名前解決・データフロー・呼び出し・型・取り込みの 7 層）にし、そこからコールツリー・フローチャート・DFD・構造体関連図を出します。仕様は [docs/specs/c-property-graph-spec.md](docs/specs/c-property-graph-spec.md)、検証手順は [docs/conformance/README.md](docs/conformance/README.md#c-property-graph-verification) にあります。

### 解析する

```bash
# 1 ファイル（関数・呼び出し・変数・シンボル。使った前処理系も出力に入る）
orion-parser analyze main.c -I include -D SIZE=8

# フォルダ全体を 1 つのグラフに結合（ファイルをまたぐ呼び出しを解決）
orion-parser analyze src/

# compile_commands.json があれば、ファイルごとの -I / -D を反映
orion-parser graph build/compile_commands.json --kind calltree --symbol main --format svg -o main.svg
```

呼び出しは 3 種類に分けて出します。`calls` は呼び先の関数に解決できたもの（関数名を直接書いた呼び出し）が `[呼び元, 呼び先]` で並び、そのあとに関数ポインタ経由の候補が `[呼び元, 呼び先, "indirect"]` で付きます（既存の要素は変わりません）。`call_details` には全部が入り、候補は `certainty: "candidate"` に `resolution: "indirect"` と `complete` が付き、解決できなかったものは `unresolved` です。解析に失敗したファイルがあると終了コードは 1 です。

### 関数ポインタ経由の呼び先（間接呼び出し）

`p(x)`・`o->cb(x)`・`table[i](x)`・`(*f)(x)` のような、関数名を直接書かない呼び出しは、呼び先の候補の集合を出します（仕様 §6.4）。文の順序は見ず、関数のアドレスが入りうる入れ物（変数・引数・戻り値・構造体のメンバ・配列）を集合として解きます。

- 流れの元: `p = f`・`p = &f`・初期化子（指示つき・入れ子・関数の表）・実引数 → 仮引数（翻訳単位をまたぐ）・`return`・入れ物から入れ物への代入・`?:`・キャスト・`void *` の往復・ポインタのポインタ（`*pp = f`）・`malloc` した領域。
- 構造体のメンバは「構造体の型 + メンバ名」で 1 つの入れ物です。同じ型の別々のオブジェクトの `cb` は区別せず、共用体のメンバは全部で 1 つ、配列は全体で 1 つです。
- 候補は呼び出しごとに `Call → Func` の辺（`certainty: candidate`、`resolution: indirect`、`complete`、`via`＝読んだ変数名、`evidence`＝その関数のアドレスを書いた位置 `file:line`）と、Call の属性 `indirect`（`complete`・`reasons`・`candidates`・`fallback`）に入ります。直接呼び出しの辺と属性は変わりません。
- **`complete: false`**（集合が閉じていない）になるのは、整数からのキャスト、`va_arg`、解析していない外部関数が返した値・書き込める領域（構造体や配列のアドレスを渡した）、外部から呼ばれる関数の引数（`qsort` や `signal` に渡した関数、`main` の無い解析での公開関数）、定義が解析範囲に無い外部変数です。理由は `reasons`、型（引数の数と戻り値の種類）が合う「アドレスを取られた関数」全部が `fallback` に入ります。`complete: true` で候補が 0 件なら、解析範囲では何も代入されていません（従来どおり Unresolved の辺を張ります）。
- `main` が無い解析（ライブラリ 1 ファイルなど）では、外部リンケージの関数の引数は呼び元が分からないので開いたままです。プロジェクト全体（`main` を含む）で解析すると閉じます。
- コールツリーでは間接の辺を破線にし、`complete: false` の辺には「(候補は不完全)」を付けます（json は `resolution`・`complete`・`note`、警告に理由と予備の候補の数）。Tri-View のエンジンも同じです。
- 検証は、GCC の `-finstrument-functions` で実際に動かして「呼び出し箇所 → 呼ばれた関数」を記録し、候補に入っていることを確かめます（`python tools/conformance/check_c_indirect_calls.py`、WSL が要ります）。自作の事例（`tests/conformance/c_indirect_cases/`）は箇所ごとの期待集合も照合します。

### 図を出す

```bash
orion-parser graph adc.c --kind flowchart   --symbol adc_poll --format mermaid
orion-parser graph adc.c --kind calltree    --symbol adc_poll --format svg -o calltree.svg
orion-parser graph adc.c --kind dfd         --symbol latch    --format dot
orion-parser graph adc.c --kind structgraph --symbol sensor   --format json
```

| 引数 | 意味 |
|---|---|
| `--kind` | `calltree` / `flowchart` / `dfd` / `structgraph` |
| `--format` | `json` / `mermaid` / `dot` / `svg`（外部プログラムは使いません） |
| `--depth` / `--caller-depth` | コールツリーの呼び先・呼び元の層数（既定はどちらも 2） |
| `--labels source\|expanded` | ラベルを元ソースの綴り（既定。例 `adc > TH`）で出すか、マクロ展開後（`adc > 512`）で出すか |
| `--compare-define NAME[=V]` | その定義を足した構成との差分を 1 枚に出す（`#if` の両側の比較） |
| `--baseline-file OLD.c` | 旧版のファイルとの差分を 1 枚に出す |
| `--no-cache` / `--cache-dir DIR` | ディスクキャッシュを使わない / 置き場所を変える |
| `--lenient` | C89 の書き方（暗黙の int・暗黙の関数宣言・型に合わない `return`、`main` の型）を Clang の寛容な段と同じだけ受理する（既定は Clang 18 の既定どおり拒否。下の「構文エラーのあるファイル（寛容モード）」の節） |
| `--strict` | 最初のエラーで失敗する（既定は解析できない所を飛ばして続ける） |

図は変更設計書の実務規約に合わせています。コールツリーは箱が和名（関数直前のコメント）と関数名の 2 段で、20 ノードを超えると警告が出ます。差分は色と文字の両方で示し、深さで切った箇所や減らした箇所は図に明示します。

### 一覧を出す（`list`）

関数・グローバル変数・マクロ・typedef・構造体・列挙型・取り込み・呼び出しを、表（JSON / CSV / TSV / Markdown）で出します。同じグラフから作るので、図と数が合います。

```bash
orion-parser list adc.c --kind functions                       # 既定は JSON
orion-parser list src/ --kind macros --format csv -o macros.csv  # フォルダ全体（プロジェクト）
orion-parser list build/compile_commands.json --kind all --format markdown
orion-parser list main.c --kind includes --include-system -I include -D DEBUG --format tsv
```

| `--kind` | 1 行が表すもの |
|---|---|
| `functions` | 関数の宣言と定義ごと（プロトタイプと本体は別の行）。型は戻り値と引数を含む（`int (int, int)`） |
| `globals` | ファイルスコープの変数の宣言と定義ごと（`extern` の宣言と本体は別の行） |
| `macros` | `#define` ごと。引数・本体・定義位置・`#undef` の有無と位置 |
| `typedefs` | typedef ごと（型は `type` 列） |
| `structs` | struct / union ごと。`members` にメンバ（名前・型・ビット幅）が順に入る |
| `enums` | 列挙型ごと。`members` に列挙子と値 |
| `includes` | `#include` ごと（取り込む側・取り込まれた側・行・`<>` か `""` か・実際に読んだか） |
| `calls` | 呼び出しごと（呼び出し元・呼び先・行・解決の種類） |
| `errors` | 寛容モードで飛ばした範囲ごと（メッセージ・段・粒度・終了位置・元の綴り）。`all` には含めない |
| `all` | 上のすべて（`kind` 列で区別） |

どの行にも `name` `kind` `file` `line` `col`（名前の位置。タグは `struct` / `enum` の語の位置）`type` `storage`（`static` / `extern` / 空）`definition`（`definition` か `declaration`）`refs`（参照された回数）`callers` `callees`（関数の呼び出し元・呼び先の数）が入ります。数は 1 つの実体につき定義の行（無ければ最初の宣言）だけに付きます。種類ごとの列（`members` `params` `body` `undefined` `included` `caller` …）は後ろに続きます。ユーザのファイルのものだけが既定で、システムヘッダのものも出すには `--include-system`（`system` 列が付く）。`-I` `-D` `-U` `--std` `--target` などの前処理の指定は `graph` と同じです。Tri-View 用エンジンには同じ一覧を返す `workspace/list`（`kind`、`files`、`includeSystem`）があります。Clang と GNU cpp との全件照合は `tools/conformance/check_c_lists.py` です。

### 前処理（組込みのプリプロセッサ）

`.c` は前処理してから解析します。既定では、組込みのプリプロセッサ `orion-cpp` を使います。WSL・cpp・clang などの外部ツールは要りません。使った前処理系の名前と版は、`analyze` と図の JSON の `preprocessor` に入ります。

`orion-cpp` の出力は、検証用コーパスの 429 ファイルで GNU cpp 11.4.0 の出力とトークン単位で一致します（[検証手順](docs/conformance/README.md#c-property-graph-verification)）。組込みターゲット（musl のヘッダ）でも、zlib・Lua・c-testsuite・SQLite・Tri-View のサンプル（x86_64 は 284 ファイル、`-undef -nostdinc -isystem` で同じヘッダを読ませた GNU cpp と、トークン・行・診断の差 0。arm は 282 ファイル、差 0）と、Clang の AST との照合（`tools/conformance/check_c_graph.py --from-source --target builtin:x86_64`、不一致 0）を通しています。

**ターゲット設定（標準ヘッダと定義済みマクロ）**

`#include <stdio.h>` のような標準ヘッダを取り込むには、ターゲット設定が要ります。定義済みマクロの一覧と、標準ヘッダの写しをまとめたフォルダです。

```bash
orion-parser target make    # 手元の GNU cpp から取り出して作る（1 回だけ。Windows では WSL を使う）
orion-parser target list    # 一覧（組込みも）と、いま使われるもの
```

- 使うものは、次の順で最初に見つかったものです。
  1. `--target DIR`、環境変数 `ORION_C_TARGET`（フォルダ、または `builtin:x86_64` / `builtin:arm` / `builtin:arm-hf` / `builtin:aarch64`）。
  2. 置き場所のターゲット（Windows が `%LOCALAPPDATA%/orion-parser/targets/<名前>`、それ以外が `~/.cache/orion-parser/targets/<名前>`。`ORION_TARGETS_DIR` で変更。複数あれば `default` ファイルの名前、無ければ名前順の先頭）。
  3. パッケージに同梱した**組込みターゲット**（`builtin:x86_64`）。1 と 2 が何も無いときだけ使います。
- 設定は 1 つで足ります。clang のターゲットを環境変数 `ORION_CLANG_TARGET`（例 `arm-linux-musleabi`、`aarch64-linux-gnu`）だけで指定すると、置き場所のターゲットがその構成でなければ、定義済みマクロが Clang のその三つ組と同じ組込みターゲットを使います（無ければエラー。例: `aarch64-none-elf`、`arm-none-eabi`、`x86_64-apple-darwin`）。`ORION_C_TARGET` だけを指定したときは、clang のターゲットもその設定のものになります。両方を指定して構成（x86_64 / arm / aarch64）が違うときは、黙って別の ABI で解析せず、エラー（`TargetMismatch`。CLI は終了コード 1）にします。ARM では浮動小数点 ABI（`hf`）と CPU の版も合わせます: 置き場所のターゲットの ABI が三つ組と違えば組込みのものを使い、組込みのどれのマクロでもない三つ組（`armv7-linux-gnueabihf` などの ARMv5〜v8、ビッグエンディアン）は、その三つ組の設定を `orion-parser target make` で作って指定しない限りエラー（`TargetMismatch`）です。`--target` の前後の空白は `ORION_C_TARGET` と同じく無視します。
- **組込みターゲット**は、musl libc のヘッダ（MIT ライセンス。ライセンスの節を参照）と、そのターゲットの定義済みマクロです。GCC の無い PC でも、`pip install` しただけで `#include <stdio.h>` を含むファイルを解析できます。
  - `builtin:x86_64`（64 ビット、LP64。既定）、`builtin:arm`（32 ビット ARM EABI、ILP32。`char` と `wchar_t` は符号なし、`long` と `void *` は 4 バイト、`long double` は 8 バイト）、`builtin:arm-hf`（ハードフロートの ARM EABI。`arm-linux-gnueabihf` のマクロ（ARMv6KZ + VFPv2）。`ORION_CLANG_TARGET` が Linux でその環境が `gnueabihf` / `musleabihf` / `eabihf` ならこれを選びます。`builtin:arm` は ARMv4T のソフトフロート）、`builtin:aarch64`（AArch64、LP64。`char` と `wchar_t` は符号なし、`long double` は 16 バイトの IEEE 4 倍精度）。
  - `__GNUC__` は 4（`__GNUC_MINOR__` 2、`__GNUC_PATCHLEVEL__` 1）と名乗ります。Clang が自分で名乗る値と同じで、GNU 拡張を受け付けつつ新しい GCC 専用の書き方には進みません。`__clang__` は定義しません。定義済みマクロは `clang --target=x86_64-linux-musl` / `arm-linux-musleabi` / `aarch64-linux-musl` の `-dM` の出力から Clang 専用の名前を除いたものです。
  - 組込みを使ったときは、出力の `preprocessor` に `"builtin_target": true` と、組込みが「何も無かったので」選ばれた旨の `note` が入ります（Tri-View 用エンジンでは `warnings` にも入ります）。`--target builtin:…` で明示したときは `note` を付けません。
  - これはユーザのターゲットの代わりではありません。システム固有のヘッダ（`<sys/…>` の一部、`<linux/…>`、glibc 固有の拡張）や、自分の環境の GCC / glibc に依存するコードは、`orion-parser target make` で自分のターゲットを作ってください。作ったものがあれば、そちらが優先されます（既存の環境の結果は変わりません）。
- 組込みターゲットも置き場所のターゲットも無い（パッケージにターゲットが入っていない）ときだけ、最小の設定（`__GNUC__` などは未定義）で動き、その旨の警告を出します。標準ヘッダを取り込むファイルは、位置つきで作り方を案内するエラーになります。黙って外部の前処理系に切り替えることはしません。
- ターゲット設定の形式は版 2 です。古い版で作ったものは `orion-parser target make` で作り直してください。

**コンパイラのオプション**

`-I`、`-D`、`-U`、`-std`、`-iquote`、`-isystem`、`-idirafter`、`-include`、`-imacros` を、コマンドラインと `compile_commands.json` の両方で受け付けます。`-std` は GCC 11 の全綴り（`c89`〜`c2x`、`gnu89`〜`gnu2x`）に対応し、版による違い（三連文字、`//` コメント、定義済みマクロ、可変長マクロの `, ##` の規則など）を再現します。知らない版を渡すと、警告を出して `c17` として動きます。

**外部の前処理系を使う**

環境変数 `ORION_CPP` に `gnu-cpp`（PATH の `cpp`）、`wsl-gnu-cpp`、`clang-E`、またはコマンド行を指定します。指定したものが使えないときはエラーになります。前処理済みの `.i` はそのまま解析します。

**マクロの由来**

`orion-cpp` を使うと、各ノードが「どのマクロのどの呼び出しから来たか」を記録として持ちます（外側から内側のマクロ名の列、呼び出しの位置、綴りが書かれている位置、引数由来かどうか）。外部の前処理系や `.i` を使ったときは推定になり、グラフの `provenance` が `inferred` になります。

**`#if` の全分岐**

```bash
orion-parser graph adc.c --kind flowchart --symbol adc_poll --all-variants --format svg
```

`--all-variants` を付けると、既定の構成で無効な枝も解析して 1 つのグラフに持ち、フローチャートに無効側の文も描きます。枝ごとにファイル全体を解析し直すので遅く、条件の多いファイルには向きません。

全分岐グラフから 1 つの構成を取り出した結果は、その構成で普通に解析したグラフと、全ノード・全辺・全属性で同じになることを保証します。保証できない構成は、近似を返さずに理由つきで断ります。次の枝は 1 つのグラフにまとめられないので、範囲と理由だけを記録します（その構成を見るには `-D` を変えて解析し直します）。

- 枝の中の `#define`・`#include`・型定義が、後続の解析を変える枝
- 式の途中、`case` の直後の文、関数の頭だけなど、文や宣言の境界に揃っていない枝
- 到達すると `#error` になる枝
- 同じ関数の中で、名前やデータの流れでつながる 2 つの条件を同時に切り替える構成

### 構文エラーのあるファイル（寛容モード）

エディタで開いているファイルは書きかけが普通なので、`graph` / `list` / `analyze` と Tri-View 用エンジンは**既定で寛容モード**です。構文エラーや前処理のエラーがあっても、そこだけを飛ばして残りを全部出します。

```c
int add(int a, int b) { return a + b; }
int bad(int a) {
    return a + ;          // ← ここだけ飛ばす
}
int mul(int a, int b) { return a * b; }
```

```bash
$ orion-parser list x.c --kind functions --format tsv
[WARN] x.c:3:5: unexpected ';' (parse, statement, in bad)        # 標準エラー。終了コードは 0
name  kind      file  line  col  type            ...  partial
add   function  x.c   1     5    int (int, int)  ...  false
bad   function  x.c   2     5    int (int)       ...  true
mul   function  x.c   5     5    int (int, int)  ...  false

$ orion-parser list x.c --kind errors --format tsv
name              kind   file  line  col  ...  end_line  end_col  stage  granularity  function  spelling
unexpected ';'    error  x.c   3     5    ...  3         17       parse  statement    bad       "    return a + ;"
```

- 飛ばした範囲ごとに `Error` ノード（ファイル・開始と終了の行と桁・メッセージ・段 `preprocess` / `lex` / `parse`・粒度 `statement` / `block` / `body` / `declaration` / `token`・元の綴り）ができ、`graph.graph["errors"]` にも一覧が入ります。文・ブロック・本体の Error は、その関数のフローチャートに「解析できない範囲（行 a–b）」の点線の箱として元の位置に入ります（json / mermaid / dot / svg）。エラーを含む関数には `partial: true`（`list --kind functions` の `partial` 列）が付きます。
- 直し方は「切り出して解析し直す」です。まず識別子を未知の型名と仮定し（ヘッダが見つからないときの `uint8_t x;` など。`assumed_types` に出ます）、だめなら関数の本体の中の、壊れた所を含む**最小の文**（`for` / `if` の本体の文や、見出しだけ、迷子の `else` 1 語だけのこともあります）を空文に置き換え、繰り返し失敗したら外側のブロック、最後は本体全体を `{}` にします（シグネチャは残るので、他の関数からの呼び出しは解決できます）。関数でない宣言と関数の頭は宣言ごと取り除きます。波括弧が崩れたとき・途中で切れたときは、桁 1 から始まる次の宣言までを壊れた範囲にします。エラーの無いファイルの結果は厳密モードと完全に同じです。
- 前処理では、見つからない `#include`・`#error`・閉じていない `#if` / コメント / 文字列を記録して続けます（組込みの前処理系のとき。外部の前処理系は従来どおり最初のエラーで止まります）。
- `--lenient` を付けると、C89 の書き方を Clang の寛容な段（`-ffreestanding -Wno-error=implicit-int -Wno-error=implicit-function-declaration -Wno-error=return-type -Wno-error=int-conversion -Wno-error=incompatible-pointer-types`）と同じだけ受理します: 暗黙の int（`main() { … }`、`static x;`、K&R の宣言の無い引数）、暗黙の関数宣言（`#include` の無い `printf(…)`）、関数の型に合わない `return`、`main` の戻り値・引数の型の検査をしない（freestanding）。付けないときは Clang 18 の既定どおりそれらを拒否します（`--strict` のとき「call to undeclared function 'g'; ISO C99 and later do not support implicit function declarations」など、Clang と同じ位置）。寛容モード（既定）は、暗黙の int と暗黙の関数宣言を切り落とさずに残します。Python からは `analyze_c_unit(…, lenient=True)`（[仕様書 §12.8](docs/specs/c-property-graph-spec.md)）。
- `--strict` を付けると従来どおり最初のエラーで失敗します（`[FAIL] x.c:3:16: unexpected ';'`）。`parse` コマンドは厳密のままです。エンジンは `initialize` の `strict`。`document/symbols` の応答には結果の配列のまま `errors` が付き、`document/errors` / `graph/build` の `errors` / `workspace/analyze` / `workspace/list` でも取れます。
- 検証は `tools/conformance/check_c_recovery.py` です。基準は「**寛容モードのグラフ = 切り出した範囲を寛容モードが置き換えたとおりに書き換えたファイルの、厳密モードのグラフ**」（Error ノードとそれに関する属性だけを除いて、全ノード・全辺・全属性で同一。壊れ方 3,000 件・括弧の崩れと切断 2,000 件・途中まで書いた状態 10,000 件以上の全件）に、壊した位置を含む最小の文との大きさの比較、ヘッダを消したファイルを Clang に通した回復が拾う関数を全部拾うこと、Clang が受理する全ファイルで厳密モードと同一であることを加えたものです。基準の詳細と結果は [仕様書 §13.4](docs/specs/c-property-graph-spec.md) と [docs/conformance/README.md](docs/conformance/README.md)。

### キャッシュ

グラフはディスクにキャッシュします（既定は Windows が `%LOCALAPPDATA%/orion-parser/cache`、それ以外が `~/.cache/orion-parser`。`ORION_CACHE_DIR` で変更）。ソース・取り込んだヘッダ・`-I`/`-D`・前処理系のどれかが変わると作り直します。

キャッシュフォルダは自分だけが書き込める場所に置いてください（他人が書ける場所を指すと、細工したファイルで解析結果を差し替えられます。読み込みはグラフの型以外を拒否しますが、信頼できない場所には置かないこと）。`ORION_CACHE_VERIFY=stat` にすると、更新時刻と大きさが変わらないファイルの内容の照合を省きます（既定は `hash` で毎回照合）。

### Tri-View（VS Code 拡張）の外部エンジンとして使う

`python -m orionparser.engine` が、Tri-View の外部エンジンの契約（JSON-RPC 2.0 over stdio）で動きます。`pip install -e .` で import できる状態にして、VS Code の設定に次を足します。

```jsonc
{
  "triview.engine.mode": "external",
  "triview.engine.command": ["-m", "orionparser.engine"],
  "triview.python.path": "C:/Python313/python.exe"   // バックスラッシュではなくスラッシュで書く
}
```

フローチャート・コールツリー・DFD・構造体関連図が、このエンジンの解析結果で表示されます。Tri-View の値域表示・到達条件・桁あふれの警告は Tri-View の内蔵解析の機能で、外部エンジンの図には付きません。

### 既知の制限

- **データフロー**は関数内の局所変数と引数が対象です。ポインタ経由の書き込みは追わず、アドレスを取られた変数に `address_taken` の印を付けます。
- **関数ポインタの候補**は、順序を見ない集合の解析です。同じ構造体型の別のオブジェクトの同名メンバ、配列の別の要素、共用体の別のメンバは区別しないので、実際には呼ばれない関数が候補に入ります（誤りではなく過大な候補）。逆に**漏れうる**のは、関数ポインタを含む領域を `char *` / `unsigned char *` のバイト列として写し、別の型で読み直す書き方（`void *` どうしの `memcpy` は、指す先の中身を写す扱いで追います）と、名前を書かずに関数のアドレスを得る書き方（`dlsym` は戻り値が外部のものなので `complete: false` になります）です。整数へキャストして戻す書き方は `complete: false` で、型の合う関数が `fallback` に入ります。解析していない外部関数が関数ポインタを呼ぶこと（`qsort` の比較関数など）は、その関数の引数を開いて表します。
- **`#if` の無効側**は、既定では範囲と条件だけを残し、中身は解析しません。`--all-variants` で無効側も解析できますが、上の「`#if` の全分岐」の制限があります。
- **意味検査はしません。** case 値の重複や宣言の食い違いなど、コンパイラが拒否する入力を受理することがあります。
- **マクロ由来**は、組込みのプリプロセッサでは記録から取ります。外部の前処理系と `.i` では、元の行にそのトークンの綴りがあるかどうかの推定になります。
- **組込みのプリプロセッサの既知の差**（GNU cpp との違い）: `#pragma once` は内容ではなくパスで同じファイルを判定します。生文字列の中の行継続、C90 モードの `#if 0` の中の `//` の後の `/*`、診断の桁の数え方に差があります。GNU cpp が `-pedantic` のときだけ出す警告（マクロ引数の中の指令など）は既定では出しません。それ以外の pedantic な違反は、GNU cpp の `-pedantic-errors` と同じくエラーにします。C++ は従来どおり外部の g++ で前処理します。
- **組込みターゲットは musl のヘッダです。** glibc 固有の宣言（`_GNU_SOURCE` で増える一部、`<sys/queue.h>` など musl に無いヘッダ）は取り込めず、`No such file or directory` になります。そのときは `orion-parser target make` で手元のターゲットを作ってください。組込みの `builtin:arm` は 32 ビット ARM の型の大きさと `char` の符号を表しますが、検証は前処理とグラフの照合までで、実機のコンパイラとの照合は Clang が `--target=arm-linux-musleabi` で受理するかまでです。
- **前処理済みの `.i` を渡した場合**、コマンドラインの `-D` や処理系の定義済みマクロに依る `#define` は復元できません。`.c` を直接渡すほうが正確です。
- **`#line` 指令**を使うファイルは、行番号とファイル名が指令の値のままになります。
- **寛容モードで飛ばした範囲の情報は他へ響きます**（これは正しい動作で、その範囲を空にしたファイルを厳密に解析した結果と一致します）: 飛ばした文に書かれていた `&x`（`address_taken`）・関数ポインタの代入（間接呼び出しの候補 `indirect`）・組込み関数や暗黙の関数の最初の使用位置は、その文が無い分だけ他のノードの属性に出ません。ファイル全体の波括弧が崩れていると、桁 1 から始まる行を宣言の始まりとみなして立ち直るので、本体が桁 1 から書かれている関数があると、そこで壊れた範囲が早く閉じます。関数の外に出た文は GNU の暗黙の int の宣言として読まれることがあります（`x = 0;` が変数 `x` の宣言になる）。
- **グラフ解析では GNU 拡張を受理します**（`__attribute__`、文式、暗黙の int など）。`parse` コマンドは厳密な C17 のままです。

## Python の統合グラフと図

Python のソースも、C と同じ枠組みの属性つきグラフにし、そこから図を出します。仕様は [docs/specs/python-property-graph-spec.md](docs/specs/python-property-graph-spec.md) にあります。

```bash
# 解析（関数・呼び出し・変数・シンボル）。既定で統合グラフから作る
orion-parser analyze app.py
orion-parser analyze src/                    # フォルダ: import をファイルをまたいで解決する
orion-parser analyze app.py --engine legacy  # 以前の解析（構文木を直接たどる方式）

# 図
orion-parser graph app.py --kind calltree   --symbol main       --format svg -o calltree.svg
orion-parser graph app.py --kind flowchart  --symbol Store.add  --format mermaid
orion-parser graph app.py --kind dfd        --symbol total      --format dot
orion-parser graph app.py --kind classgraph --format json
```

- **呼び出しは 3 種類に分けて出します。** 呼び先が 1 つに決まるものは「確定」、メソッド呼び出しのようにサブクラスで上書きされうるものは「候補」、受け手の型が分からないものは理由つきの「未解決」です。`globals()` への代入や `exec`、`from m import *` など、名前が実行時に差し替わりうるモジュールでは「確定」にしません。
- **`analyze` の出力の形は以前と同じです。** 行番号は実際の行になり（以前はすべて 0 でした）、`call_details`（確定・候補・未解決の別、呼び先、行と桁）などの項目が増えています。
- **フローチャート**は、例外の経路を点線で、`with` による例外の握りつぶしを破線で描きます。到達しない文は薄く表示します。どの文からでも起こりうる暗黙の例外の辺は既定では描かず、`show_implicit` で表示できます。
- **構文エラーのあるファイル**でも、エラーの箇所以外の構造と図が出ます。エラーは CPython と同じ位置・同じ文言で報告します。
- **GUI と VS Code 拡張**も、この統合グラフの結果を表示します。

### 一覧（Python）

C と同じ `list` コマンドが Python の `.py` ファイル・フォルダ（プロジェクト）でも動きます。言語は拡張子で決まり、`--lang python` で指定することもできます（`graph` と同じ決め方）。

```bash
orion-parser list app.py --kind functions                          # 関数・メソッド（引数、戻り値の注釈、デコレータ、async / generator）
orion-parser list src/ --kind classes --format csv -o classes.csv   # クラス（基底、メタクラス、デコレータ、メソッド数、クラス変数）
orion-parser list app.py --kind globals --format markdown           # モジュール直下の変数（代入された行、注釈）
orion-parser list src/ --kind imports --format tsv                  # import と from-import（別名、相対の段数、解決できたファイル）
orion-parser list src/ --kind calls                                 # 呼び出し（呼び出し元、呼び先、行、direct かどうか）
orion-parser list src/ --kind all --format json
```

- `--kind` は `functions` `classes` `globals` `imports` `calls` `all`。形式は `json`（既定）`csv` `tsv` `markdown`。C 専用の `macros` などと `-I` `-D` は Python ではエラーです。
- 名前・種類・ファイル・行・桁・参照回数・呼び出し元数・呼び先数の列は C の一覧と同じ名前です。種類ごとの列（`qualname` `params` `bases` `assigned_lines` `resolved_file` `direct` など）が後ろに付きます。
- Tri-View のエンジンの `workspace/list` も、`files` に `.py` を渡すと同じ行を返します（C と Python のファイルは混ぜられません）。
- CPython の `ast` と `symtable` との照合は `python tools/conformance/check_py_lists.py` です。仕様は [Python 仕様書](docs/specs/python-property-graph-spec.md) の 18 章。

### 既知の制限（Python）

- 呼び出しの解決は静的な範囲に限られます。受け手の型が分からない呼び出し、デコレータが別の関数を返す場合、`getattr` による呼び出しなどは「候補」か「未解決」になります。
- データフローは関数内の局所変数が対象です。大域変数・属性は、読み書きの箇所を名前解決の層で持ちます。
- 意味の検査は、CPython がコンパイル時に行う範囲（関数の外の `return` など）までです。型の検査はしません。

## プロジェクト構成

```
src/orionparser/
├── core/               # 言語非依存の基盤
│   ├── pipeline.py     # パイプライン基底クラス
│   ├── nodes.py        # AST ノード基底クラス
│   └── visitor.py      # Visitor パターン
├── languages/          # 言語別の実装
│   └── python/         # Python 解析
│       ├── lexer.py    # 字句解析 + INDENT/DEDENT + トークン変換
│       ├── parser.py   # LALR(1) 構文解析（PLY yacc）
│       ├── rules/      # 文法規則（6モジュール分割）
│       ├── preprocess/  # 前処理パイプライン（5ステージ）
│       └── comment_attacher.py  # コメント紐づけ
├── analysis/           # 高次解析
│   ├── call_tree.py    # コールツリー（NetworkX）
│   ├── data_flow.py    # データフロー（NetworkX）
│   └── symbols.py      # シンボル抽出
├── cli.py              # CLI エントリポイント
└── registry.py         # 言語レジストリ
```

## 開発

```bash
git clone https://github.com/KoyoYeager/orion-parser.git
cd orion-parser
pip install -e ".[dev]"
pytest
```

## ライセンス

orion-parser 本体は MIT です。

パッケージには、musl libc 1.2.5 の公式配布物（<https://musl.libc.org/releases/musl-1.2.5.tar.gz>、SHA-256 `a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4`）から `make install-headers` で生成した C ヘッダ（`src/orionparser/languages/c/builtin_targets/<arch>/sysroot/usr/include/`、アーキテクチャごとに 218 ファイル）を同梱しています。musl は MIT ライセンスで、著作権表示と許諾文は `src/orionparser/languages/c/builtin_targets/COPYRIGHT.musl`（musl の `COPYRIGHT` そのもの）にあります。同ファイルには、musl の実装（同梱しない）が由来する第三者の著作権表示も載っています。ヘッダの中に個別の著作権表示はありません。GCC の `stddef.h` などの GPL / GCC ランタイム例外つきのファイルは含みません。同梱物の作り方は `tools/conformance/make_builtin_targets.py` です。
