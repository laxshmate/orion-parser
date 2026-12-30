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

`.c` は前処理してからパースする。**既定は組込みの前処理系 `orion-cpp`**(`orionparser.languages.c.cpp`、Python だけで
動く。GNU cpp 11 と同じ出力: コーパス 429 本でバイト単位で同一、`check_c_preprocessor.py`)。外部の前処理系は環境変数
`ORION_CPP` で明示したときだけ使う。

| `ORION_CPP` | 使う前処理系(`preprocessor.name`) |
|---|---|
| 未設定 / `orion-cpp` | `orion-cpp`(版 = パッケージの版 + ターゲット設定の名前。例 `0.1.0 (target gnu-11.4-glibc-2.35)`) |
| `gnu-cpp` / `wsl-gnu-cpp` / `clang-E` | 従来の外部前処理系(PATH の `cpp` / WSL 内の `cpp` / `clang -E`) |
| それ以外 | そのコマンド行 |

- 明示した前処理系が使えなければ、他に切り替えず `PreprocessorNotFound` で失敗する。外部前処理系を自動で探すのは
  `select_external_preprocessor()`(`ORION_CPP` → gnu-cpp → wsl-gnu-cpp → clang-E。GNU cpp そのものが要る検査用)だけ。
- **ターゲット設定**(定義済みマクロ・システムヘッダの写し `sysroot/`・`__has_*` の値。`profile.json`)の探し方:
  `--target DIR` → 環境変数 `ORION_C_TARGET` → 置き場所(`%LOCALAPPDATA%/orion-parser/targets/<名前>`、Windows 以外は
  `~/.cache/orion-parser/targets/<名前>`、`ORION_TARGETS_DIR` で変更。複数あれば置き場所の `default` ファイルに書いた名前、
  無ければ名前順で最初)→ **組込みターゲット**(§3.1。置き場所に何も無いときだけ。`builtin:x86_64`)。`--target` /
  `ORION_C_TARGET` は `builtin:x86_64` / `builtin:arm` / `builtin:arm-hf` / `builtin:aarch64` も受ける。明示した場所に `profile.json` が無い、
  または知らない `builtin:` 名ならエラー。**ターゲットの設定は 1 つで足りる**(2026-12-12): clang のターゲット
  (`ORION_CLANG_TARGET`)だけを指定すると、置き場所のターゲットがその構成(x86_64 / arm / aarch64、定義済みマクロで判定)で
  なければ、clang のマクロがその三つ組と同じ組込みターゲットを使う(`arm-linux-musleabi` → `builtin:arm`。無ければ `TargetMismatch`: §12.22.15)。設定だけを指定すると、clang の
  ターゲットはその設定のもの(`clang_target`、無ければ構成の通常の triple。`targets.clang_target()`)。両方を指定して
  構成が違えば `TargetMismatch`(「… is a profile for x86_64, but ORION_CLANG_TARGET=… is arm」)で、CLI(終了コード 1)・
  API(`analyze_c_unit`)・`build_project`(どの単位より前)のどれでも失敗する(別の ABI の値で黙って解析しない)。パッケージに組込みターゲットも無い(壊れた導入)ときだけ、C17 が要求するマクロだけの最小設定で
  動き、`#include <…>` が見つからないときは位置つきで「ターゲット設定の作り方(`orion-parser target make`)と置き場所」を出す。
  外部前処理系には落とさない。
- ターゲット設定は `orion-parser target make [--out DIR]` で作る(GNU cpp が 1 回だけ要る: Windows では WSL)。
  `orion-parser target list` が置き場所・一覧・使っているものを出す。`tools/conformance/make_c_target.py` は同じ処理を
  コーパス用の置き場所(`C:/tmp/orion-c-corpus/target/gnu-11.4-glibc-2.35`)に向けて呼ぶ薄い入口。
- **GNU モードの正解役は `-pedantic-errors` を付けない GNU cpp**(2026-12-10、監査 audit4 を受けたユーザの決定): GNU モードの解析
  (`gnu_extensions=True`)の前処理はシステムヘッダ以外のエラーだけを止める。GCC の pedwarn(`#ifdef A junk`・`#endif junk` の
  「extra tokens」、マクロの異なる再定義 `"X" redefined` など)は GCC と同じく警告で、解析は続く。厳密モード
  (`gnu_extensions=False`)は `pedantic="clang"`(§12.1.3)で pedwarn もエラーにする。GCC が `-pedantic` のときだけ出す警告
  (マクロ引数の中の指令、C90 の空のマクロ引数、`#include_next is a GCC extension` など)は既定では出さない。
  `OrionCpp.preprocess(..., pedantic=True)` で GNU cpp の `-pedantic-errors` と完全に同じになる(マクロ展開で作られた
  `defined` の `this use of "defined" may not be portable` を含む。2026-12-10 追加)。
- **解析のエラーの位置**(両モード): 前処理系の診断(`Diagnostic`)の位置は GNU cpp と同じまま(check_c_preprocessor の比較対象)
  だが、解析が出すメッセージは clang の位置に置く(`clang_at`、§12.1.3 のエラー位置の規則): マクロ展開で作られた `defined`
  の誤り(`#define HAS(x) defined(x)` の `HAS(FEATURE_A)` で `FEATURE_A` が 1 に展開されたもの)は、その トークンの
  `SourceManager::getFileLoc`(引数から来たものは引数の中、置換リストから来たものは呼び出しのマクロ名)、閉じていない
  関数形式マクロの呼び出しはマクロ名の位置。
  `-U`/`-D` はコマンドラインの順に適用できる(`Preprocessor(options=[("D","X=1"),("U","Y")])`。`build_project` などは従来どおり
  全 `-U` → 全 `-D` で渡す)。行マーカーと `__FILE__` は wsl-gnu-cpp と同じ綴り(利用者のファイルは Windows のパス、
  ターゲットのシステムヘッダは `/usr/include/...`)。POSIX のホスト(Linux)では、利用者のファイルは `/` 区切りの
  そのホストのパスで綴る(GNU cpp をそのホストで動かしたときと同じ。`OrionCpp` が `path_style="posix-mnt"` を選ぶ)。
  `/mnt/<1 文字>/...` をドライブと読む動作は POSIX のホストでも残っている(既知の制限)。
- **`-std`** は前処理系の正式な入力(`Preprocessor(std=...)`、`OrionCpp.preprocess/run(standard=...)`)。受け付けるのは GCC 11 の
  C の綴り全部: `c89` `c90` `ansi` `iso9899:1990` `iso9899:199409` `c99` `c9x` `iso9899:1999` `c11` `c1x` `iso9899:2011` `c17` `c18`
  `iso9899:2017` `iso9899:2018` `c2x`、`gnu89` `gnu90` `gnu99` `gnu9x` `gnu11` `gnu1x` `gnu17` `gnu18` `gnu2x`(`cpp/std.py`)。
  違い(GCC 11 の lang_defaults と同じ、GNU cpp で全組合せを確認):
  - 三連文字は ISO の版だけ。gnu* では置き換えず `trigraph ??= ignored, use -trigraphs to enable` 警告(コメントの中は、行を
    つなぐ `??/` だけ)。
  - `//` コメント: c89 / iso9899:199409 ではエラー `C++ style comments are not allowed in ISO C90`(ファイルごとに 1 回、注記つき)。
    指令の中と `//*` では 2 つの `/`。gnu89 は `-pedantic` のときだけ pedwarn。
  - ダイグラフは c89 だけ無し。`p+` を含む pp-number は c89 / c94 で無し。拡張識別子(UCN・UTF-8)は c99 以降と gnu99 以降。
    `u""` `U""` `u8""` `u''` `U''` は c11 以降と gnu99 以降、`u8''` は c2x / gnu2x、GNU の生文字列 `R"x(...)x"` は gnu99 以降。
  - 定義済みマクロはターゲット設定の「版ごとの差分」(`std_predefined`。`__STDC_VERSION__`、`__STRICT_ANSI__`、gnu* の
    `linux` `unix`、`__GNUC_GNU_INLINE__`/`__GNUC_STDC_INLINE__`、`__STDC_UTF_16__`/`__STDC_UTF_32__` など)。最小設定では
    `__STDC_VERSION__` だけ版に合わせる。
  - gnu* では `F()`(`#define F(...) f(, ## __VA_ARGS__)`)の `,` が消える(GCC の規則。ISO の版では残る)。
  - `-pedantic` の警告: 可変長マクロ(C90)、名前つき可変長マクロ、`...` の引数の省略(gnu* 以外)、`__VA_OPT__`(gnu* 以外)、
    C90 の空の引数、`#if` の `long long`(C90)と 2 進定数(c2x 以外)、`$`(C90、1 回)、`#line` の範囲(C90 は 32767)、
    GCC 拡張の指令、`#if` のアサーション。
  - 知らない `-std` は c17 で続け、診断(`<command-line>` の警告)と、`OrionCpp` 経由なら stderr に 1 回出す。
- **拡張文字の識別子**: 識別子の中の `\uXXXX` / `\UXXXXXXXX` と UTF-8 の文字(C11 Annex D。`-pedantic` の c99 / gnu99 は C99
  Annex D)。出力(`Result.text`、`Token.text`)は GNU と同じく非 ASCII を全部 `\U000000e9` の形に書く(`\u0024` は `$`、
  `\u0040` はエラーつきで `@`)。`café` と `caf\u00e9` は同じマクロ名。`Token.spelling` は書いたままの綴り、`Token.name` は
  UTF-8 の識別子(`café`)。`#` の文字列化と `##` は書いたままの綴りを使う(GCC と同じ)。NFC でない識別子は警告。
- **探索パス**: `-iquote`(`quote_dirs`、`#include "..."` だけ。取り込み元のフォルダの次)、`-I`、`-isystem`、ターゲットの
  システムディレクトリ、`-idirafter`(`after_dirs`)の順。重複とシステムディレクトリと同じものは GCC と同じく除く。
  `#include_next` は全体の列の次から。`-imacros`(`imacros`)は -D/-U の後・`stdc-predef.h` と `-include` の前に読み、マクロだけ
  残す(トークンは出さない、行の変化は出す)。`OrionCpp.preprocess/run` と外部前処理系の `run` も `quote_dirs`・`after_dirs`・
  `imacros` を受ける。`#include "C:/..."` は native では見つかる(Windows の絶対パス)、`path_style="posix-mnt"` では GNU と
  同じく見つからない。
- **ターゲット設定の形式は版 2**(`profile.json` の `"format": 2`): 版ごとの定義済みマクロの差分、定義済みアサーション
  (`assertions`: `system=linux` など、make_target が既知の述語と cc1 の中の答えを `#if #pred(ans)` で確かめたもの)、
  大文字小文字だけが違うヘッダの対応表 `case_map`(Linux 上の正確な綴り → `sysroot-case/<n>/...` の実ファイル。sysroot 内の
  `#include` は大文字小文字を区別する: `<STDIO.H>` は見つからない。利用者のファイルは OS のまま)。make_target が書いた
  版 1 の設定は「作り直してください」の `TargetFormatError` で止まる(手で書いた `compiler` / `sysroot_files` の無い設定は
  そのまま読む)。
- **組込みターゲット(§3.1)**: ユーザのターゲットが 1 つも無く `--target` / `ORION_C_TARGET` も無いとき、パッケージに
  同梱した `builtin:x86_64` を使う。`OrionCpp.info()` は `"target": "builtin:x86_64"`、`"builtin_target": true`、
  選ばれた理由を述べる `"note"`(置き場所に何も無かったので組込みを使った、自分のターゲットの作り方)を持つ。
  `note` は `--target builtin:…` で明示したときは付かない。エンジンは initialize の `warnings` に `note` を足す。stderr には出さない。
  置き場所にターゲットがあれば、組込みは使われず結果は従来と同じ(`ORION_TARGETS_DIR` を空にしたときだけ組込みになる)。
- **ターゲット設定が無いとき**(パッケージにも組込みが無いとき): 最小の設定で動き、`OrionCpp` は stderr に 1 回だけ「no target profile: preprocessing with the
  minimal one (__GNUC__ and the like are not defined); to use the standard headers, make one with 'orion-parser target make'」
  を出す。`OrionCpp.info()` は `"target": "minimal"` と `"warning"`(同じ文)を持つ。
- 使った前処理系の名前と版を `ParseResult.stats["preprocessor"]`・`graph.graph["preprocessor"]`・`analyze` / `graph` の JSON に
  記録する(`orion-cpp` は `target` と `target_dir` も)。
- C++(`CppPipeline`)は従来どおり外部の `g++` 系(自作は C 専用)。`.i` は前処理済みとしてそのままパースする。
- **行マーカー**(`# 行 "名前" フラグ`): GNU cpp 11 の read_flag と include の表のとおり(不正なフラグは報告して適用、離れられない
  フラグ 2 は無視)。厳密モードは clang のとおり(§12.21.3 R14)。
- **診断**: GNU と同じ文言・位置。`#line` / 行マーカーの後は付け替えた名前と行(行は C の int: 4294967295 は -1)、
  `Diagnostic.path` / `physical_line` は実ファイルと物理行。マクロ展開中の診断(未終端の引数列、`defined` の誤り、`#` の
  文字列化の末尾の `\` など)は cpplib と同じく最後にファイルから読んだトークンの位置(`##` や組込みマクロの後は列 1)。
  `col` は物理行の文字の列、`display_col` は GCC 11 の列(タブは 8 の倍数、全角は 2)。
- **strict=False**(GNU cpp と同じく続ける): `#error` は診断に記録して続ける。見つからないヘッダ(GCC では致命エラー)と
  `#pragma GCC dependency` の見つからないファイルは記録して止まり、GNU が出すところまでの部分出力(最後の改行なし)を返す
  (`Diagnostic.fatal`)。`Result.errors` はエラーの有無、`Result.std` は使った版。既定の解析経路(`OrionCpp`、strict=True)は
  従来どおり最初のエラーで止まる(その前に pedwarn があればそれを先に報告する: GCC の -pedantic-errors の順)。
- **`#if`**: 0 除算はエラーを出して左の値で続ける(`#if -1 / 0u` は真、GNU と同じ)。`defined (X` などの誤りは偽。
  `#assert` / `#unassert` / `#if #pred(ans)` / `#if #pred` に対応(非推奨の警告つき)。
- **合成されたトークン**: `#` の文字列化の結果と組込みマクロ(`__LINE__` `__FILE__` `__COUNTER__` `__has_include(...)` ほか)の
  結果は `Token.flags` に `SYNTH`(= 256)。`##` の結果は従来どおり `PASTED`(= 128)。
- **GNU cpp との差は無い**(2026-12-11、監査 audit7。以前ここに書いていた 3 件は直した。比べ方は `check_c_preprocessor.py
  --cases`: `c_pp_cases/std/*.c` をすべての `-std=` と `-pedantic` の有無で GNU cpp 11 と比べる。足したケースは
  `std/c90_skip.c`・`std/raw_splice.c`・`std/raw_newline.c`):
  - C90 / C94(`c89` `c90` `ansi` `iso9899:199409`)の飛ばされた行の `//` は、cpplib と同じく 2 つの `/`。その後ろの `/*` は
    次の行へ続くコメントを始める(その間の指令は見えない。閉じなければ `unterminated comment`)。後ろの閉じない `"` / `'` は
    警告。GNU89 の `-pedantic` の「C++ style comments are not allowed in ISO C90」は、飛ばされた行でもファイルの最初の `//` に出す。
  - GNU の生文字列(`gnu99` 以降)の中の行継続と三連文字は元に戻す(cpplib の lex_raw_string が段階 1・2 を戻す)。中の三連文字に
    警告は出さない。複数行の生文字列の後の行の数え方も GNU cpp と同じ(出力に余分な空行を入れない)。
  - `#pragma once` / `#import`: GNU モードでは、once の付いた別のファイルで大きさ・更新時刻(秒)・中身が同じものは同じファイル
    (cpplib の should_stack_file: 複製もハードリンクも読み直さない)。厳密モード(clang)はパスで別のファイル
    (clang 18 は Windows のハードリンクも別に読む。どちらも実行して確かめた)。
  - `#include "C:/..."` は native のパスの扱いでは見つかる(Windows の利用者向けの仕様)。正解役と比べる設定(`path_style=
    "posix-mnt"`)では GNU と同じく見つからない。

### 3.1 組込みターゲット(パッケージに同梱)

pip で入れただけ(GCC も WSL も無い PC)で `#include <stdio.h>` を含む `.c` を解析できるように、
`src/orionparser/languages/c/builtin_targets/` に 3 つのターゲット設定(形式 2。`profile.json` + `sysroot/usr/include/`)を同梱する
(`builtin:aarch64` は 2026-12-11、監査 audit8 で追加: §12.21.1。**`builtin:arm-hf` は 2026-12-12、監査 audit9 で追加: 4 つ目、§12.22.10 S2**)。

| 名前 | 型の大きさ | 素の `char` / `wchar_t` | 備考 |
|---|---|---|---|
| `builtin:x86_64`(既定) | LP64: `long` `void *` 8、`long double` 16 | 符号あり / int | `clang --target=x86_64-linux-musl` |
| `builtin:arm` | ILP32: `long` `void *` 4、`long long` `double` は 8 整列、`long double` 8 | **符号なし** / unsigned int | `clang --target=arm-linux-musleabi`(32 ビット ARM EABI、ARMv4T: インラインの不可分操作は無し) |
| `builtin:aarch64` | LP64: `long` `void *` 8、`long double` 16(IEEE binary128)、`__builtin_va_list` 32 / 8 | **符号なし** / unsigned int | `clang --target=aarch64-linux-musl`(AArch64 Linux。`aarch64-linux-gnu` とのマクロの差は `__NO_MATH_ERRNO__` だけで、その三つ組の解析では消す: §12.22.15) |
| `builtin:arm-hf` | `builtin:arm` と同じ(ILP32) | 符号なし / unsigned int | `clang --target=arm-linux-gnueabihf`(ハードフロートの ARM EABI、既定の CPU は ARMv6KZ + VFP2: `__ARM_PCS_VFP` `__ARM_ARCH 6`、不可分操作はインライン、`__bf16` が使える)。ヘッダは `builtin:arm` のもの(`"sysroot": "../arm/sysroot"`) |

- **ヘッダ**: musl libc 1.2.5(MIT)。公式の配布物 `https://musl.libc.org/releases/musl-1.2.5.tar.gz`(SHA-256
  `a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4`)から `make ARCH=<arch> install-headers` で生成した
  もの(`bits/alltypes.h` などアーキテクチャ別の部分を含む。各 218 ファイル、約 460 KB)。musl は `stddef.h` `stdarg.h`
  `limits.h` `float.h` も自前で持つので、GCC / Clang のヘッダは 1 つも入れない。著作権表示と許諾文は
  `builtin_targets/COPYRIGHT.musl`。作り方は `tools/conformance/make_builtin_targets.py`(WSL の gcc と make、clang が 1 回だけ要る)。
- **定義済みマクロ**: `clang --target=<triple> -dM -E -std=<版> -x c -` の出力から、Clang 専用の名前(`__clang__` `__clang_*`
  `__CLANG_ATOMIC_*` `__llvm__` `__FPCLASS_*` `__FLT16_*` など)を除いたもの。版ごとの差分(`std_predefined`)も同じ方法で、
  GCC 11 の版名(`c89` `iso9899:199409` `c99` … `gnu2x`)を Clang 18 に渡して求める。`__GNUC__` は 4、`__GNUC_MINOR__` 2、
  `__GNUC_PATCHLEVEL__` 1(Clang が自分で名乗る値であり、適合検証が `.i` を作るときに強制している値と同じ。GNU 拡張は受け付け、
  新しい GCC 専用の書き方には進まない)。`__VERSION__` は組込みであることを書いた文字列。`__has_feature` `__has_extension` は
  GNU cpp と同じく定義しない(SQLite は無ければ 0 と定義する)。`__has_attribute` `__has_builtin` の表はヘッダと
  コーパスで使われる名前を GNU cpp 11 で引いたもの(x86 専用の `__builtin_ia32_*` は arm から除く)。
  **決めたこと(2026-12-10、監査 audit4 の x31 x32 x33 p04)**: 前処理の正解役は GNU cpp 11(上の決定)なので、clang だけの
  特徴検査(`__has_feature` `__has_extension` `__is_identifier` …)は定義せず、`__has_builtin` `__has_attribute`
  `__has_c_attribute` の値と書き方は GCC 11 に従う(GCC は被演算子をマクロ展開する: `__has_builtin(__has_builtin)` は
  `missing '(' after "__has_builtin"`、C17 の `gnu::packed` は 1 つの被演算子にならない)。clang の名前の比較(clang の前処理)
  とはここで食い違う(`#if defined(__has_feature)` の枝が逆になる)。厳密モード(`pedantic="clang"`)だけは受理を
  clang -pedantic-errors に合わせ、被演算子をマクロ展開せず(`__has_builtin(__has_builtin)` は 0)、`gnu::x` を 1 つの被演算子と
  読む(値は GNU 属性 `x` の表、他の名前空間は 0)。``#include LT NAME GT`` のヘッダ名の綴りも GNU モードは GCC
  (`<stddef.h>`)、厳密モードは clang(`' stddef.h '`: マクロ展開の最初のトークンはマクロ名の前の空白を受け継ぎ、閉じる `>` の前の
  空白も残る)。`stdc-predef.h` は musl のもの
  (`pre_include`)。アサーションは `system=linux` `system=unix` `system=posix` と `cpu` / `machine`(`x86_64` / `arm`)。
- **型の配置**(`type_layout`)と文字の型(`types`)はターゲットに合わせてある。グラフの整数定数式の素の `char` はターゲットの
  `types.char_signed`、`wchar_t`(`L'a'` の型と値、`L"…"` の要素)は `types.wchar_signed` に従う(`c_constant.Evaluator(
  char_signed=…, wchar_signed=…)`)。`size_t` / `ptrdiff_t` は int がポインタと同じ幅なら unsigned int / int、そうでなければ
  unsigned long / long。`__atomic_always_lock_free` のインラインの最大幅は定義済みマクロから(`target.max_atomic_inline`)。
  `__float128` は x86-64 だけ、`__int128`(と `__int128_t` / `__uint128_t`)は 64 ビットのターゲットだけ(§12.21.1)。
- **選ばれ方**は §3 のとおり: 明示指定と置き場所のターゲットが先で、何も無いときだけ `builtin:x86_64`。
  `ORION_CLANG_TARGET` を指定して設定を指定しなければ、**定義済みマクロが clang のその三つ組のものと同じになる組込み**(`__NO_MATH_ERRNO__` は三つ組の値に合わせる)だけを使い、
  無ければ `TargetMismatch`(4 つの組込みすべて。2026-12-23、§12.22.15。表は clang から生成した `languages/c/builtin_triples.py`)。
  置き場所の設定は先に見る: 構成が同じなら使う。ARM は CPU の版と浮動小数点 ABI も合わせる(§12.22.13 C1): 三つ組と ABI(`hf`)が同じで、
  三つ組が版(`armv7` など)を書くなら `__ARM_ARCH` も同じときだけ使い、違えば三つ組の組込み。
  名前で指定した設定の扱いは §12.22.15 と §12.22.18(組込みを名前で指定しても、Orion が知らない構成の三つ組では `TargetMismatch`)。
  構成で決まることは、三つ組があればその構成、無ければ選ばれた設定の構成で決める(`targets.target_arch`、§12.22.18)。`--target` は `ORION_C_TARGET` と同じく前後の空白を除く。使ったことは
  `preprocessor`(`target` `builtin_target` `note`)とエンジンの `warnings` に出る。`orion-parser target list` は組込みも並べる。
- **検証**(2026-12-08、`tools/conformance/fetch_c_corpus.py derive --target builtin:<名前>` で同じソースの別の根を作り、
  GNU cpp に `-E -std=c17 -undef -nostdinc -isystem <同梱ヘッダ> -include predef.h`(predef.h = 組込みの定義済みマクロ)を
  させた `.i` を作り、Clang(`--target=<triple>`)の AST を正解にする): コーパス(zlib 15、c-testsuite 220、Lua 34、SQLite 2、
  Tri-View のサンプル 13 = 284 ファイル)を Clang 自身(自分の前処理)も両ターゲットで全部受理する。`check_c_graph.py --from-source
  --target builtin:x86_64`(`ORION_TARGETS_DIR` を空にして組込みで前処理)の不一致は 0、`--target builtin:arm` も 0(282 ファイル。
  SQLite は x86_64 のみ)。`check_c_preprocessor.py --target builtin:<名前>` の GNU cpp との差(トークン列・行の帰属・本文・診断)は
  0。arm の検証で、musl の 32 ビット版が使う `__typeof__(time) time __asm__("__time64");`(`__REDIR`)が変数宣言に
  なって `time` の呼び出しが外れる不具合が見つかり、同名の関数の `__typeof__` による再宣言は関数そのものとして扱うよう直した。

## 4. 元ソースへの対応づけ(source_map)

**由来の方式**: 組込みの前処理系で `.c` を解析したときは、ノードの位置・マクロ・条件・取り込みを前処理系の**記録**から取る
(`graph.graph["provenance"] = "recorded"`、各ノードにも `provenance`)。外部前処理系と `.i` 入力では従来の**推定**
(以下 4.1〜4.5、`provenance: "inferred"`)。記録の方式の内容は §12.13。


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
| `Ope` | 演算子 1 つ | `type`(`Assign`/`Binary`/`Unary`/`Ternary`/`Cast`/`Sizeof`/`Alignof`/`Index`/`Member`/`Comma`/`Generic`/`CompoundLiteral`/`Builtin`/`StaticAssert`), `name`(`+`, `->`, `+=` など), `prefix` |
| `Call` | 関数呼び出し | `callee_name`, `resolved`(`direct`/`funcptr`/`external`/`builtin`/`implicit`/`unknown`), `reason` |
| `Use` | 識別子の使用 | `name`, `access`(`read`/`write`/`readwrite`/`addr`/`call`) |
| `Num` | 数値・文字定数 | `raw`, `value`(解けたときだけ) |
| `Str` | 文字列 | `raw` |
| `Init` | 初期化子の並び・指示子 | `type`(`list`/`field`/`index`), `name` |
| `Unresolved` | 解決できなかった対象 | `name`, `what`(`callee`/`type`/`symbol`), `reason` |
| `Entry` / `Exit` | 関数の入口・出口(cfg 用) | — |
| `Error` | 寛容モードで解析できなかった範囲(§13) | `stage`, `granularity`, `message`, `end_col`, `spelling`, `function` |
| `Asm` | GNU の asm 文・ファイルスコープの asm(§12.1.2) | `type`(`statement`/`file`), `keyword`, `qualifiers`, `basic`, `template`, `outputs`, `inputs`, `clobbers`, `labels` |

## 6. 辺

辺は `layer` 属性で層を分ける。同じ 2 ノード間に複数の層の辺があってよい(MultiDiGraph)。

| layer | 向き | 意味 | 属性 |
|---|---|---|---|
| `ast` | 親 → 子 | 構文上の包含 | `role`(`lhs`/`rhs`/`operand`/`cond`/`then`/`else`/`init`/`update`/`body`/`arg`/`callee`/`base`/`index`/`member`/`value`/`param`/`item`/`decl`/`size`/`width`/`message`), `index`(並び順)。asm 文の被演算子は `output`/`input`(§12.1.2) |
| `cfg` | 先 → 後 | 実行順(文の単位) | `branch`(`flow`/`true`/`false`/`case`/`default`/`fallthrough`/`loop-back`/`break`/`continue`/`goto`/`return`) |
| `ref` | Use → Var/Func | 名前解決 | `access` |
| `dfg` | 定義 → 使用 | 到達定義 | `var`(Var ノードの ID) |
| `call` | Call → Func/Unresolved | 呼び出し | `certainty`(`direct`=解決できた / `candidate`=関数ポインタの候補 / `unresolved`=Unresolved へ), `via`(関数ポインタ変数の名前), 間接呼び出しの候補には `resolution`(`indirect`)・`complete`・`evidence`(§6.4) |
| `type` | Var/Func/Type/Ope → Type/Unresolved | 型の参照 | `relation`(`of`/`pointer-to`/`array-of`/`member`/`alias`/`returns`/`unresolved`) |
| `include` | File → File | 取り込み | `line` |

### 6.1 名前解決と呼び出し

- スコープ: ファイル → 関数(引数)→ ブロック。内側が外側を隠す。タグ(struct/union/enum)とラベルは別の名前空間。
- `Call` の `resolved`:
  - `direct`: 呼び先が識別子で、関数の宣言または定義に解決した。`call` 辺の `certainty=direct`。
  - `builtin`: 宣言の無い `__builtin_` 始まりの名前。
  - `funcptr`: 呼び先が変数・引数・メンバ・式。**直接呼び出しには数えない。** 呼び先の候補の集合を §6.4 の
    解析で求め、関数ごとに `certainty=candidate`・`resolution=indirect` の辺を張る(翻訳単位をまたぐ)。
    候補が無ければ `Unresolved`(`reason` に「関数ポインタの代入元が見つからない」など)。
  - `external`: 宣言はあるが定義がこの解析範囲に無い。辺は宣言の Func へ張る(`is_definition=False`)。
  - `implicit`: 呼び先が識別子で、呼び出しの時点で宣言が見えない(C89 の暗黙の関数宣言 `int 名前()`。clang は寛容な
    設定で暗黙の FunctionDecl を作る)。翻訳単位の後ろ(またはブロック内の `extern`)にその名前の関数の宣言・定義が
    あれば、その Func へ `certainty=direct` の辺を張り、Call に `declared_later=True` を付ける(`zz(); { extern int zz(void);
    zz(); }` の 2 つの呼び出しは同じ Func へ)。翻訳単位のどこにも無いときは、clang と同じく暗黙の宣言の Func
    (`implicit=True`、`is_definition=False`、`type="int ()"`、`ret_type="int"`。位置は最初の呼び出しの名前 = clang の
    暗黙の FunctionDecl の loc、ID は宣言と同じ `パス::名前`)を 1 つ作り、その名前の暗黙の呼び出しはすべてそれを指す
    (`certainty=direct`、Use の `ref` も。Call は `resolved=implicit`、`reason=宣言が無い (暗黙の関数宣言)` のまま)。
    clang の暗黙の宣言そのもの(Sema::ImplicitlyDefineFunction: その名前の宣言が見えない最も内側のブロックごとに 1 つ、
    そのブロックで最初の呼び出しの名前の位置)は、宣言が後にある場合も含めて Func の `implicit_at`(`{file, line, col}`
    の並び)に記録する(監査の名前の比較は clang の暗黙の FunctionDecl の位置とこれを突き合わせる)。
    プロジェクト結合(§7)では Func が名前で他のファイルの外部結合の定義と一つになり、Call に `linked=True`。図(§8)
    では暗黙の Func は ghost(理由「宣言が無い (暗黙の関数宣言)」)、呼び出しの辺は未解決の点線のまま(解決していない)。
    CLI の `--call-tree` の `call_details` でも暗黙の Func への辺は `certainty=unresolved`(`calls` には入れない)。
    全分岐のグラフ(§12.12)の比較では、暗黙の Func は Unresolved と同じく枝の外のノードに数えない。
    2026-12-11(監査 audit5 のオーケストレータの裁定)まではこの場合 `Unresolved`(`what=callee`)だった。
    寛容モード(§13、CLI の既定)も同じ扱い: §12.17 A のとおり暗黙の関数宣言を受理するのは clang の寛容な段に
    当たる解析だけで、clang はそこで暗黙の FunctionDecl を作る(エラーを報告して回復するときも同じ)。宣言されていない
    呼び出し以外の識別子(`Unresolved(what=symbol)`)は clang も宣言を作らないので従来どおり。
  - `unknown`: 呼び先の識別子が関数でもオブジェクトでもないものに束縛されている(clang が受理する入力では出ない)。
  - 関数ポインタで候補が無いときの Unresolved への辺も `certainty=unresolved`。
- 「直接呼び出し」とは、呼び先が識別子で、オブジェクト(変数・引数)に束縛されていない Call、つまり `resolved` が
  `direct`/`external`/`builtin`/`implicit` のものをいう。(呼び出し元の関数名, 呼び先名)を並べたものが直接呼び出しの辺で、
  clang との突き合わせ(§11)はこの定義で行う。呼び先名は、`implicit` では Unresolved の `name`、それ以外は `call` 辺
  (`certainty=direct`)の先の Func の `name`(`implicit` で Func が無いときは Unresolved の `name`)。CLI `analyze` の
  `calls` は Func に解決できたもの(`direct`/`external`/`builtin`)だけで、`call_details` に `certainty` つきで全部を出す。

### 6.4 関数ポインタ経由の呼び先(間接呼び出し)

実装は `graph/c_flow.py`(ビルダが値の流れの事実を集める)と `graph/c_indirect.py`(解く)。事実は
`g.graph["fp_ir"]`(キャッシュと結合の対象。`GRAPH_SCHEMA_VERSION` は 5)に入り、翻訳単位ごとに解いたあと、
`merge_graphs` が事実を結合して解き直す(`resolve_indirect` は何度呼んでも同じ結果)。

**解き方(文の順序を見ない集合の解析)**
- 値は「関数のアドレス」「入れ物のアドレス」「入れ物の中身」「未知」の集合。入れ物は、変数(局所・大域・引数)、
  関数の戻り値、引数の位置(関数 + 番号)、構造体のメンバ(構造体の型 + メンバ名で 1 つ。共用体のメンバは全部で
  1 つ)、配列(要素の全体で 1 つ)、`*p` / `p[i]` の読み取り、複合リテラルの実体、ヒープ(`malloc` の返す領域)。
- 流れの元: `p = f` / `p = &f`、初期化子(位置・指示・範囲指示・入れ子・配列・複合リテラル)、`return`、
  代入、`?:`(GNU `?:` も)、`,`、キャスト(関数ポインタ ⇄ `void *` ⇄ 別の関数ポインタ型)、文式、`&x`・配列の
  ポインタへの変換(ポインタのポインタ: `*pp = f`、出力引数、`fill(table)`)、実引数 → 仮引数、戻り値 → 呼び元。
- 間接呼び出しの呼び先の集合が増えるたびに、その呼び出しの実引数を呼び先の仮引数へ、呼び先の戻り値を呼び出しの
  値へつなぐ(解きながら呼び先を増やす)。直接呼び出しも同じ規則で引数・戻り値をつなぐ(定義がある関数だけ)。
- 関数の値は「オブジェクトへのポインタ」(`T *`、`T` が `void`・関数・ポインタ以外)の入れ物には入らない
  (`TString *` の変数に `lua_CFunction` は入らない。共用体のメンバは例外)。

**`complete`(集合が閉じているか)** 呼び先の式の値に「未知」が混ざりうるときは `complete=False` で、理由は
`Call.indirect["reasons"]`(`model.WHY_*`):
| 理由 | 起きる場所 |
|---|---|
| 整数からポインタへのキャスト | `(fn_t)raw`(`0` `1` `-1` の定数は `SIG_DFL` `SIG_IGN` `SIG_ERR` として除く) |
| 可変長引数から取り出した値 | `va_arg` |
| 解析していない外部関数の戻り値 | 定義の無い関数が返す `void *`・関数ポインタ・ポインタのポインタ(`signal` の戻り値、`dlsym`)。`malloc` 系はヒープ、`bsearch` などは引数の指す先 |
| 解析していない外部関数へ渡した領域 | 定義の無い関数へ構造体のアドレス(または関数ポインタを持つ入れ物のアドレス)を渡した。その構造体のメンバ(と、メンバが指す構造体)は未知。`printf` `memset` `qsort` など書き込まない既知の関数と、同じ構造体型どうしの `memcpy` は除く |
| 外部から呼ばれる関数の引数 | 外部の関数に渡された(`qsort` `signal` `atexit` `sigaction` の構造体など)関数の引数。**`main` の無い解析では、`static` でない関数すべて** |
| 解析範囲に定義が無い外部変数 | 宣言だけの大域変数 |
| asm 文の出力 | asm 文の出力の被演算子(`"=r"(p)` の `p`。asm が何を書くかは分からない) |
`complete=True` で候補が 0 件なら、解析範囲では何も代入されていない(`Unresolved` の辺を従来どおり張る)。

**予備の候補(`fallback`)** `complete=False` の呼び出しには、アドレスを取られた(関数名を呼び先以外の位置に書いた、
または外部へ渡った、`main` の無い解析では外部リンケージの)関数のうち、引数の数(`f()` と可変長は任意)と戻り値の
種類(整数 / float / double / ポインタ / 構造体 / void)が合うもの全部を `Call.indirect["fallback"]`(Func の ID の
列)に入れる。`complete=True` では空。

**辺と属性** 呼び出しごとに、候補の関数へ `layer=call`・`certainty=candidate`・`via`(呼び先の式が読む変数・メンバの
名前、従来と同じ)・`resolution=indirect`・`complete`・`evidence`(その関数のアドレスを書いた位置 `file:line` の
カンマ区切り)を張る。Call には `indirect = {complete, reasons, candidates, fallback}` が付く(間接呼び出しの Call だけ)。
`g.graph["indirect"]` に `whole_program`(`main` を定義していれば True)・件数・`address_taken`・`escaped`。
直接呼び出しの辺と属性、`resolved`、`reason`(候補が無いときの従来の値)は変えない。
従来の `certainty=candidate` の辺(変数の名前だけで引いた集合)は、この解析の結果に置き換えた(属性が増えた)。

**図** コールツリーの辺は間接のとき `type=call-indirect`・`certainty=candidate`・`resolution=indirect`・`complete`
(False のときは `note` に理由)を持つ。破線(Mermaid `-.->`、DOT `style=dashed`、SVG `stroke-dasharray`)で、
`complete=False` のラベルに「(候補は不完全)」を足す(SVG は `data-complete="false"`)。`warnings` には閉じていない
呼び出しごとに info 1 件(理由と予備の候補の数)。CLI の `analyze` の `call_tree.calls` には、既存の要素のあとに
`[呼び元, 呼び先, "indirect"]` が付き、`call_details` の候補には `resolution` と `complete` が付く。

**限界(分かっているもの)** 構造体のメンバは型ごとに 1 つなので、同じ型の別オブジェクトの `cb` は混ざる(過大な
候補。誤りではない)。`char *` のバイト列として写され、別の型で読み直された関数ポインタは追えない(漏れうる)。
`memcpy` / `memmove` は、写し先・写し元が `void *` やポインタの配列なら指す先の中身を写す扱い、同じ構造体型どうしなら
メンバが型ごとなので何もしない、型の違う構造体へなら写し先のメンバを未知にする。`complete=True` は「解析範囲の外部からの流入が無い」という意味で、`main` のある解析範囲が実行される
全体であることを前提にする。検証は `tools/conformance/check_c_indirect_calls.py`(§11)。

### 6.2 cfg

文(式文・宣言・Sel・Loop・Jump・Label)を節点とし、関数ごとに `Entry` から `Exit` までをつなぐ。

- `if`: 条件から `true`/`false`。`else` が無ければ `false` は次の文へ。
- `switch`: 条件から各 `case`/`default` へ `case`/`default`。`break` で抜けない `case` の末尾は次の
  `case` へ `fallthrough`。`default` が無ければ条件から次の文へ `default`。
- ループ: 条件から本体へ `true`、抜ける先へ `false`、本体末尾から条件(for は更新式)へ `loop-back`。
- `goto`: ラベルへ `goto`。`return`: `Exit` へ `return`。
- asm 文(`Asm`)は文の節点。`asm goto` は書かれた各ラベルへ `goto`、次の文へ `flow`(落ちる道)。
- **clang の CFG に合わせる**(2026-12-10、監査 audit4 を受けたユーザの決定。比較は `cfgcmp.py`: clang `-analyze
  -analyzer-checker=debug.DumpCFG` の到達関係と、印の関数の呼び出しで比べる):
  - noreturn の関数の呼び出し(`_Noreturn`、`__attribute__((noreturn))`、noreturn のライブラリ組込み `exit` `abort` `_Exit`
    `longjmp`、組込み `__builtin_trap` `__builtin_unreachable` `__builtin_abort` `__builtin_longjmp`、`__builtin_assume(0)`)を
    必ず評価する文(式文・宣言の初期化子・条件)は、次の文へ進まず `Exit` へ枝 `noreturn`。`?:` の枝・`&&` `||` の右辺の中に
    だけある呼び出しは、次の文への辺に加えて `Exit` へ `noreturn`(その道でだけ戻らない)。`quick_exit` `_longjmp`
    `siglongjmp` は属性が無ければ戻る(clang の Builtins.def と同じ)。
  - **noreturn かどうかは clang の `CFGBuilder::VisitCallExpr` の規則**(2026-12-11、監査 audit7 R4。以前の「関数ポインタ経由の
    呼び出しは対象外(clang も同じ)」は誤りだった): 次のどちらかなら noreturn。
    1. **呼び先の式の型**が noreturn の関数型へのポインタ(`getFunctionExtInfo(calleeType).getNoReturn()`)。型の noreturn は
       GNU の `noreturn` 属性(`__attribute__((noreturn))`、宣言の先頭か宣言子の名前の直後の `[[gnu::noreturn]]`)が付ける。
       clang の SemaType と同じく、宣言の属性(指定子の中・宣言子の後ろ)は宣言子の中の**名前に最も近い関数の部分**へ、無ければ
       指定子の型を(ポインタをたどって)関数型まで下りて付く。ポインタの部分に書いたものはそのポインタの先の関数型へ。
       したがって `typedef void nr_fn(void) __attribute__((noreturn)); extern nr_fn stop;` の `stop()` / `(*stop)()`、
       `void (*fp)(void) __attribute__((noreturn));` の `fp()`、構造体のメンバ `ops.fail()`、引数、`((nr_t *)plain)()`
       (キャストの型)、`(c ? nr1 : nr2)()`(条件演算子の合成型は**両方**が noreturn のときだけ noreturn。再宣言の合成は
       どちらかが noreturn なら noreturn)、`getnr()()` はすべて noreturn。宣言子の部分(`void (*p)(void) [[gnu::noreturn]]`)に
       書いた `[[gnu::…]]` は clang と同じく無視(警告)。
    2. **直接の呼び先**(clang の `Expr::getReferencedDeclOfCallee`: 括弧・`__extension__`・選ばれた `_Generic` の項と
       `__builtin_choose_expr` の側・暗黙の変換・`*`・`&` を通した先の関数)が、その呼び出しの時点で noreturn
       (`FunctionDecl::isNoReturn`: `_Noreturn`、`[[noreturn]]`、`[[_Noreturn]]`、型の noreturn、noreturn のライブラリ組込み)。
       `(*c11fn)()`・`(&c11fn)()`・`(__extension__ c11fn)()` は noreturn、`((void (*)(void))c11fn)()`(明示のキャスト)と
       `(c ? c11fn : c11fn)()`(`_Noreturn` は宣言の属性で型に無い)は noreturn でない。後から noreturn で再宣言した関数は、
       それより前の呼び出しでは戻る。
    型の noreturn は全型(§12.17.1 の `("f", …, True)`)が持ち、型の綴りは clang と同じ `void (*)(void) __attribute__((noreturn))`。
    noreturn の関数型へのポインタを、noreturn でない同じ型の関数で初期化・代入するのは clang の
    `IsFunctionConversion` による incompatible-function-pointer-types(DefaultError、寛容な段以外ではエラー)。
  - clang の `CFGBuilder::tryEvaluateBool` が分かる条件の `if`・`while`・`do`・`for` は、取られない側へ辺を張らない(clang は
    その後続を unreachable にする)。分かる条件は clang の評価器(`Expr::EvaluateAsBooleanCondition`、整数定数式より広い
    畳み込み)と tryEvaluateBool の特別扱い(`0 && x` `1 || x` `x && 0` `x || 1`、`x * 0` `x & 0`、`checkIncorrect*Operator`
    の恒真・恒偽: `x < 2 && x > 5`、`(x & 8) == 4`、`(a < b) < 2`、`x || !x`、`x | 4`)。畳み込みは §12.18。定数の
    `switch`(`EvaluateAsRValue` で整数に畳めるもの)は値の合う `case`(無ければ `default`)にだけ辺を張る。`for (;;)` は従来どおり `false` 無し。
  - ループ条件の中の GNU 文式の文は、戻り辺(`loop-back`・`continue`)でもう一度通る(以前は初回だけ)。
  - 文単位の節点なので、式の中の分岐(`c1() ? s2() : s3();` の `?:`、`0 && c1()` の右辺が評価されないこと、条件の途中の
    noreturn 呼び出しの後ろが評価されないこと)は表さない(clang の CFG は式の途中でブロックを分ける)。
- `complexity`(循環的複雑度)= 分岐点の数 + 1。分岐点は `if`・`case`・`for`・`while`・`do`・`?:`(GNU の `a ?: b` を含む)・
  `&&`・`||` の書かれた数(構文の数え方。定数条件で刈った辺や noreturn は数に影響しない)。`asm goto` は `goto` と同じく分岐点に
  数えない(2026-12-10 まではラベルの数を足していた。clang の AST の数え方 = `cfgcmp.py` の正解に合わせた)。

### 6.3 dfg

関数ごとに cfg 上で到達定義を解く。`Entry` から cfg で到達できる文だけが加わる(clang の CFG は到達できないブロックを
落とす: `return` の後ろ・noreturn の呼び出しの後ろ・刈った枝の中の定義はどの読みにも届かない。2026-12-11、監査 audit5)。
定義は、代入(複合代入・`++`/`--` を含む)・初期化・引数。`static` の局所変数の
初期化子は定義にしない(プログラムの開始前に 1 度だけ実行される。呼び出しの入口ではそれまでの呼び出しの値が届く。2026-12-10)。
アドレスを取られた変数(`&x`)と、ポインタ経由の書き込みは追わない。その変数の Var に `address_taken=True` を付け、
dfg が不完全であることを示す。大域変数の関数をまたぐ流れは、Var への `ref` 辺(`access`)で表す。

## 7. 複数ファイルの結合

翻訳単位ごとにグラフを作り、結合する(`orionparser.graph.project`)。

- 外部結合を持つ同名の Func/Var は、定義のノードを代表にして宣言からの `ref`/`call`/`ast`/`type` 辺を付け替える。
  他の翻訳単位で定義された呼び先への `external` の Call は `direct` に直す。
- 暫定定義(`int x;`、`tentative=True`)は、初期化子つきの定義があればそれに、無ければ最初の暫定定義にまとめる。
- 呼び先の決め方(リンカに合わせた 1 つの規則。`merge_graphs` の docstring・`check_c_project.py` の正解側と同じ):
  1. 呼び出し元の翻訳単位に内部結合(どれかの宣言が `static`)の定義があればそれ。
  2. その単位の定義がインライン定義(C17 6.7.4p7: ファイルスコープの宣言がすべて `inline` で `extern` が無い。
     `inline_definition=True`)なら、プロジェクトに外部定義があればそれ、無ければ自分のインライン定義。
     インライン定義は外部定義とまとめず、その単位の別ノードに残す(本体が別の定義に付かないように)。
     `__attribute__((gnu_inline))`(GNU89 の inline)があれば、定義が `extern inline` で `extern` の無い `inline` の宣言が
     1 つも無いときだけインライン定義、ほかは外部定義(clang の isInlineDefinitionExternallyVisible。§12.21.3 R23)。
  3. 強い(weak でない)外部定義: 呼び出し元の単位に定義があればそれ、無ければ最初の定義。2 つ以上の場所(file:line)に
     あれば ODR 違反として定義をすべて別ノードに残し、`g.graph["warnings"]` に `warn`「… が外部結合で複数回定義されている
     (ODR 違反): file:line, …。その定義のある翻訳単位の呼び出しは自分の定義へ、それ以外は最初の定義へ結ぶ」を出す。
  4. weak の定義(`__attribute__((weak))`。Func に `weak=True` と `attributes`)だけなら最初のもの。強い定義があれば
     警告なしにそちらが代表で、weak の定義は別ノードに残して呼び出しを代表へ移す。weak だけが 2 か所以上なら `info`。
  5. どれも無ければ宣言の Func のまま(`external`)。
- `static` は翻訳単位ごとに別のノード(ID にファイルの相対パスが入る)。**ヘッダで定義された `static inline` 関数も、
  取り込んだ翻訳単位ごとに 1 ノード**(`file`+`line` は同じ。2 つ目以降の ID は `@<翻訳単位のパス>` つき)。内部結合なので、
  各翻訳単位の呼び出しはその単位の写しに届く。1 つにまとめない理由: 本体の文・式のノードがどの単位の呼び出し元・データの
  流れに属するかを失わないため。
- 宣言だけで定義がプロジェクト内に無い関数は、宣言の Func(`is_definition=False`)のまま、呼び出しは `external`。
- 同じヘッダ由来の Type/Macro/ファイルスコープのメンバ・列挙定数は、`file`+`line`+`name` が同じなら 1 つにまとめる。
- 結合後も全ノードが `file`/`line` を持ち、`validate_graph` が通る。

`build_project(target, include_dirs=(), defines=(), root=None, compile_commands=None, jobs=1, use_cache=True,
cache_dir=None, **options)`: `target` はフォルダ(直下に `compile_commands.json` があればそれ、無ければ再帰で全 `.c`)、
`compile_commands.json` のパス、またはファイルの列。compile_commands.json はエントリごとに `directory`・`file`・
`arguments`(無ければ `command` を、引用符を解いて Windows の `\` を保ったまま分解)から `-I`/`-iquote`(→ `-I`)/
`-isystem`/`-idirafter`(→ `-isystem`)/`-D`/`-U`/`-include`/`-std` を取る(相対パスは `directory` 基準。後ろの `-U` は前の
同名 `-D` を打ち消す)。それ以外のフラグは捨て、種類ごとの件数を `g.graph["ignored_flags"]` に残す。`options`
(`system_include_dirs`/`undefines`/`forced_includes`/`standard`)は全翻訳単位に足す。一部の翻訳単位が失敗しても残りで結合し、
`g.graph["units"]`(`file`、`preprocessor`、`cache_hit`、`tu`、失敗なら `error`)に記録する。`-std` は前処理系にだけ渡す
(構文は常に C17 + GNU)。`command` の分解は POSIX シェルの規則(`shlex`。CMake の Makefile / Ninja 生成器の形)、
ただし cl / clang-cl の起動か、引用符の外に `C:\…` のようなドライブつきパスがあれば MSVC の規則(`\` は `"` の前だけ
特別)。cl 形式の `/I` `/D` `/U` `/FI` `/std:` も読む。相対の `directory` は compile_commands.json のあるフォルダ基準。
同じファイルが 2 回以上(別の構成で)載っていれば最初のエントリだけを解析し、残りは `warn` で件数を出す。フォルダを
走査するときは小文字の `.c` だけを取る(`.C` は C++)。`build_project(None, compile_commands=…)` も使える(どちらも無ければ
`ValueError`)。各翻訳単位を集めたときの警告は `g.graph["warnings"]` に入り、`graph` コマンドの出力の `warnings` にも出る。
前処理系への引数は `-U` を `-D` より先に置く(`-U__GNUC__ -D__GNUC__=4` で組込みマクロを
置き換えられるように。`-pedantic-errors` では `-D` だけの再定義はエラー)。

## 8. 図の共通形(ビュー)

Tri-View 仕様 5 章の形に合わせる。

```jsonc
{ "schemaVersion": "1.0", "kind": "flowchart", "title": "…",
  "origin": {"file": "src/a.c", "line": 16, "symbol": "f"},
  "preprocessor": {"name": "gnu-cpp", "version": "cpp (GCC) 13.2.0"},
  "nodes": [{"id": "…", "label": "…", "detail": "…", "type": "process",
             "location": {"file": "src/a.c", "line": 18}, "variants": [],
             "change": "same", "metrics": {}}],
  "edges": [{"from": "…", "to": "…", "type": "true", "label": "真", "variants": []}],
  "warnings": [{"level": "warn", "message": "…", "location": {"file": "…", "line": 1}}] }
```

- `cut`: 先を辿っていないノードだけが持つ。値は Tri-View の `GraphNode.cut`(`'stop' | 'side'`)に合わせて `"stop"`
  (深さ・参照の深さの上限で止めた = 「そこから先を辿っていない」。`side` は Tri-View の「呼び元の呼び先を 1 階層だけ併記」
  で、ここでは作らない)。切っていないノードはキーを持たない。
- `preprocessor`: グラフを作った前処理系の `{name, version}`(`graph.graph["preprocessor"]`、結合グラフは各翻訳単位の最初のもの)。
  Tri-View の `Graph` 型には無いキーで、拡張側のアダプタ(`src/engine/Adapter.ts` の `normalize`)は既知のキーだけを
  組み直すため、追加しても壊れない(画面には出ない)。

| kind | ノードの `type` | 辺の `type` | 作り方 |
|---|---|---|---|
| `flowchart` | `start` `end` `process` `decision` `loop-start` `io` `return` `function` `variant` `merge` | `flow` `true` `false` `loop-back` | 1 関数の cfg 層。`decision`=Sel、`loop-start`=Loop、`function`=呼び出しを含む文、`io`=入出力関数を呼ぶ文、`variant`=`variants` が空でない区間の入口 |
| `calltree` | `function` `ghost` | `call` `call-indirect` | call 層。`ghost`=Unresolved と定義の無い関数。辺の `certainty` は `direct`/`candidate`、候補(関数ポインタ)は `call-indirect`(Tri-View の EdgeType)。辺の `certainty` は `direct`/`candidate`/`unresolved`(呼び先を解決できない呼び出し。Unresolved への辺は builder の値によらず `unresolved` に読み替える)、`weight` は呼び出し回数(2 以上ならラベルに `×N`)、`order` は呼び元の中での呼び出し順 |
| `dfd` | `process` `store` `function` `ghost` | `data-read` `data-write` `flow` | 1 変数(または 1 関数)の ref/dfg 層。`store`=Var、`process`=読み書きする文 |
| `structgraph` | `store` `ghost` | `flow` | type 層。Type とそのメンバ、メンバの型への参照。`ghost`=不完全型・未解決の型 |

### 8.1 実務規約(generate-change-design-doc の guidelines)

**コールツリー(04_call_tree)**

- 対象関数を中心に、呼び先・呼び元とも既定 **2 層**(`depth=2`, `caller_depth=2`)。
- ノード数が **20 を超えたら** `warnings` に「ノード数 N が 20 を超えた(可読性の警告値)。判読できなければ深さを下げるか、
  変更因果ごとに図を分割すること」を入れる(原文 04_call_tree §2.2 は 20 を「分割の条件ではなく可読性確認の警告値」と
  しているため、分割を命じる文にはしない)。
- 箱は 2 段: 上段 = 和名(`doc` の 1 行目)、下段 = 関数名。`label` に関数名、`detail` に和名を入れ、描画で 2 段にする。
- 深さの上限で先を切ったノードは `cut="stop"` にし、描画で `⋯` を付ける。`warnings` に切った関数名を並べる。
- 関数ポインタ経由の候補の辺は破線(`6 4`)、未解決の呼び出しは点線(`1 3`、灰色)、確定の辺は実線。
- 同じ 2 関数の間の呼び出しは 1 本にまとめ、`weight` に回数を持ち、2 回以上なら全形式でラベルに `×N` を出す(黙って減らさない)。
- 差分の色は 04 §7 の原文(S1 の変更区分の色): 追加 = 橙 `#FFE6CC`、変更 = 黄 `#FFF2CC`、削除 = グレー `#D5DBDB`。
  枠と呼び出しの線は参考ツール(`calltree/banded_geometry.py` の `_EDGE`・`RAIL_STYLE`、`graphviz_exporter.py`)に合わせ、
  追加 = `#FF8800`、変更 = `#CCCC00`、削除 = `#888888` の破線枠・破線の呼び出し線。
- 04 §2.1/§2.2/§5 の「順序変更」「移動」も差分に出す: 同じ呼び元の中で呼び先の順序が変わったもの(旧と新の呼び出し順の
  最長共通部分列から外れた呼び先)は辺と呼び先が `reordered`、辺の注記「順序変更 旧→新」。呼び元が全部入れ替わった呼び先
  (旧の呼び元からの辺が全部消え、新しい呼び元からの辺がある)は `moved`、注記「移動(旧呼び元: …)」。色は帳票上「変更」に
  寄せる(`calltree_cli._KIND_TO_STATUS` の「変更と移動」「移動のみ」→ 変更)ので 変更 の黄、区別は文字と注記で行う。

**DFD(03_dfd)と差分**

- 差分(2 つのグラフの比較)は `change` に `added`/`removed`/`changed`/`same`(コールツリーはさらに `reordered`/`moved`)を入れる。
- 色は図の種類で分ける。DFD は 03 §2.2 の既定(追加 = 緑枠、削除 = 赤+取り消し線、変更 = 黄注記)。フローチャートは
  12_flowchart に色の指定が無い(§3「追加/削除/変更を色や注記で示す」だけ)ので 03 の凡例に合わせ、構造体関連図も同じ。
  コールツリーは上の 04 §7。
- どの図も色と文字の両方: 箱に「追加」「削除」「変更」「順序変更」「移動」の文字、凡例を図の中に置く(03 §2.2「色だけでなく文字でも
  判別できるようにする」)。

**フローチャート(12_flowchart)**

- 12 §2.2・§5 の「図不要」は局所変更(初期値変更・LSB 変更・変数名置換)を前提に、構造が変わらないことを求める。
  差分があっても、判断の並び(if/switch)・呼び出し先の名前の列(呼び出しの追加/削除/順序変更)・ループの種類の列
  (for/while/do-while)が旧と新で同じなら `warnings` に「図不要の条件を満たす」を入れる(差分ゼロのときも出す)。
  主変更の種類と §5 の追加禁止条件(状態遷移・割込み入出口・ビット操作の経路増減)は図からは決められないので、
  文中で人が確かめると言う。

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
フォルダ・compile_commands.json も指定できる。同じ名前の定義が複数ある `--symbol` は、`--file FILE` か
`--symbol FILE::NAME` で選ぶ。選ばなければ外部結合の定義(無ければパス順で最初)を使い、候補をすべて `warnings` に出す。
プロジェクトの警告(ODR・weak・compile_commands の重複など)も出力の `warnings` に入る。`.c` が 1 つも無いフォルダは
「… に解析する C ファイル (.c) が無い」を stderr に出して終了コード 1。Tri-View エンジンの `graph/build` も、要求の
`file` をビューの基準ファイルとして `build_view(…, file=…)` に渡す(同名の定義はそのファイルのものを優先し、無ければ
static でないもの)。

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
| 関数ポインタ経由の呼び先(§6.4) | 実行時の記録: GCC `-finstrument-functions` + `addr2line` で「呼び出し箇所(ファイル・行) → 呼ばれた関数」。記録された全件が `complete=True` の箇所では候補、`False` の箇所では候補か予備の候補に入る。外部から呼ばれた関数は、アドレスを取られた関数に限る | `tools/conformance/check_c_indirect_calls.py`(自作事例 `tests/conformance/c_indirect_cases/` は箇所ごとの期待集合も照合、zlib の minigzip と example、Lua の短いスクリプト) |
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
ときだけ次を受理する。厳密モード(`gnu_extensions=False`。`orion-parser parse` と C17 適合検証 `check_c17_*`)は
**clang `-std=c17 -pedantic-errors`** に当たり(§12.1.3)、下記のうち clang が `-pedantic` で報告するものを拒否する
(システムヘッダの中と `__extension__` の下は受理)。予約された綴り(`__attribute__` `__typeof__` `__int128` など)は
厳密モードでもキーワード。

| 構文 | 実装 | 出る AST |
|---|---|---|
| `__attribute__((…))` `__asm__(…)` `__extension__` `__inline` など | システムヘッダ用の字句アダプタを全トークンに適用 | (読み飛ばし / 別名) |
| GNU の局所ラベル `__label__ l;`、`__real__ z` / `__imag__ z` | 字句アダプタの別名(`GNU_LABEL` / `GNU_REAL`) | `LocalLabelDeclaration{labels}`、`UnaryExpression{operator: "__real__"}`(§12.1.2) |
| GNU asm 文 `__asm__ volatile("…" : "=r"(x) : "r"(y) : "cc")`、`asm goto`、ファイルスコープの `asm("…");` | 字句アダプタが `__asm__`/`__asm` とその後ろの修飾子・かっこの組を 1 つのトークン `GNU_ASM` にまとめ、`tokens_for_parse` が文・外部宣言の始まりではかっこの中を構文解析にかけ、宣言子の直後では asm ラベルとして読み飛ばし、それ以外の位置では拒否する。`__asm__` は厳密な C17 でも、`asm` は GNU モードだけ(§12.1.2) | `GNUAsmStatement{keyword, qualifiers, template, basic, outputs, inputs, clobbers, labels}`、`GNUAsmOperand{name, constraint, expression}`、`GNUFileScopeAsm{keyword, template}` |
| GNU 文式 `({ … })` | 同上(`GNU_BLOCK_OPEN`) | `GNUStatementExpression` |
| ファイルスコープの余分な `;` | 字句段で捨てる | (無し) |
| `&&label` | 生成規則 `primary : AND LABEL_NAME` | `GNULabelAddress{label}` |
| `goto *式;` | `statement : GOTO '*' expression ';'` | `GNUComputedGoto{target}` |
| 空の構造体・共用体 `struct S {}` | `aggregate : aggregate_keyword ['TAG'] '{' '}'` | `members: []` |
| 空の初期化子 `{}`、`(T){}` | `initializer : '{' '}'`、`postfix : '(' type_name ')' '{' '}'` | `elements: []` |
| 範囲指示子 `[a ... b]` | `designator : '[' conditional ELLIPSIS conditional ']'` | `IndexDesignator{index, last}` |
| `=` の無い配列の指示子 `[1] 2`(指示子が 1 つで、配列・範囲のときだけ)、古い形のメンバの指示子 `y: 1`(2026-12-11) | `initializer_item : '[' conditional ']' initializer \| '[' conditional ELLIPSIS conditional ']' initializer \| LABEL_NAME ':' initializer`(`y` が `:` の前の名前なら字句アダプタが `LABEL_NAME` にする)。厳密モードは clang -pedantic-errors の位置(`=` の来る位置 = 初期化子の先頭、名前)で拒否 | 書き下した形と同じ `DesignatedInitializer{designators, value, gnu_syntax: true}`。`y:` のメンバの指示子の位置は名前(clang の GNU 構文の FieldLoc) |
| 被演算子を省いた条件式 `a ?: b` | `conditional : logical_or '?' ':' conditional` | `ConditionalExpression{consequent: null}` |
| case の範囲 `case a ... b:` | `statement : CASE conditional ELLIPSIS conditional ':' statement` | `CaseStatement{test, last}` |
| 暗黙の int(ファイルスコープの関数定義 `main() {…}`、`f(a) int a; {…}`) | `external : implicit_head FUNCTION_OPEN items '}'`、`implicit_old_head old_declarations …`、`implicit_head : declarator` | `FunctionDefinition{specifiers: []}` |
| 暗黙の int(記憶域クラス・修飾子だけ `static x;`、`register r = 1;`) | `specifiers : modifiers` | 型指定子の無い `specifiers` |
| 宣言の無い K&R 引数 `f(a) { … }` | 字句段の検査を GNU モードでは省く(引数は int) | `parameters: [Identifier]` |
| `__builtin_types_compatible_p(型, 型)` | `primary : BUILTIN_TYPES_COMPATIBLE '(' type_name ',' type_name ')'` | `BuiltinExpression` |
| 指定子が 1 つも無いファイルスコープの宣言 `g();` `x;` `*ip;` `x, y;` `x = 1;` `(*hp)();` `a[3];` `fn2(), var2;` | `external : implicit_declared ';'`、`implicit_declared : implicit_head ['=' initializer] \| implicit_declared ',' declarator ['=' initializer]` | `Declaration{specifiers: []}` |
| `__alignof__(式 / 型)`、`__alignof` | 字句段で `sizeof` のトークンにする(綴りは `__alignof__`) | `UnaryExpression{operator: "__alignof__"}` |
| ラベル・`case`・`default` の直後の宣言(`l: int y;`、C23 で標準化) | `statement : LABEL_NAME ':' declaration \| CASE conditional ':' declaration \| DEFAULT ':' declaration`、GNU の範囲 `CASE … ELLIPSIS … ':' declaration` も(厳密モードは宣言を読み終えた後、宣言の最初の指定子の位置で拡張として拒否: §12.22.17 D2) | `LabeledStatement` の `body` が `Declaration` |
| 制御文の本体の宣言(`if (1) int x;`。clang 18 は両モードとも診断なしで受理) | `controlled : control_scope declaration`(§12.22.17 D2) | `IfStatement` などの本体が `Declaration` / `StaticAssertion` |
| (2026-12-10 削除)for の初期化部の `_Static_assert` | clang 18 はどのモードでも拒否する(`expected identifier or '('`、キーワードの位置)ので、Orion もどのモードでも同じ位置で拒否する(C17 6.8.5p3) | — |
| 予約された別の綴り(clang 18 TokenKinds.def の C の ALIAS 全部: `__alignof` `__alignof__` `__asm` `__asm__` `__attribute` `__attribute__` `__complex` `__complex__` `__const` `__const__` `__imag` `__imag__` `__inline` `__inline__` `__real` `__real__` `__restrict` `__restrict__` `__signed` `__signed__` `__typeof` `__typeof__` `__volatile` `__volatile__`)、処理系のキーワード `__thread`(`_Thread_local` として)`__int128`(`unsigned __int128` も)`__extension__` `__label__` `__auto_type` `__builtin_va_list`、clang が暗黙に宣言する typedef 名 `__int128_t` `__uint128_t`、x86_64 のキーワード `_Float16` `__float128` | 字句アダプタの表(`system_headers._ALIASES` / `_KEYWORDS`)。**どのモードでも**(厳密モードの利用者コードでも)キーワード。`typeof` と `asm` だけは GNU モード(`-fgnu-keywords`)のみ | 別名の先の C のトークン(綴りは位置のために残す) |
| 空の翻訳単位(何も無い・コメントだけ・指令だけ) | `translation_unit : empty \| translation_unit external` | `TranslationUnit{declarations: []}` |
| 複文の末尾のラベル `l: }`・`case 1: }`・`default: }`(C23) | `tokens_for_parse` が `:` の直後の `}` の前に空文 `;` をコロンの位置に作る(clang の AST もコロンの位置の NullStmt) | `LabeledStatement` / `CaseStatement` の `body` が空の式文 |
| 関数定義の名前の無い引数 `int f(int) {…}`(C23) | 定義の頭の検査を省く。グラフは名前の無い `Var(role=param)` を名前が来る位置(clang の ParmVarDecl の loc: 抽象宣言子の中の空き)に作る(有効範囲には入れない) | `Parameter{declarator: null}` |
| 2 進の整数定数 `0b101` | 字句段(lexer.py の `t_NUMBER`) | `NumericLiteral` |
| 構造体・共用体のメンバの並びの余分な `;` | `tokens_for_parse` が捨てる | (無し) |
| `#ident "…"` / `#sccs "…"`(GNU cpp はそのまま出力に通す) | 字句段で `#pragma` と同じく読み飛ばす | (無し) |
| 識別子の中の `$`(`int $x;`、マクロ名・関数名・メンバ名も) | 字句段(lexer.py の `t_NAME`)。厳密 C17 では clang の `-std=c17 -pedantic-errors` と同じ位置で拒否、システムヘッダの中は受理。UCN の `$` は全モードで拒否(clang と同じ) | 通常の識別子 |
| 宣言子の無い `static T;`(T は typedef 名) | GNU モードでは「宣言が何も宣言しない」検査を省く | `Declaration{declarators: []}` |
| `_Float32` `_Float64` `_Float32x` `_Float64x` `_Float128x` `_Float16` `__float128` | GNU モードの名前の分類: 型名として typedef 済みならその typedef、宣言子の位置で後ろが `;`/`,` なら宣言される名前、それ以外は型指定子(GCC 7 以降の glibc はこれらを型として使い、それ以前は typedef する) | — |

生成規則は 217 → 240、状態は 427 → 472(ラベル・case・default の直後の宣言の 3 規則で 237 → 240、469 → 472)、LALR 競合 0(`check_tables.py`)。
(2026-12-10: asm 文の前の時点で実測 241 規則・474 状態。GNU asm 文の 26 規則で 267 規則・525 状態、競合 0。さらに __label__ の 3 規則と __real__/__imag__ の 1 規則で 271 規則・533 状態、競合 0。監査 audit3 で `translation_unit : external` を `translation_unit : empty` に替えても 271 規則・533 状態、競合 0。C17 の網羅表 `c17-examples.tsv` の translation-unit の 1 つ目の選択肢の証拠はこの規則。)
追加規則の動作は `gnu_extensions` が偽なら
位置つきの `CParseError` を出す。`__builtin_types_compatible_p` を組込みのトークンにするのも GNU モードだけ。
暗黙の int で始まる外部宣言(厳密モードと、寛容でない GNU モード)は、clang と同じく **宣言子が終わったところ**
(`=` `,` `;`、または定義の本体の `{`。K&R の引数の宣言はその後)で、宣言子の名前の位置で拒否する(厳密モードの文言は
`unexpected 'x'`、GNU モードは clang の文言。`(*hp)();` は `hp`、`uint32_t x;` は 1 桁目)。宣言子の途中の構文エラーが先
(厳密モードの `typeof(g) a;` は `typeof(g)` が K&R の関数宣言子になり、`a` で「expected function body after function
declarator」: clang -pedantic-errors も同じ。2026-12-11、監査 audit5 で §12.1.3 の clang -pedantic-errors に合わせた。以前は
最初のトークンで止めていた)。K&R の定義で宣言されていない引数があれば、その引数のエラーが型の無いことより先(§12.18)。`typedef int T; f2(T);` は clang と同じく `f2` の引数が型 `T` の
プロトタイプ(`int f2(T)`)として読む。

**深い入れ子**(2026-12-10): 数千項の和・数千段の `else if` など clang が受理する深さの木は、`analyze_c_unit` と
`build_c_graph` を `graph.py_deep.call_deep`(Python と同じ大きなスタックの作業スレッド、§14.9 of the Python spec)で
動かすので RecursionError にならない(3,000 項の和・2,000 段の `else if` を `c_cases/k12_deep_sum.c` `k13_deep_elif.c`
で比べる。10,000 項・5,000 段も通る)。clang の括弧の深さの上限(`-fbracket-depth` 既定 256。`(` `[` `{` を別々に数え、
関数本体の `{` も数える。実測)を超えたら同じ位置で拒否する(`bracket nesting level exceeded maximum of 256`)。
正解役の側も深い JSON を読む(`c_clang_oracle._loads` は RecursionError のときだけ `py_deep.loads_deep`、`_LocState.walk`
は再帰しない)。

**受理しない形はない**: 再監査の 34 本と前回の 24 本のうち clang(寛容の段まで)が受理するものは、すべて構文として受理する
(`tests/conformance/c_cases/expected.json`)。

グラフでは `a ?: b` は `Ope(Ternary, omitted_operand=True)` で `cond` と `else` の 2 辺(`a` は 1 回だけ評価される)、
case の範囲は `Sel(case, range=True)` 1 つに `value` 辺 2 本(clang の `CaseStmt` 1 個と同じ数え方)。

### 12.1.2 GNU asm 文(2026-12-10 追記、同日 監査を受けて改訂)

文法は GCC の Extended Asm / Basic Asm: `asm-keyword asm-qualifiers ( template [: outputs [: inputs [: clobbers
[: goto-labels]]]] ) ;`。被演算子は `[名前] "制約" (式)`。受理・拒否・位置・被演算子は clang 18 に合わせる。

- **キーワードとモード**: `__asm__` と `__asm` はどのモードでもキーワード(clang `-std=c17` と同じ。厳密な C17 の
  `orion-parser parse` でも asm 文・asm ラベルとして読む)。`asm` と `typeof` は GNU モード(グラフ解析)だけのキーワードで、
  GNU モードは **clang `-std=c17 -fgnu-keywords`** に当たる(`asm` を識別子に使う `int asm;` は GNU モードでは拒否。clang
  の正解役 `c_clang_oracle.CLANG_FLAGS` も `-fgnu-keywords` を付ける。`-std=gnu17` にしないのは、それ以外の方言の差
  (`inline` の意味など)を持ち込まないため)。GNU モードでは利用者コードの虚数定数 `2i` も受理する(clang と同じ)。
- **書ける位置**: (1) 文の始まり → asm 文、(2) 外部宣言の始まり → ファイルスコープの asm、(3) 宣言(関数定義を除く)の
  宣言子の直後(`=`・`,`・`;` が続くところ)→ asm ラベル(`extern int f(void) __asm__("f_real");`、`register int r
  __asm__("ebx") = 0;`、`typedef`、for の初期化の宣言も)。それ以外(式の中・for の初期化の式・条件・引数・構造体の
  メンバ・関数定義の宣言子 `int f(void) __asm__("g") {…}`)は拒否する(clang も拒否)。asm ラベルの後ろに来てよいのは
  `=` `,` `;` と(字句段で落ちる)`__attribute__` だけ。asm 文の直前の `__attribute__((…))` は拒否(clang: an attribute list
  cannot appear here)。asm ラベルの前の `__attribute__` は、関数を宣言する宣言子の後ろ(識別子に最も近い派生が関数:
  `int f(void) __attribute__((nothrow)) __asm__("g");`、`int (*g(void))(int) …`)だけ受理し、オブジェクト(`int x
  __attribute__((used)) __asm__("y");`、`int (*fp)(void) …`)では拒否する(clang と同じ。字句段で落とした属性の終わりの位置を
  asm のトークンに残し、宣言の頭を還元するときに宣言子を見る)。K&R の引数宣言(`int f(a) int a __asm__("x"); {…}`)には
  書けない。
- **修飾子**: `volatile` `__volatile__` `__volatile` `inline` `__inline__` `__inline` `goto`(重複は拒否)。asm ラベルと
  ファイルスコープの asm には書けない(clang: meaningless 'volatile' on asm outside function)。ラベルの節は `goto` が
  あるときだけ書け、1 つ以上のラベルが要る。clang は `goto` があって `:` の 1 つも無い `asm goto("")` は受理し、`:` があってラベルの節が無いと `expected ':'`(§12.22.21)。
- **意味の検査(対象に依らないもの、clang の順と位置)**: 文字列はすべて普通の文字列リテラル(`L"…"` `u8"…"` などは
  拒否。隣り合うものは連結。clang はリテラルの後ろのトークンを指す)。制約・テンプレートは **エスケープを解いた値** で読む
  (`"\x2br"` は `+r`)。
  - 出力の制約(clang `TargetInfo::validateOutputConstraint` の対象に依らない部分): 最初の文字が `=` か `+`。その後ろに
    `=` `+` 数字 `[` があれば不正(どの対象でも受け付けない。x86_64・aarch64・riscv64・arm で確かめたと監査が報告)。
    `&` `%` `?` `!` `*` `#…` `,`(直後の `=`/`+` は読み飛ばす)`i` `n` `E` `F` は修飾子、`r` はレジスタ、`m` `o` `V` `<` `>` は
    メモリ、`g` `X` は両方、それ以外の文字(`a` `@cc…` など)は対象の制約でレジスタとみなす。レジスタもメモリも許さない
    (`"=i"` `"=&"`)、早期破壊 `&` つきの読み書きでレジスタを許さない(`"+&m"`)ものは不正。式は左辺値: 識別子・添字・`->`・
    左辺値の `.`・`*`・複合リテラル・文字列、`__extension__` `__real__` `__imag__` は被演算子が左辺値なら、`_Generic` と
    `__builtin_choose_expr` はどれかの選択肢が左辺値なら(選ばれたものが左辺値かはグラフの段で調べる: §12.8.1)。キャストは「cast in an inline
    asm context requiring an lvalue」、その他(`?:`・代入・演算・呼び出し)は「invalid lvalue in asm output」。
  - 入力の制約(`validateInputConstraint`): 空は不正、`&` `=` `+` を含めば不正。数字の並びは出力への一致制約で、出力の数より
    小さく(32 ビットに収まらない数も不正)、指す出力が `+` でないこと。`[名前]` は出力の名前だけを指せ(入力の名前は不正)、
    同じく `+` の出力は不正。1 つの入力が 2 つの出力に結ばれるのも不正。2 つの入力が同じ出力に結ばれたら「more than one input
    constraint matches the same output」(2 つ目の式を指す)。
  - 破壊リストの空文字列 `""` は不正(unknown register name '')。被演算子の制約の選択肢(`,` 区切り)の数はすべて同じ。
    被演算子とラベルの名前は重複しない(2 つ目の式・ラベルを指す)。拡張 asm(`:` が 1 つ以上)のテンプレートは clang の
    AnalyzeAsmString と同じく読む: `%%` `%=` `%{` `%}` は文字、それ以外の `%` は省略可能な英字 1 つ(修飾子)に続けて、番号(出力 +
    `+` の出力もう 1 回 + 入力 + ラベルの数より小さい)か `[名前]`(被演算子かラベルの名前)。エラーはテンプレートの中の
    clang と同じ文字(番号の最後の桁、名前の先頭、`%` の後ろの文字)を指す(複数行の連結でも元の行と桁)。基本 asm の
    テンプレートは読まない。
  - 型の要る検査(変更できる左辺値か、キャストの位置、メモリ制約のビットフィールド、メモリだけの制約の入力)と破壊リストの
    レジスタ名は、グラフの段で clang の ActOnGCCAsmStmt の順に検査する(§12.8.1、2026-12-11 audit7)。
- **グラフ**: 文は `Asm(type=statement)`、ファイルスコープは `Asm(type=file)`(File -ast(decl)->、ID は `パス::asm#n`)。
  位置は clang の `GCCAsmStmt` / `FileScopeAsmDecl` の `range.begin`(キーワードの桁。マクロの中なら §12.3 の規則)。
  属性は書かれたままの文字列: `template`、`outputs`/`inputs`(被演算子の頭 `[名前] "制約"` の並び)、`clobbers`、
  `labels`、`qualifiers`(正規化した語 `volatile`/`inline`/`goto`)、`keyword`(綴り)、`basic`(`:` が 1 つも無い基本 asm)。
  被演算子の式は `Asm -ast(output)->` に続けて `-ast(input)->`(`index` は通し番号。clang の JSON の子と同じ順)。
  テンプレート・制約・破壊リスト・ラベルは clang の JSON にも子として出ないので、ノードにしない。asm ラベルはノードにしない。
- **dfg**: 出力の式は書き込み。制約の **最初の文字** が `+` なら読みと書き(`readwrite`)、`=` なら書き(`write`)。GCC では
  この印はすべての選択肢に効くので、`"+r,m"` は読み書き、`"=&r,r"` は書き。入力は読み(`"0"` のような一致制約も読み)。
  `"=m"(s.a)` などの部分的な書き込みは代入の左辺と同じ規則(`partial`)。破壊リスト(`"memory"` `"cc"`)はモデル化しない
  (`"memory"` はメモリ全体を書き換えうるが、ポインタ経由の書き込みと同じく dfg は追わない。§6.3)。§6.4 の値の流れでは、
  出力の入れ物に「未知」(`asm 文の出力`)が入る。
- **cfg**: asm 文は 1 つの節点。`asm goto` は各ラベルへ `goto`、次へ `flow`。循環的複雑度はラベル 1 つにつき 1 を足す
  (同じラベルを 2 度書くことはできない)。フローチャートでは、ラベルのある asm goto は分岐(`decision`、`branch=asm goto`)で、
  ラベルへの辺のラベルは `goto <ラベル名>`、落ちる辺は `fallthrough`。12_flowchart §5 の「図が要らない」判定(`_structure`)の
  分岐にも数える。
- **保護された範囲への飛び込み**(clang: cannot jump from this goto statement to its label / … asm goto statement to one of
  its possible targets): `goto` と `asm goto` が、可変長配列(要素数が定数に解けない配列。`static`/`extern` を除く局所変数)の
  有効範囲の中や GNU 文式の中のラベルへ、その外から飛ぶのは拒否する(グラフの段で `ValueError`)。各ラベルで開いている
  VLA と文式の並びを記録し、飛ぶ側がそれを先頭に含まなければ不正(clang の JumpScopeChecker と同じ考え)。VLA へのポインタ
  など可変修飾型の変数・typedef も同じく範囲を守る。`goto *p` は、アドレスを取られたラベル(`&&l`)のどれかへの飛び込みが
  不正なら直接の goto の検査の後で拒否し、アドレスを取るラベルが関数に無ければ拒否する(§12.8.1、2026-12-11 audit7)。
- **GNU の局所ラベル `__label__`**(GNU モードとシステムヘッダ): ブロック・文式の先頭にだけ書け(途中は拒否)、名前はその
  ブロックの中だけで有効。宣言したのに定義しないものは拒否(clang: use of undeclared label)。同じブロックで 2 度宣言すると
  拒否。グラフでは名前ごとに `Label(local=True, declaration=True)`(clang の `LabelDecl`、名前の位置、cfg の節点にしない)、
  そのラベルの文は `Label(local=True)`。同じ名前の局所ラベルは宣言ごとに別のラベルで(`goto`・`&&`・`asm goto` は最も内側の
  宣言に結ぶ)、AST には `key`(`名前@位置`)を持つ。
- **GNU `__real__` / `__imag__`**(`__real` `__imag` も、GNU モードとシステムヘッダ): `Ope(Unary, name=__real__/__imag__)`
  (clang の UnaryOperator `__real`/`__imag`)。左辺値で、書き込みは被演算子の部分的な書き込み(`partial`)。
- **for の初期化の宣言**(C17 6.8.5p3、どのモードでも): `static`・`extern`(declaration of non-local variable in 'for' loop)・
  `typedef`(non-variable declaration)・`_Thread_local` は拒否。
- **検証**: `check_c_graph.compare` が関数ごとに asm 文の(行, 桁, 被演算子ごとの (Orion の種類, 行, 桁))の並びを、
  `compare_file_asm` がファイルスコープの asm の(行, 桁)を clang の JSON(`c_clang_oracle.asm_facts` / `file_asm`)と比べる。
  被演算子は `c_node_kinds.tsv` で透過のもの(`ImplicitCastExpr` `ParenExpr` `ImaginaryLiteral` など)の下の最初のノードで、
  種類は表と同じ読み(`StmtExpr`→Block、`PredefinedExpr`→Use、`GenericSelectionExpr`/`ChooseExpr`/`TypeTraitExpr`/
  `AtomicExpr`→Ope)。`.i` との比較の桁: clang の `.i` の桁は、その `.i` の行が元の行とその桁まで同じとき(手前でマクロが
  展開されず、コメントも消えていないとき)だけ比べる(`c_clang_oracle._SourceColumns`)。Orion の桁が 0(外部の前処理系の
  `.i` でマクロ展開の中にできたノード、§12.3)のときも行だけを比べる。マクロの位置そのもの(展開位置・綴りの位置・引数か)は、
  他のノードの種類と同じく `.c` に対する全ノードの比較(`check_c_macro_origin.py --all-nodes`、`c_node_kinds.tsv` の
  `GCCAsmStmt`→Asm)で桁まで比べる。コーパスの oracle JSON には `asm` と `file_asm` を `tools/conformance/c_oracle_asm.py`
  で書き足した(429 ファイル中 clang が受理する 423 ファイル、関数名・呼び出し・数が保存済みのものと同じことを確かめてから)。
  キーの無い JSON は差として数える(古い正解を黙って使わない)。ケースは `tests/conformance/c_cases/c01`〜`c05`(受理)と
  `c10`〜`c24`(clang も拒否する形。`check_c_cases.py` は clang が拒否したケースで Orion が受理するか拒否するかも
  expected.json に記録する)。`GRAPH_SCHEMA_VERSION` は 8 → 9。

### 12.1.3 厳密モードは clang -std=c17 -pedantic-errors(2026-12-10、監査 audit3 を受けて)

`gnu_extensions=False` は clang の 1 つの設定 **`--target=x86_64-linux-gnu -std=c17 -pedantic-errors`** に当たる。
- 予約された綴り・処理系のキーワード(§12.1 の表)と `__builtin_types_compatible_p` `__builtin_va_arg`
  `__builtin_offsetof` は受理する(`-pedantic-errors` も受理する)。`typeof` `asm` は識別子のまま(`-fgnu-keywords` が無い)。
- clang が `-pedantic` で報告する拡張は、clang と同じ位置で拒否する: 文式(`({` の `{`)、`?:`(`:`)、case の範囲・範囲指示子
  (`...`)、長さ 0 の配列(要素数の式。リテラルと演算子だけで 0 と分かるもの)、空の構造体(キーワード)、空の初期化子、
  `&&label`(`&&`)と `goto *`(`*`)、虚数定数・2 進定数・識別子の `$`(字句)、ラベル・case・default の直後の宣言、
  複文の末尾のラベル(`}`)、関数定義の名前の無い引数(名前が来る位置)、`__auto_type`、`__builtin_offsetof` の中の型の定義、
  何も宣言しない宣言(`static T;`、最初の指定子)、ファイルスコープと構造体の中の余分な `;`、暗黙の int。
- **`__extension__`** の下では報告しない(clang と同じ): 式の `__extension__` の被演算子の中(構文解析のスタックに
  `__extension__` が残っている間)と、`__extension__` で始まる宣言(外部宣言・ブロックの宣言・メンバ・引数)が還元されるまで。
  字句の拡張(虚数・2 進定数・`$`)も、パーサがそのトークンを読む時点で判定する。システムヘッダ(行マーカーのフラグ 3)の中も
  報告しない。
- **前処理**(組込み前処理系、`pedantic="clang"`): **clang -pedantic-errors そのもの**(2026-12-11、監査 audit5。GNU cpp の
  `-pedantic-errors` と clang の `-pedantic-errors` が違うところは clang に従う。違いの一覧は §12.18)。clang の報告: `# 33 "f.c"` 形式の
  行指令(ファイル名の位置)、名前つき可変引数マクロ、可変引数の省略(clang の文言と位置、`, ## __VA_ARGS__` はカンマ / `##`
  の位置)、`__VA_OPT__` は C17 でも受理(clang と同じ)、`//` コメントの行継続(`multi-line // comment`)とコメントの中の
  UTF-8 でないバイト(clang の字句解析の手順で: §12.21.3 R13)、
  末尾に改行の無いインクルードファイル、マクロの再定義(マクロ名の位置)。`#warning` `#include_next` `#ident` `#import`
  `#line 0` などの拡張指令は GNU cpp の `-pedantic` と同じく拒否(clang と同じ位置)。
- **ファイル全体の検査**(Orion が前処理する `.c` / `.h`。`.i` は前処理系の出力なので対象外): 末尾に改行が無い
  (`no newline at end of file`、最後の行の末尾)、宣言が 1 つも無い(`ISO C requires a translation unit to contain at least one
  declaration`、ファイルの最後の改行の位置)。どちらも構文解析が通った後に報告する(clang も EOF で報告する)。
- `GRAPH_SCHEMA_VERSION` は 9 → 10(ブロック内の `extern` の `decl_place`、`decls` の `array_lengths`、局所ラベルの
  `declared_at`、名前の無い引数の Var、`typeof` の型)。
- 壊し方(`check_c_mutations.py`、検査 `pedantic` = `check_c_pedantic.py` を追加): `block-extern-as-global`(node_cases が検出)、
  `error-column-preprocessed`・`strict-accepts-extensions`・`extension-silences-nothing`(pedantic が検出。2 つ目は pytest も)。
- **決めたこと**(2026-12-11 に改めた。以前は従わなかった): `-Wstrict-prototypes`(`int f();` などのプロトタイプの無い
  関数宣言子 `()`。clang 18 は `-pedantic-errors` で「a function declaration without a prototype is deprecated in all versions
  of C」とエラーにする)に **グラフ解析の厳密モードは従う**。厳密モードは例外なく clang -std=c17 -pedantic-errors である。
  位置はその `(`(宣言・定義・関数へのポインタ・typedef・キャストや sizeof の型名・抽象宣言子の引数 `int (int ())`、
  マクロの中なら展開の位置)。K&R の定義(識別子の並び)は報告しない、システムヘッダと `__extension__` の中は報告しない
  (実測、`tests/conformance/c_pedantic/sp_proto_*`)。GNU モードと寛容な段は変えない。実装は
  `declarations.py` の宣言子の規則と `pipeline.require_prototype`、`analyze_c_unit` が `strict_prototypes=True` で
  解析する(`gnu_extensions=False` のとき)。C17 構文の適合検証(`check_c17*.py`、`CPipeline().parse`。グラフ解析では
  ない)は従来どおり `-Wno-strict-prototypes -Wno-deprecated-non-prototype` の clang と比べ、この規則を使わない
  (c-testsuite の `int main()` など。比べる clang の設定が違う別の検査)。暗黙の関数宣言(`-Wimplicit-function-declaration`。
  clang 18 では既定でエラー)と型の検査(`sizeof(void)` の `-Wpointer-arith`、修飾子を落とす代入など)は意味検査なので
  §12.8.1 / §12.17.1。
- 検証: `tools/conformance/check_c_pedantic.py`(`tests/conformance/c_pedantic/` の 145 本を両モードで clang の対応する設定と、
  受理と最初のエラーの (行, 文字単位の桁) で比べる。説明のつく差は `KNOWN` に理由つきで並べ、消えたらそれも失敗)。
  2026-12-10: 290 回の比較で想定外の差 0、既知 13(意味検査 3、GNU モードの前処理系が GNU cpp 11 に従うもの 4、
  clang の「expected ';'」が前のトークンの末尾を指すもの 4、`-Wstrict-prototypes` 1、暗黙の関数宣言 1)。

**エラーの位置**(両モード、`analyze_c_unit` が組込み前処理系を使うとき): 構文エラーは前処理後のテキストの桁ではなく、
前処理系が記録したトークンの元の位置で出す(§12.3 と同じく文字単位。UTF-8 の識別子は前処理後に `\UXXXXXXXX` の綴りに
なるので、以前は 1 文字につき 9 桁ずれた)。マクロ展開から来たトークンは clang の `SourceManager::getFileLoc` と同じ規則:
展開の内側から外へ、置換リストから来たものはその呼び出し(マクロ名)の位置へ移り、引数から来たものは引数の中の綴りの位置に
留まる(`#define BAD(x) (x +)` の `BAD(1)` は `BAD` の位置、`ID(1 1)` は 2 つ目の `1`)。閉じていない `#if` / `#ifdef` は
指令名の位置(GNU cpp は桁を出さないので、前処理系の診断の桁 0 はそのまま、`clang_col` に clang の桁を持つ)。
clang の「expected ';' after …」のように前のトークンの終わりを指すエラーは、その終わりの位置(元の行の桁 + トークンの長さ)。

2026-12-10(監査 audit4 の後): `c_pedantic/` に `a4_*` の 251 本(字句・型指定子・記憶域クラス・`restrict`・宣言の種類・
意味の検査・前処理)を足し、396 本 792 回の比較で想定外の差 0、既知 14(上の 9 と、GNU モードの前処理が GNU cpp 11 に従う
`a4_x07` `a4_x32` `a4_x33`、`-Wreturn-type` を寛容な段に合わせる `a4_x27` の GNU、宣言されていない識別子を GNU モードで
`Unresolved` に残す `a4_sem_21` の GNU)。`ped_p42`(`sizeof(void)`)は検査するように
なったので既知から外した。

### 12.1.1 前処理済み `.i` と元ソース

WSL の cpp で作った `.i` の行マーカーは `/mnt/<d>/…` になる。Windows 上でそのファイルが実在するときに限り `<D>:/…` と
読み替え、`.c` を直接渡したときと同じ `file`(起点からの相対パス)・`col`・`variants`・`doc` を出す。`.i` には `#define` が
無いので、読める元ファイル(システムヘッダ以外)の `#define` のうち無効領域の外にあるものを `Macro` / `from_macro` に使う。
実在しない `/mnt/…` と `/usr/include/…` などは従来どおり絶対パスのまま(元ソースは読まない)。行マーカーのフラグ 1 と 3 で
告げられた(システムヘッダとして取り込まれた)ファイルは、中身が 1 行も残らなくても `in_system_header=True`。
(GCC は利用者ファイルの行にも、システムヘッダのマクロの展開から来た行にフラグ 3 を付けるので、フラグ 3 だけでは
ファイルをシステムヘッダとみなさない。)パースエラーは `.c` と同じく、行マーカーで元ファイルの `file:line:col` に直して出す。

`.i` の `#define` の拾い方:
- 指令だけでできた `#if` の分岐(`.i` にどの行も残らないので、どの分岐が有効だったか見えない)は、条件を評価して決める。
  利用者ファイル(読めるもの、システムヘッダ以外)に `#define` が 1 つも無い名前は、`defined`/`#ifdef` では未定義とする。
  条件の外(またはそのファイルのインクルードガードの中)で定義されている名前は定義済み(本体が整数ならその値)。
  `#ifndef X / #define X` のように自分自身を条件にした定義は数えない。`_` / `__` で始まる名前(処理系・システムの名前)、
  条件つきでしか定義されない名前、算術に使われるユーザ定義の無い名前(`UINT_MAX` などシステムヘッダのマクロ)が
  出てくる条件は評価しない(分岐は決めないまま)。すべての条件が偽と決まれば、どの分岐も無効。
- 無効と決まった区間の `#define` は捨てる。定義より**後ろ**の出力にその名前がトークンとして残っていれば(関数形式なら
  後ろが `(` のとき)、展開されなかった = そこではマクロでなかったので捨てる。定義より前に残っているのは証拠にしない
  (`gzgetc` のように関数として宣言した後でマクロにする形)。
- **`.i` 入力の限界(件数は zlib の adler32 / deflate / gzlib、`.c` を同じ前処理で直接解析した結果との差)**: Macro ノードは
  `.i` だけにあるもの 53 / 53 / 49 個、`.c` だけにあるもの 1 / 1 / 1 個。前者は処理系の定義済みマクロ(`_WINDOWS`、
  `__TURBOC__`、`_LARGEFILE64_SOURCE` など)を条件にした指令だけの分岐で、`.i` からは判定できない(両方の枝の定義が残る)。
  後者はコマンドラインの `-DHAVE_UNISTD_H` に依る `Z_HAVE_UNISTD_H`(コマンドラインの `-D` は `.i` に残らないので未定義と
  判定する)。マクロ以外のノードは adler32 で差 0、deflate で `src_text` 2 個、gzlib で `from_macro` 4 個・`src_text`
  23 個。いずれもシステムヘッダのマクロ(`NULL`、`SEEK_SET` など)が `.i` では見えないことによる。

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

- 桁(`col`)の単位は **文字(Unicode のコードポイント)**、1 始まり。C の規格は桁を定めていない。clang・libclang・
  clang-query は UTF-8 のバイトで数えるので、比べる検査はすべて clang の桁を文字に直してから比べる
  (`c_clang_oracle.char_column`。`.i` の asm の桁、`_place`、libclang の `_file_location`、`c_node_map` の `.`/`[` の位置と
  clang-query、check_c_variants の最初のエラーの位置)。ケース `c06_unicode_columns.c`(コメント・文字列・UTF-8 の識別子・
  UCN の識別子の後ろのノード)で確かめる。
- 位置の規則: AST の辞書から作るノードはその辞書の位置。`File` は 1 行目、`Entry` は関数定義の先頭行、`Exit` は関数定義の
  末尾行、`Var` の `line`/`col` は宣言された名前のトークン、`text` は名前から宣言子(初期化子を含む)の終わりまで
  (`char buf[10];` の `buf` は `buf` の桁で text `buf[10]`、`int *z;` は text `z`。text の先頭のトークンが `col` にある)、
  typedef の Type も同じ規則、メンバ名の `Use` はメンバ名のトークン(`p->next->value` の
  `value` はその桁)、`Unresolved` は最初に出会った箇所、組込み関数の `Func`(`builtin=True`)は最初の呼び出し箇所、
  `Macro` は `#define` の行の名前の桁(元ファイルが読めなければ 0)。位置表に無い辞書は
  直前に位置を取れたノードの位置を使う(実測ではコーパス全体で 0 件)。`validate_graph` が全ノードを検査する。
- `text` は前処理後テキストを行マーカーを除き空白を詰めたもの(120 文字で切る)。
- `src_text` はマクロ展開前の、元ソースの綴り(そのノードの範囲に当たる元の行の文字列。コメントは空白に置き換え、空白の
  詰め方と 120 文字の切り方は `text` と同じ。複数行にわたる範囲は行を空白でつなぎ、範囲の中の前処理指令の行は除く。
  無効側の `#if` の中の行は元ソースのまま含む)。`src_text_exact` は、範囲の最初と最後のトークンがどちらも同じ元ファイルの
  行に見つかったとき真(展開をまたがない)。マクロ展開の中で生まれたノード(`col=0`)は、そのマクロ呼び出しの綴り
  (`MAX(a, b)`。行の上の呼び出しのうち、本体にノードの先頭のトークンを含む最初のもの)を入れて `src_text_exact=False`。
  範囲の始めか終わりがマクロ呼び出しの中に入るときは、その呼び出し全体まで広げる(`adc > TH`: `text` は `adc > 512`)。
  終わりは、最後のトークンを本体に含む呼び出しのうち範囲の始めに最も近いもの(行の最後のマクロまで伸ばさない:
  `if (s >= B) s -= B;` の条件は `s >= B`)。それでも `text` のかっこ `( [ {` が釣り合うのに `src_text` が釣り合わなければ、
  最後の行を「マクロ呼び出しの終わり、無ければ最長の前方」で釣り合う所まで切り直し `src_text_exact=False`。
  `src_text_exact=True` でも、マクロ名を含まないのに `text` と違えば(綴りの突き合わせが別のトークンを拾った)偽にする。
  検査は `tools/conformance/check_c_source_text.py`(コーパスごとに かっこ不一致 / exact なのに元ソースと違う /
  exact でマクロ無しなのに text と違う / 元の行に無い を数え、どれかが 0 でなければ終了コード 1)。
  2026-12-07: zlib 45,012・Tri-View 1,910・c_cases 5,070 ノードで全項目 0(直す前はかっこ不一致 468 / 42 / 21)。
  関数形式マクロの呼び出しのかっこは出力にトークンを作らないので、`col` を求める突き合わせでも使わない。
  元の行を読めないノード(システムヘッダ、読めない `/mnt`・`/usr` のファイル)、`File`・`Entry`・`Exit` は `src_text=None`。
  `Macro` は `#define` の行。実測(全コーパス、システムヘッダ以外の 627,855 ノード): `src_text` が入る 98.24%
  (入らないのはほぼ `File`/`Entry`/`Exit`)、`src_text_exact` 78.88%(sqlite 86.89%、マクロの多い lua 58.34%・
  c-testsuite 59.63%(うち 00200.c 一本で 7,563 ノード))。
- `File` ノードの `in_system_header` は、システムヘッダとして取り込まれたファイルだけ真(§12.1.1)。
- `Macro` はシステムヘッダ以外で定義されたものだけを作る。
- 宣言の初期化は `Ope(Init)` ではなく `Var -ast(init)-> 式` で表す(`Ope.type=Init` は使わない)。初期化子の並びと指示子は
  `Init`(`list`/`field`/`index`)。`(T){…}` は `Ope(CompoundLiteral) -init-> Init(list)`。
- `Ope(Builtin)`: `__builtin_va_arg`、`__builtin_offsetof`、clang が `CallExpr` にしない組込み(`__atomic_*` のうち
  `AtomicExpr` になるもの、`__c11_atomic_*`、`__builtin_choose_expr` など)。これらは `Call` ではない。
- 追加の属性: `Var.is_definition`(大域)、`Var.address_taken`、`Var.value`(列挙定数で値が解けたとき)、`Var.implicit`
  (`__func__`)、`Var.anonymous`(無名メンバ)、`Func.type`(関数型の綴り)、`Func.builtin`、`Use.partial`(§12.6)、
  `Ope.operand_type`(sizeof/alignof/va_arg/offsetof の型名)、`Type.type`(typedef の綴り)。
- 型のメンバは `Type -ast(member)-> Var` と `Type -type(member)-> Var` の両方を持つ。
- 型の中の式もノードにする(呼び出しは `Call`): 配列の要素数は `-ast(size)->`(宣言子の Var・引数・メンバ・typedef の Type・
  型名を取る Ope)、ビット幅の式は `メンバ Var -ast(width)->`、列挙子の値は `列挙子 Var -ast(value)->`、`_Static_assert` は
  `Ope(StaticAssert) -cond-> 式, -message-> Str`(ファイル・ブロック・構造体のどこでも。cfg の節点にはしない)。
  `size` 辺の属性 `derivation` は外側の型から その要素数までの型構成子の綴り(`[]`、`[][]`、`*[]`、`()[]`)。typedef の要素数は
  型の木の順(内側の要素型が先)、それ以外は宣言子の順に `index` を振る。
- 値は解けたときだけ入れ、推測で埋めない: `Num.value`(字句が整数・浮動小数・文字として読めたとき)、列挙子の `value`
  (リテラルと既知の列挙子だけの整数式で解けたとき。解けない列挙子の後ろも値なし)、`bit_width`(同じ規則の整数、解けなければ
  `None`。式そのものは `width` 辺の先にある)。`sizeof` など型に依存する式は解かない。
- 解けない型は `Unresolved(what=type)` へ `type` 辺を張る: 見つからない型名・型の求まらない `typeof(…)`(`reason=typeof の型を求めていない`)。
  `typeof(型名)` と、定数式の評価器の `type_of` が型を知っている式(宣言された変数・関数、その呼び出し、メンバ、添字、
  演算など)の `typeof` はその型(2026-12-10。以前はどれも Unresolved だった)。
  翻訳単位内に定義の無い struct/union/enum(使われているもの)は `Type(is_complete=False)` を残したうえで
  `Type -type(relation=unresolved)-> Unresolved(what=type)`。`reason` は、オブジェクトの型(`extern` 以外)やメンバ参照に
  使われていれば「定義が無いのに完全型として使われている(不完全型)」、ポインタ越しだけなら「翻訳単位内に定義が無い(不完全型)」。
- 初期化子の並び `Init(list)` は、指示子のせいで意味上の初期化の順(clang が出す形)と書いた順が違う・同じ部分を上書きする・
  位置が求まらない(範囲指示子、非定数の添字)とき `reordered=True`。
- `_Generic` の各関連は `Ope(Generic) -ast(value)-> 式`、辺の属性 `association` に型名または `default`。

### 12.4 名前解決と呼び出し

- ブロック内の `extern` 変数宣言(2026-12-10): 実体はファイルスコープの Var 1 つのまま(ノードを作らない)で、その宣言の位置
  (名前のトークン。clang のブロック内の VarDecl の loc)はブロックからの `decl` 辺の `decl_place` に持つ(ブロック内の関数宣言と
  同じ)。ファイルスコープの初期化子などその Var の子は関数の部分木に入らない(`c_node_map` は `decl_place` のある Var の
  下を辿らない)。その宣言に書かれた式(`extern int a[10];` の要素数)は関数のもの(clang のブロック内の VarDecl の型):
  ファイルスコープの Var の子にはせず、`decl` 辺の `decl_children`(ノードの並び)に持つ(`c_node_map` はそれを辿る。
  監査 audit6 R34)。そのブロックでの合成型(C17 6.2.7p4)はそのブロックの中だけ: ブロックを出るとファイルスコープの
  宣言の型に戻る(`int a[]; void f(void) { extern int a[3]; } int z = sizeof a;` の `sizeof a` は不完全型のエラー。R15)。
  ファイルスコープの宣言がまだ無かったときも、後のファイルスコープの宣言はその型と互換かを調べる(clang の再宣言の鎖:
  `void g(void) { extern int v; } long v;` はエラー)が、合成型は作らない(`hidden_ft`)。
- 配列の再宣言の型(2026-12-10、C17 6.2.7 の合成型): 宣言ごとに、それまでの宣言の要素数と合成した要素数を Var の `decls` の
  記録の `array_lengths` に入れる(`int a[]; int a[4];` は [None] と [4]、`int c[2]; extern int c[];` の 2 つ目は [2])。
  Var の `array_lengths` は最後の合成。`check_c_graph.constants_from_graph` は `extern` でない各宣言の記録を clang の宣言ごとの
  型と比べる。
- GNU の局所ラベル: 宣言の `Label(declaration=True)` と文の `Label(local=True)` は 1 つのラベル(clang の LabelStmt の
  LabelDecl は `__label__` が作ったもの)で、どちらも `declared_at`(宣言の [行, 桁])を持つ。
- 関数の `direct`/`external` は翻訳単位の末尾で決める(後方に定義があれば `direct`)。ブロック内の関数宣言・`extern` 宣言は
  ファイルスコープの同名の実体を指す。
- `builtin` は宣言の無い `__builtin_*` / `__sync_*` / (`AtomicExpr` でない)`__atomic_*` / `__c11_atomic_*` の呼び出し。
  呼び先名は **書かれた名前**(`__sync_fetch_and_add`)。clang は GCC の多重定義の `__sync_*` を被演算子の大きさの組込み
  (`__sync_fetch_and_add_4`)に解決して AST の呼び先にするが、Orion は被演算子の型を求めないので大きさを決めない。比較
  (`check_c_graph._written_calls`)は両側の呼び先名から `_1` `_2` `_4` `_8` `_16` を外して比べる(明示的に大きさつきで
  書いた呼び出しも同じく)。
- 関数ポインタの候補は §6.4 の解析で集める(初版は変数名だけで引く推移閉包だったが、置き換えた)。`(*f)(x)` や
  `(&f)(x)` の `f` が関数なら、それ自体が候補になる。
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
- GNU 文式の中の文は、それを含む文の直前に並べる。ループ条件・更新式の中の文式の文へは、戻り辺(`loop-back`、`continue`)も
  入る(条件を評価し直すたびに通る。2026-12-10。以前は初回だけ)。
- noreturn の呼び出し・定数条件の扱いは §6.2(clang の CFG に合わせる)。枝 `noreturn` は `model.NORETURN`。

### 12.6 dfg

- 定義の箇所: 初期化子を持つ局所 `Var`、`Entry` での引数(引数の `Var`)、`write`/`readwrite` の `Use`。辺は定義の箇所 → 読む `Use`。
- 部分的な書き込み(`s.a = …` の `s`、配列 `a[i] = …` の `a`)は `Use.partial=True` で、殺さない定義(gen のみ)。
- 対象は関数の局所変数と引数だけ。1 つの文の中の評価順は区別しない(文の入口に届く定義を、その文の中の読みすべてが受ける)。
- 評価されない被演算子(`sizeof` / `_Alignof` の式、`typeof`(`__typeof__`)の式、`_Generic` の制御式)の中は、書かれた
  ノードは ast の層に作る(clang の AST・libclang の TypeLoc と同じく書かれたものを示す)が、読み・書きは dfg に入れず、
  その中の文式の文は cfg の節点にしない(2026-12-10。以前は `sizeof(({ x = 3; }))` の文が cfg に並んでいた)。
- 可変長配列の要素数の式(2026-12-10、監査 audit4 の e31 を受けて clang の CFG に合わせた: `CFGBuilder` の `FindVA` は型の
  先頭の配列だけを見る): 実行時に評価される(読みが dfg に入る)のは、宣言された物・typedef の先頭の配列の要素数
  (`int a[n]`)と、`sizeof` の型名の先頭の配列の要素数(`sizeof(int[n])`)。`_Alignof(int[n])`、ポインタの先の配列
  (`int (*p)[n]`、`sizeof(int (*)[n])`、キャスト `(int (*)[n])p`)、構造体のメンバ、`_Alignas` の型、`sizeof` の式の被演算子
  (`sizeof a` の `a` が可変長配列でも)の中は評価されない扱い(ノードは作る)。プロトタイプの引数の要素数も評価されない。
- `static` の局所変数の初期化子は定義の箇所にしない(§6.3)。

### 12.7 結合(§7 の補足)

`merge_graphs` は、外部結合の Func/Var は名前、File はパス、Type・Macro・ファイルスコープのメンバと列挙定数は
`file`+`line`+`name`、名前ごとの Unresolved は名前で 1 つにする。代表は、初期化子つきの定義 > 暫定定義 > 宣言 の順。
ODR 違反の 2 つ目以降の定義は `(種類, 名前, "odr", 番号)` の別の鍵で別ノードにする。それ以外の ID が衝突したら(ヘッダで
定義された `static` 関数の中身など)`@<翻訳単位のパス>` を付けて別ノードにする。他の翻訳単位で定義された呼び先への
`external` の Call は `direct` に直す。`implicit` の Unresolved 呼び先は、外部結合の定義があればそこへ付け替える(§6.1)。
全体の `root`(全翻訳単位で同じなら)と `schema` も `g.graph` に入れる。

プロジェクトの検証(`tools/conformance/check_c_project.py`): zlib(15 ファイル)と Lua(34 ファイル)を `.c` から
`build_project` で作る。前処理は oracle の `.i` と同じ設定(manifest の `-I`/`-D` と、fetch_c_corpus の `CPP_FLAGS` の
GCC 版の偽装 `-D__GNUC__=4 -D__GNUC_MINOR__=2 -D__GNUC_PATCHLEVEL__=1` を `-U__GNUC__ …` と組で)。正解は全ファイルの
oracle の JSON(関数ごとの `storage` は c_clang_oracle.py が clang の `storageClass` から記録する)から、リンカと同じく
「呼び出し元ファイルの static → プロジェクト内の外部結合の定義 → 外部」の順に呼び先を決めて作る
(呼び出し元ファイル, 呼び出し元関数, 呼び先を定義しているファイル, 呼び先関数, 回数)の集合。Orion 側は結合グラフの
call 辺の先の Func(`is_definition` とその `file`)から同じ集合を作る。ファイルをまたぐ辺・同じファイルの辺・外部への
呼び出し・static 関数の集合がすべて一致して合格。

2026-12-07 から正解側の呼び先は §7 の規則 1〜5 で決める。oracle は関数ごとに `linkage`(どれかの宣言が static なら
internal)・`inline_definition`・`weak`(`WeakAttr`)を記録する。`inline_definition` は規則でなく clang のオブジェクトファイル
から決める(2026-12-11、監査 audit8 R23): `inline` の宣言のある外部結合の定義のうち、`clang -c` の結果に `llvm-nm
--defined-only` で外部の記号が無いもの(GNU89 の `gnu_inline` も C99 の規則も clang のとおり)。
期待する警告は「強い定義が 2 か所以上 → warn 1 件」「weak だけが 2 か所以上 → info 1 件」で、定義された関数の数とともに
Orion の `warnings` と突き合わせる。`--cases` は `tests/conformance/c_projects/` の 12 プロジェクト(検証役の 11 個の写し +
ファイルにあるインライン定義の `p12_inline_in_c`)を一時フォルダに写し(compile_commands.json の絶対パスは写し先に
書き換える)、翻訳単位ごとのフラグで前処理 → oracle(厳密→寛容)と `build_project` を比べる(pytest:
`tests/conformance/test_c_projects.py`)。clang も Orion も失敗する翻訳単位は比較から外し、片方だけ失敗したら差に数える。

### 12.8 §11 の検証の読み方

`tools/conformance/check_c_graph.py` は (a) 起点の File ノードからの `ast` 辺(`definition=True`)を `index` 順に、
(b) 関数の `body` 以下を `ast` 辺の `index` 順に前順で歩き、`resolved` が `direct`/`external`/`builtin`/`implicit` の
Call について呼び先名(§6.1: `call` 辺 `certainty=direct` の先の Func の `name`、`implicit` は `certainty=unresolved` の先の
Unresolved の `name`)を、(c) 同じ走査で Sel/Loop の `type` を数える。起点の File は
`file` が行マーカーの綴りと同じもの、または `/mnt/<d>/` を `<D>:/` と読んだ `path` が同じもの。

正解は 2 段。第 1 段(厳密)は §11 の設定のまま。第 1 段で拒否されたファイルだけを第 2 段(寛容)にかける:
`-ffreestanding -Wno-error=implicit-int -Wno-error=implicit-function-declaration -Wno-error=return-type
-Wno-error=int-conversion -Wno-error=incompatible-pointer-types`(`main` の戻り値・引数の型は freestanding では検査されず、
残りは clang 16 以降で警告からエラーに格上げされたものを戻すだけ。どちらも AST はエラー回復を経ない完全なもの)。
oracle の JSON に `tier`(`strict`/`lenient`)と使った `flags` を記録し、第 2 段でも拒否されたものは対象外(理由と行つき)。
エラー回復後の AST とは比べない。

**Orion の寛容オプション**(2026-12-11、オーケストレータの裁定): Orion の既定は clang 18 の既定に従い、暗黙の int・暗黙の
関数宣言・-Wreturn-type・`main` の検査(hosted)を clang と同じ位置で拒否する。第 2 段は明示のオプション
`analyze_c_unit(…, lenient=True)`(CLI `--lenient`、`build_project` / `load_or_build` / `build_all_variants` も同じ
キーワード)で、`LENIENT_FLAGS` を付けた clang が受理するものだけを受理する:

| clang のフラグ | Orion の `lenient=True` |
|---|---|
| `-Wno-error=implicit-int` | GNU モードで暗黙の int(`main() {…}`、`static x;`、`register r;`、K&R の宣言の無い引数)を int として受理 |
| `-Wno-error=implicit-function-declaration` | GNU モードで宣言の無い関数の呼び出しを暗黙の宣言として受理 |
| `-Wno-error=return-type` | GNU モードで「void function should not return a value」「non-void function should return a value」を受理 |
| `-ffreestanding` | 両モードで `main` の検査をしない(戻り値が `int` でない、`inline`、引数が 4 つ以上・型が違う。厳密では `_Noreturn`・可変長も) |
| `-Wno-error=int-conversion` / `-Wno-error=incompatible-pointer-types` | GNU モードで互換でない整数・ポインタの変換(関数ポインタ・noreturn を含む)を受理(既定では §12.17.1 のとおり拒否) |

厳密モード(`-pedantic-errors`)では `-Wno-error=…` があっても拡張の診断はエラーのままなので、`lenient` が変えるのは `main` の
検査だけ。寛容モード(§13)は宣言されていない識別子と同じく、暗黙の int と暗黙の関数宣言を切り落とさずに残す。
検証は、寛容な段のファイルにだけ `lenient=True` を渡し、`LENIENT_FLAGS` を付けた clang と比べる: `check_c_graph`(.i と
`--from-source`)、`check_c_macro_origin`(oracle の `tier`)、`check_c_cases`(`run_tiered` の段)、`check_c_project`(どれかの
単位が寛容な段ならプロジェクト全体を `lenient`。厳密な段の単位には寛容で変わる書き方が無い)、`check_c_variants`(clang は解析と
同じ段だけで走らせる)。`check_c_pedantic` と監査は既定どうしを比べる。`check_c_graph.py` は 厳密で一致 / 寛容で一致 / 不一致 / 比較不能 / 対象外 を分け、
対象外は 1 件ずつ ファイル:行: 理由 を出す。

非標準ヘッダ(`conio.h`)を取り込むサンプルは、コーパスの取得先 `C:/tmp/orion-c-corpus/stub-include/` に置いた中身が空の
ヘッダを `-I` で足して前処理する(beginners だけ。manifest の `stub_headers` と `pp_report.json` の `stub_used` に記録し、
check の出力に「スタブヘッダ使用: N ファイル」と出す)。`getch()` などは暗黙の関数宣言になり、寛容の段で比べる。
サンプルのリポジトリには何も書かない。

正解側(`c_clang_oracle.py`)は `inner` に加えて `array_filler` を辿る(clang の JSON はフィラーの後ろの初期化子も
`array_filler` の下に入れる)。`OpaqueValueExpr` の下は辿らない(`a ?: b` の `a` の写しで、評価は 1 回)。

**正解役は 2 つ、比較不能の枠は無い**(2026-12-08 改訂): clang の JSON に出ない構文(宣言子・キャスト・複合リテラル・
`va_arg`・`__typeof__(式)` などの型の中に書かれた式、指示付き初期化子の並べ替え・上書き・GNU の範囲、過剰な初期化子)が
あっても、どの関数も必ず比べる。関数の本体を 2 通りに読む(`check_c_graph.facts_from_graph`):

| 読み方 | 正解役 | 読む範囲 |
|---|---|---|
| 意味上の形 (`calls` / `counts`) | clang `-ast-dump=json`(`c_clang_oracle`) | 本体。型の中に書かれた式(`role=size` のうち typedef と `sizeof`/`_Alignof` の型名の外側から連続した要素数を除くもの、`role=typeof`)は読まない。初期化子は Init の `semantic_index` の順(部分オブジェクトの順、GNU の範囲は添字ごとに同じ値を繰り返す)で、`excess` / `overridden` の項目は読まない |
| 構文上の形 (`syntactic_calls` / `syntactic_counts`) | libclang(`c_libclang_oracle.syntactic_facts`。カーソルの木 = 構文上の形と TypeLoc) | 引数と本体を書かれたとおりに全部(型の中の式、過剰・上書きされた初期化子も)。`_Alignas(式)`(`role=align`)だけは読まない: libclang は属性の引数を辿らない(JSON には `AlignedAttr` の下に出るので意味上の形で比べる) |

型名の要素数の並びは書かれた順(キャスト・複合リテラルは型名の要素数を被演算子・初期化子より前、`index` -50 から)。
意味上の形が求められない関数(型の分からない初期化子)は「semantic form」の不一致に数える(別枠にしない)。

**初期化子の意味上の形**(`CGraphBuilder.check_initializer`): C17 6.7.9 の手順で項目ごとに入る部分オブジェクト
(メンバ・要素の添字の列。かっこ省略、指示子による付け直し、無名のメンバを通る指示子、GNU の範囲 `[a ... b]` は添字ごと)を
求め、後の項目が同じ部分オブジェクト(またはそれを含むもの、共用体の別のメンバ)を初期化したら前の項目に
`overridden=True`、入る場所の無い項目に `excess=True`。残った値の部分オブジェクト順の位置を値のノードの `semantic_index`
(範囲なら複数)、項目数を Init(list) の `semantic_count` に入れる。複合リテラルの並びは外側の初期化子の中にあっても
自分の対象について求める。大きさの書かれていない配列は初期化子から要素数が決まる(`int a[] = {f(), f()}` は 2、
文字列は終端込みの長さ。C17 6.7.9p22。Var の `array_lengths` に入る)。

**落とされた項目の検査**(`check_c_cases.py`): libclang の構文上の形の各 InitListExpr の項目のうち、値のノードが clang の
JSON の意味上の形に 1 つも無いもの(= clang が捨てた・上書きで消した項目)の並びが、Orion の `excess` / `overridden` の
並びと完全一致すること。

**定数式の突き合わせ**(`check_c_graph.compare_constants`): 起点のファイルの宣言について、配列の要素数(変数の定義・
メンバ・typedef。`extern` の宣言は除く)、列挙子の値、case の値(範囲は 2 つ)、ビット幅(無名のビットフィールドも)、
`_Static_assert` の条件の値を、libclang(型の `get_array_size`、`enum_value`、`get_bitfield_width`、
`clang_Cursor_Evaluate`)と比べる。Orion の値は `graph/c_constant.py`(§12.15)。解けない定数式も不一致に数える。

libclang が無い環境では「libclang の正解役が無い」として失敗する(skip しない)。導入: `pip install libclang==18.1.1`
(Python バインディング)と LLVM 18.1.8 の `libclang.dll`(既定 `C:/Program Files/LLVM/bin/libclang.dll`、`ORION_LIBCLANG` で
変更)。カーソルの同一性は `CXCursor.data`(文・式は Stmt*、宣言は Decl*、参照は参照先と位置)で判定する
(`clang_hashCursor` は 32 ビットのハッシュで、sqlite3.c の規模では衝突する)。

**呼び先の定義行**: oracle は呼び出しごとに、呼び先の定義(その翻訳単位の FunctionDecl の本体つき)の行
(`call_defs`。無ければ null)も記録し、呼び先名が一致した関数ではこれも比べる(暗黙に宣言された呼び出しが後方の
定義へ結ばれているか、など)。2026-12-07 時点のコーパス 423 ファイルで不一致 0・比較不能 0。

**検査が壊れを見つけるか**(`tools/conformance/check_c_mutations.py`): 本体を壊すパッチ(検証役の 5 通り、前回までの
壊し方 9 通り、インライン定義・weak の 2 通り)をメモリ上で当て(`ORION_MUTATION` と `mutation_hook/sitecustomize.py`
で全子プロセスに効かせる。ソースは書き換えない)、cases / graph / project --cases / cache / pytest(tests/graph)の
どれが終了コード非 0 になったかを表にする。壊していない状態で全検査が通り、かつ全パッチがどれかの検査に検出されて
終了コード 0。`check_c_cases.py` は `expected.json` からの行の変化(比較不能の理由が増えたなど)も終了コード 1 にする。

`check_c_graph.py` の表は、全関数が両方の正解役と一致したファイルだけを「一致」(strict / lenient)に数える。
比較不能の欄と `--max-not-comparable` は廃止(2026-12-08)。秒数は Orion の解析(前処理・構文解析・グラフ)だけで、
libclang の時間は別に出す。

構文別の小さな回帰コーパス(`tests/conformance/c_cases/`、`tools/conformance/check_c_cases.py`): 検証役の自作ファイル
(再監査 34 本・前回 24 本)を写し、各ファイルを前処理 → oracle(厳密→寛容)→ グラフ → 両方の正解役と比較し、結果(一致 /
Orion が受理できない / clang が拒否)を `expected.json` に固定する(`tests/conformance/test_c_cases.py`、clang か
前処理系が無ければ skip)。大きなコーパスに 1 件も無い `?:` 省略形・case の範囲もここで守る(case の範囲を 2 個と数える、
`?:` の条件を 2 回数える、と壊すとこのテストが落ちることを確認済み)。

### 12.8.1 意味検査(2026-12-11 に書き直し、監査 audit7)

以前の題は「意味検査をしないことによる差」だったが、いまの Orion は clang 18 が拒否するものを、clang と同じ位置・同じ順で
拒否する。型と宣言の検査は §12.17.1、定数は §12.15 と §12.18、noreturn と CFG は §6.2。正解役は §11 と §12.1.3 のとおり
(GNU モード: clang `-std=c17 -fgnu-keywords` と GNU cpp、厳密モード: clang `-std=c17 -pedantic-errors`、寛容: `LENIENT_FLAGS`)。
**既知の差は置かない**: 差が見つかれば直す。以前ここに並べていた項目は、いまはすべて clang と同じ(各項目のケースは
`tests/conformance/c_pedantic/a7_sema1281_*.c` ほか、`check_c_pedantic.py` で両モードを比べる):

- 暗黙の関数宣言との衝突(寛容な段): 暗黙の宣言は clang と同じく後の宣言の「前の宣言」(`int ()`)。互換でない型は
  `conflicting types`、`static` は `static declaration of 'f' follows non-static declaration`、同じ名前の変数は
  `redefinition of 'f' as different kind of symbol`。いずれも新しい宣言の名前の位置(audit7 K1)。typedef は衝突しない。
- `typedef int T; void q(void){ static T; }` は clang も警告つきで受理し、Orion も受理する(何も宣言しない)。
- GNU asm(§12.1.2): 制約の文字、出力が変更できる左辺値であること(関数・列挙定数・`const`・`const` のメンバ・右辺値を選ぶ
  `_Generic` / `__builtin_choose_expr`・実数の `__imag__` は `invalid lvalue in asm output`)、キャスト(ビットを変えないキャストは
  その左辺値の位置、他はキャストの位置で `invalid use of a cast in an inline asm context requiring an lvalue`)、メモリ制約の
  ビットフィールド(clang の文言のまま、出力では "asm input"、入力では "asm output")、メモリだけの制約の入力が左辺値で
  あること、破壊リストのレジスタ名(`ORION_CLANG_TARGET` の対象ごとの clang 18 の名前と番号: x86-64 は 213 個・165 未満、ARM は
  113 個・96 未満、AArch64 は 261 個・226 未満。1 つの `%` / `#` を前に置ける。`memory` `cc` `unwind`。表
  `graph/c_asm_registers.py` は `tools/conformance/gen_c_asm_registers.py` が clang に候補 1,490,883 個を試して作る)、
  一致制約の型の大きさ。順は clang の ActOnGCCAsmStmt(出力、入力、破壊リスト)。
- 厳密な C17 での `asm("")`: 暗黙の関数宣言の呼び出しとして「call to undeclared function」で拒否する(§12.17)。
- 可変修飾型(VLA へのポインタなど)の変数・typedef の有効範囲への `goto`・`asm goto`・`switch` の `case`、`goto *p` が
  届きうるラベル(アドレスを取られたラベル)への飛び込み(`cannot jump from this indirect goto statement to one of its
  possible targets`、直接の goto の検査の後)、アドレスを取るラベルの無い関数の `goto *p`(`indirect goto in function with no
  address-of-label expressions`)。
- 暗黙の関数宣言・暗黙の int・`-Wreturn-type`・`main` の型: 既定で両モードとも clang の位置で拒否し、`lenient=True`(§12.8)
  で受理する。
- 互換でない型(`-Wint-conversion`、`-Wincompatible-pointer-types`、noreturn の関数ポインタへの普通の関数: §6.2)、宣言の
  型の衝突(`int f(void); long f(void);`)、修飾子を落とす `return __func__;` など: §12.17.1 のとおり clang の位置で拒否する。
- 引数の型(audit7 R8): 不完全な要素型の配列の引数(`struct S; void f(struct S a[]);`、`void a[]`、`int a[][]`、引数の中の
  関数宣言子・K&R の宣言・型名・プロトタイプの中で初めて出る `struct S` も)は、引数がポインタに直される前の型で clang の
  ActOnParamDeclarator と同じく `[` の位置で `array has incomplete element type`。関数定義の引数の不完全な型は名前の位置で
  `variable has incomplete type`。前方宣言だけの `enum E`(固定の基底型なし)は不完全な型。
- 意味のエラーと構文エラーの順: clang と同じく位置の順(§12.18-7)。宣言されていない識別子は、clang の遅延した綴りの訂正
  (TypoExpr)と同じく、その完全式(括弧・キャスト・添字の中で閉じる部分式を含む)の途中で見つかった構文エラーの後に報告する。
  文の最初の識別子は clang の ClassifyName と同じくすぐに報告する。

**監査 audit3(2026-12-10)の記録**(検証役の `summary.py` の数え方の違いで、clang と Orion の結果の差ではないもの):
- `__builtin_*` などの組込みの呼び出しの `Func(builtin=True)` を最初の呼び出し箇所に作る(§12.3 の規則。呼び出し辺の先が要る)。
  clang には見える宣言が無いので、宣言を数える比較では Orion だけにある(g08 k04 k05)。
- `__sync_*` の呼び先名(上の §12.4)。
- `__func__` の暗黙の `Var(implicit=True)` と、それへの Use(§12.3 の追加の属性。clang の PredefinedExpr は宣言を参照しない。
  全ノードの比較は Use を PredefinedExpr と比べ、暗黙の Var は比べない)(m10)。
- `__label__` の宣言の Label(clang の LabelDecl、DeclStmt の中)と文の Label(LabelStmt)。検証役の数え方は LabelStmt だけ
  (g10)。両者は `declared_at` で結ばれる 1 つのラベル。
- `&&label` のラベル名の Use(clang の AddrLabelExpr の LABEL_REF。検証役は DeclRefExpr / MemberRefExpr だけを数える)(g06)。
- 無名の構造体・共用体のメンバを通る参照: clang は無名のメンバの暗黙の MemberExpr を作る。Orion は透過(§12.3)(n12)。
- `a ?: b` の `a`: libclang は OpaqueValueExpr の元を 2 度見せるので参照が 2 回数えられる。評価は 1 回(g02)。
- (以前の差、2026-12-11 の監査 7 で解消)関数宣言(定義でないもの)の引数の型に書かれた式は、要素数がどれか 1 つでもあれば
  ノードにし、引数を `Var(prototype=True)` にする(§12.17 の表の後の項、§12.20.1)。
- 厳密モードの比較の相手は `-pedantic-errors`(§12.1.3): 検証役の「STRICT accept」(`-pedantic` なしの clang -std=c17 との比較)
  で clang が受理し Orion が拒否するものは、すべて `-pedantic-errors` が拒否するもの。「STRICT-vs-pedantic」で残るのは
  `-Wstrict-prototypes`(n04 v13、従わないと決めた)と暗黙の関数宣言(v08。意味検査)。
- 暗黙の int・暗黙の関数宣言を clang の厳密な段が拒否する(n03 n05 r23 の GNU)。

### 12.10 グラフのキャッシュ

`orionparser.graph.cache`:

```python
load_or_build(path, include_dirs=(), defines=(), root=None, cache_dir=None, use_cache=True, **options) -> nx.MultiDiGraph
# g.graph["cache"] = {"hit": bool, "key": str, "path": str, "seconds": float[, "write_error": str]}
invalidate(path=None, cache_dir=None) -> int     # path 省略で全消去。消した件数
```

`options` は `analyze_c_unit` の `system_include_dirs` / `undefines` / `forced_includes` / `standard`(compile_commands の
ファイルごとのフラグ)。既定の置き場所は環境変数 `ORION_CACHE_DIR`、無ければ `%LOCALAPPDATA%/orion-parser/cache`(Windows)/
`~/.cache/orion-parser`。

- キー: 入力の絶対パス・内容の SHA-256・include_dirs・defines・options・root・GNU モード・前処理系の名前と版・
  `model.GRAPH_SCHEMA_VERSION`(グラフの形を変えたら上げる。現在 3)を JSON にした SHA-256。options は `analyze_c_unit` の
  既定と違う値をすべて入れる(偽の値も: `gnu_extensions=False`、`lenient=True`、`tolerant=True` …。2026-12-11 まで偽の値を
  落としていたため、厳密モードの要求が GNU モードの既定のエントリに当たっていた)。既定と同じ値は入れない(同じグラフ)。
- 1 件 = `<key>.pickle`(グラフ)+ `<key>.deps.json`(読んだ全ファイル(Windows から開けるもの)のパス・更新時刻・
  大きさ・SHA-256 と、キーの材料)。ヒットの判定は、まず更新時刻と大きさ、違えば内容の SHA-256 を比べ、内容も違えば
  作り直す(取り込んだヘッダを直しても無効になる。更新時刻だけ変わったときは時刻を書き直してヒット)。
- 読めない・壊れた・版の違うエントリは黙って作り直し、壊れたファイルは消す。書き込みは一時ファイル → rename。

2026-12-07 改訂(監査 3):

- **内容の照合は既定で毎回**(`ORION_CACHE_VERIFY=hash`、既定)。同じ大きさで中身を変え更新時刻を戻したヘッダでも
  作り直す。`ORION_CACHE_VERIFY=stat` は更新時刻と大きさが同じなら照合を省くが、記録時刻から 2 秒以内に更新された
  ファイル(racy-git の規則)は照合する。実測(sqlite3.c、依存 1 ファイル 9.1 MB): hash 7.0 ms / stat 0.1 ms、
  別プロセスでの読み込み全体 1.31 秒(hash)/ 1.31 秒(stat)で差は見えない。
- **見つからなかった取り込み候補**(`deps.json` の `absent`): 前処理系は `#include` の書き方も探した場所も出さないので、
  取り込まれた各ヘッダを、それを含む最も深い探索ディレクトリ(主ファイルのフォルダ → `-I` → `-isystem` の順)からの
  相対パスとみなし、それより前に探すディレクトリに同じ相対パスで置かれうる場所のうち、今は存在しないものを記録する。
  そこにファイルができたら作り直す。限界: ヘッダからの相対の `#include "…"`(取り込んだヘッダのフォルダ)、
  `#include_next`、前処理系の組込みのシステムディレクトリ(WSL 内の `/usr/include` など)、マクロで作ったヘッダ名の
  候補は記録しない。
- **見た名前すべて**(2026-12-11、監査 audit5): 組込み前処理系は存在を調べたファイル名をすべて記録する(`Result.probes`:
  `#include` / `#include_next` の探索、`__has_include` / `__has_include_next`、`-include`)。見つからなかったものは
  `absent` に足し(できたら作り直す。探索で後のディレクトリに進んだ手前の場所も、`__has_include` が偽だった名前も)、
  見つかったものは `present`(消えたら作り直す。真だった `__has_include` は何も読まないので `deps` に無い)。
- **書き込みの競合**: `os.replace` が `PermissionError`(Windows で他のプロセスが開いている)なら 8 回まで待って
  やり直す。最後まで失敗してもグラフは返し、`g.graph["cache"]["write_error"]` に理由を入れる(一時ファイルは消す)。
- **読み込みの制限**: pickle は `find_class` を制限した Unpickler で読む(許すのは実グラフで実測した
  `networkx.classes.multidigraph.MultiDiGraph` だけ。他は組込みの値)。細工した pickle は拒否して作り直す
  (仕込んだ印のファイルが作られないことをテストで確認)。JSON 形式も測った: sqlite3.c で 192 MB、読み込み + グラフの
  組み直し 4.12 秒(制限つき pickle 1.07 秒)で 2 秒を超えるため pickle のまま。キャッシュフォルダは他人が書ける場所に
  置かない(README に記載)。
- 検査: `tools/conformance/check_c_cache.py`(zlib 15 ファイル: キャッシュから読んだグラフと作り直したグラフのノード・
  属性・辺(多重集合)・グラフ属性が同じ、同じ中身で更新時刻だけ変えたヘッダはヒット、同じ大きさで中身を変え時刻を戻した
  ヘッダは作り直し)。
- WSL 内のシステムヘッダ(`/usr/include` など)は Windows から読めないので依存に入らない(更新されても無効にならない)。
- 実測(sqlite3.c、`-D_POSIX_C_SOURCE=200809L`、wsl-gnu-cpp、別プロセスで計測): キャッシュ無しの構築 26.9 秒
  (353,975 ノード・696,872 辺、最大 1,701 MB)、構築 + 保存 28.1 秒(保存は約 1.2 秒)、キャッシュのファイル 90.7 MB、
  別プロセスでの読み込み 1.56 秒(最大 796 MB)。読み込みが数秒以内なので、関数単位の部分読み込みは作っていない
  (エンジンは `load_or_build` だけを呼ぶ)。

2026-12-11 改訂(監査 audit8 R24): 読まないで翻訳単位を変えるものも依存にする(§12.21.3)。

- `stamps`: GNU モードの `#pragma once` の同一性(§3)が比べたファイル(飛ばしたものも読んだものも)の大きさ・更新時刻(秒)・
  中身。ハッシュの照合だけでは、同じ中身で時刻を変えたファイル(同一でなくなる / 同一になる)を見落としていた。
- `probes`: 前処理系の存在の問いと、その答え(sysroot の中は各部分の大文字小文字、`a/../b` は a のフォルダが要る)。
  引くときは `preprocessor.file_found` で同じ問いをし直す(以前は `os.path.isfile` で、大文字小文字だけ違う名前を見分けなかった)。
- `clock`: `__DATE__`(同じ日だけ当てる)、`__TIME__`(当てない)、`__TIMESTAMP__`(そのファイルの今の更新時刻の綴りと比べる)。
- キーに `ORION_CLANG_TARGET`(厳密モードの clang のターゲット)と、ファイル名・`-I` などを相対パスで渡したときの作業フォルダ。

2026-12-12 改訂(監査 audit9 D12): 調べた道筋のフォルダはすべて依存にする(§12.22.2)。

- `probes` の名前は `..` を畳まないで記録する(以前は `os.path.abspath` で `sub/../top.h` を `top.h` にしていたので、`sub` を消しても
  `top.h` が見つかる問いに見え、作り直しは `No such file or directory` になるのにキャッシュは `hit` だった)。POSIX は `a/../b` を
  `a` を通って引くので `a` が要る(`a/./..` も同じ。`preprocessor._dotdot_exists` が `.` を飛ばして `..` の手前のフォルダを順に調べる。
  以前は直前の部分が `.` だと調べなかった)。
- `dirs`: 与えた探索ディレクトリ(`-I` / `-iquote` / `-isystem` / `-idirafter`)ごとに、前処理系がそれをディレクトリとして使えたか
  (フォルダがあり、`..` の手前のフォルダもある)。引くときに `preprocessor.dir_usable` で同じ問いをし直す。`-I inc1/../inc2` は
  `inc1` が消えると探索から外れ(`#include <top.h>` が見つからない)、`inc1` ができると戻る。
- `-include` のファイルも同じ問い(`..` の手前のフォルダが要る)に通す。
- エントリの形が変わったのでキーに `CACHE_FORMAT`(現在 2)を入れた(古いエントリは当たらない)。`GRAPH_SCHEMA_VERSION` は同じ。
- 外部の前処理系(WSL の GNU cpp)の道筋は引き続き記録しない(上の限界)。

CLI の `analyze` / `graph` は既定でこのキャッシュを通す(`--no-cache`、`--cache-dir DIR`)。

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
定義済み関数を `cut="stop"` にし、名前を warnings に並べる(上限の層にある葉は切っていないので `cut` にしない)。
同じ 2 関数の間の呼び出しは 1 本(`weight`=回数、2 回以上ならラベルに `×N`。certainty は direct > candidate > unresolved
の強い方)。Unresolved への辺は(`direct`・`candidate` と書かれていても)`unresolved` に読み替える。Unresolved への呼び出しごとに warn
(理由と呼び出しの位置)、定義の無い関数は info で 1 行。`symbol` 省略時はファイル内の全定義関数と、その直接の呼び先。

**DFD**: 対象が変数なら Var が `store`、ref 辺の Use を含む文(ast を上へたどった最初の cfg 節点。大域の初期化子なら
その Var)が `process`。`write`/`readwrite` は process → store の `data-write`、`read`/`readwrite`/`addr`/`call` は
store → process の `data-read`(`addr`・`call` はラベル付き)。初期化子のある宣言は `<Var ID>@decl` の process。
局所変数・引数は dfg 層から process → process の `flow`「定義→使用」(同じ文から同じ文への流れは省き、件数を info で出す)。
`address_taken` の変数は warn。同名の変数は `scope`(関数名)で選び、選ばなかった候補を info に出す。
対象が関数なら、関数が `function`、引数と読み書きする大域変数が `store`、未解決の識別子が `ghost`。

**構造体関連図**: 対象の Type から幅優先で、メンバ(`store`、label `名前 : 型[ : ビット幅][ = 値]`、辺「メンバ」)と、
メンバ・typedef の type 辺の先の Type(辺のラベル「型」「ポインタ」「配列」「typedef」)をたどる。type 辺の先が
Unresolved(what=type)なら `ghost`(detail = 理由)と warn「型 X を解決できない: 理由」(位置つき)。
参照の深さ `max_depth`(既定 3)を超える先とシステムヘッダの型の中身は展開せず `cut` + warn。不完全型は `ghost` + warn。

**差分**: `diff_views(old, new)` は、kind ごとの鍵(コールツリー=関数名、構造体=ID、DFD=(type,label,detail)、
フローチャート=(type,label))で、両方に 1 つずつしか無い鍵を先に対応づけ、残りを列の整列(difflib)で対応づける。整列の置換
区間で同じ type(DFD はさらに同じ detail = 同じ関数)どうしは `changed`(`previous` に旧ラベル)、対応の無いものは
`added`/`removed`(削除は旧図から残し、ID が衝突したら `@old`)。辺も `change` を持つ。コールツリーは §8.1 の
`reordered`/`moved` も付ける。`diff: {baseline, added, removed, changed, reordered, moved}` と `baseKind` を付ける。
フローチャートは判断・呼び出し先の列・ループの列が同じなら(差分の有無によらず)info「図不要の条件を満たす(…)」。
フローチャートのノードは比較のため `callees`(呼び出し先の名前の列)、`branch`(if/switch)、`loop`(for/while/do)を持つ。

**描画**: SVG はランク(逆辺を除いた最長路)・ダミー節点・重心法の並べ替え・左右から詰めた平均による横位置で配置する。
長い辺は行の中を垂直に通り、斜めになるのは行の間だけなので箱を横切らない。1 ランクだけの逆辺は右側を回す。
通過点(ダミー節点)が 4000 を超える図(実測: Lua の `luaV_execute` は GNU の `goto *` で cfg 辺 7943 本)では通過点を作らず、長い辺と逆辺を直線で描き、その旨を SVG の注意に出す(箱は重ならないが、線が箱を横切ることがある)。
ノードの `<g class="node">` に `data-id` `data-type` `data-change` `data-bbox`、辺の `<g class="edge">` に `data-from`
`data-to`(と `data-certainty`・`data-weight`)を付ける(テストが重なりと接続を検査する)。差分の文字は SVG がバッジ、
Mermaid/DOT が「【追加】」などの接頭辞、凡例はどの形式も図の中(SVG の `g.legend`、Mermaid の `subgraph legend`、
DOT の `cluster_legend`)。
Mermaid のラベルは `" # < > & | { } [ ] ; \` と `` ` `` を実体参照(`#quot;` `#lt;` `#35;` など)にする。
DOT は `\` → `\\`、`"` → `\"`、改行 → `\n`。

**エンジン**: ファイルごとのグラフを mtime つきでキャッシュし、`workspace/invalidate {file}` で捨てる(file 省略で全部)。
`resolve/symbol` はカーソル位置の識別子を元ソースの行から切り出し、(1) その行の同名 Use の ref 先、(2) その行で宣言された
同名の Func/Var/Type/Macro、(3) 囲む関数の局所 → 大域・列挙定数 → 関数 → typedef → タグ → マクロ の順で引く。
未解決(Unresolved)を指す名前とキーワードは `null`。SymbolInfo は `{name, kind, scope, line, endLine, file, detail, range,
id, column}`(scope は局所・引数=関数名、メンバ=`struct S`、他=ファイルの相対パス)。`graph/build` の `mode`
(`child`/`parent`)は呼び元/呼び先の深さを 0 にし、`scope` が `(global)` 以外なら DFD の変数選びに使う。図を作れない
(symbol が無い等)ときは空の Graph に `level=error` の warning を入れて返す。

- `variants`(Tri-View VisualizeRequest の `{スイッチ: boolean}`): true のスイッチを `-D` して前処理し直して図を作る
  (キャッシュのキーは (ファイル, defines))。false は未定義のまま(ソース内の `#define` は打ち消せない)で、その旨と固定した
  内容を info で出す。戻りに `variantState`(受け取ったもの)と `defines`(true のもの)を入れる。
- コールツリーは `workspace/analyze` 済みのファイルと対象ファイルを `project.merge_graphs` で結合したグラフ(§7)から引く。
  warnings に info「呼び元・呼び先は解析済みの N ファイルの範囲」とファイル名を必ず出す(未解析のファイルにしか無い
  呼び元は出せないため)。
- エラー(JSON-RPC 2.0 §5.1): 壊れたフレーム -32700、未知のメソッド -32601、引数の不足・型違い -32602(message に
  引数名と期待する形、data に `{invalid, expected}`)、解析の失敗 -32001(アプリ定義。message は解析器の理由で、
  構文エラー・前処理の失敗は元ソースの `ファイル:行:桁`、data に `{file, kind}`、kind は `not-found` /
  `preprocessor-missing` / `preprocess` / `syntax` / `io`)、それ以外 -32603。`initialize` の戻りは
`{engine: {name, version}, schemaVersion, scripts(パッケージのディレクトリ), capabilities, preprocessor, warnings}`。

### 12.11 元の綴りのラベル・構成の差分・Tri-View 実機(2026-12-07 追記)

**ラベル**: フローチャートと DFD の文のラベルは、元ソースの綴り `src_text`(マクロ展開前)で組む。組むのに使った
ノードのどれかの `src_text` が None なら、展開後の `text` で組み `labelSource: "expanded"`。元の綴りで組めたら
`labelSource: "source"`、展開後と違うときだけ `expanded` に展開後の綴りを持つ(例: adc.c 63 行 `adc > TH`、
`expanded = "adc > 512"`)。SVG はノードの `<title>` に「展開後: …」を出す。`build_view(…, labels="expanded")`
(エンジンは request の `labels`)で従来の展開後の表示に戻す。

**構成の差分**: 同じファイルを 2 つの構成で前処理し、`build_view(比較のグラフ, kind, symbol, baseline=基準のグラフ)`
で 1 枚にする(差分の印と凡例は §8.1)。エンジンは `graph/build` の `compare: {variants: {スイッチ: bool}}` を受け、
`variants`(無ければ既定の構成)を基準、`compare.variants` を比較とする。戻りに `compare: {base, target}` と、題名に
「(差分: 基準 → 比較)」。adc.c の adc_poll で FEATURE_A 無し → 有りは、`adc = filter(adc)`(61 行、variants
`["FEATURE_A"]`)が added、`#if FEATURE_A` の variant ノードが changed(detail「61–61 行は無効(解析外)」→「有効(この構成)」)、
削除は無し。variant ノードの `variants` は無効側・有効側とも自分の条件を含む(Tri-View の内蔵解析と同じ)。
Tri-View の差分レンズ(difflens)は内蔵解析だけで作られ(`extension.ts` → `host.builtin.visualizeDiff`)、外部エンジンには
問い合わせないので、`compare` は Tri-View からは来ない(CLI・他の利用者向け)。

**Tri-View の語彙に合わせた点**: コールツリーの `metrics.level` は Tri-View の階層番号(中心 L1、呼び先 L2…、呼び元
L0、L-1…)、中心に `metrics.center = 1`、関数の箱は `wamei`(和名が無ければ `""`)・`signature`(`ret name(params)`)・
`drillTo`(コールツリー)を持つ。フローチャートの呼び出しの箱は最初の定義済み呼び先へ `drillTo`。`location.endLine` は
出さない(Tri-View は箱自身の行範囲として読み、if/ループの end_line(文全体の末尾)を渡すと経路の塗り分けが崩れた: 実測で itest 2 件失敗)。エンジンは Tri-View 向けにコールツリーの関数の箱のラベルを `name()` にする(graphs.ts と同じ)。
`symbol/details` は `{unsupported: true}`(Tri-View は内蔵解析の詳細を使う)。

**エンジンのキャッシュ**: プロセス内(ファイル + defines + mtime)→ ディスク(`orionparser.graph.cache.load_or_build`、
取り込んだヘッダの変更も検出)→ 解析、の順。cache モジュールが無ければディスク段を飛ばす。`initialize` の
`cacheDir` / `useCache` で場所と有無を選ぶ(既定は cache モジュールの既定、環境変数 `ORION_CACHE_DIR`)。
`initialize.stats.cache = {memory, disk, dir}`、`graph/build.stats = {cache: memory|disk|miss, graphs: [{file, cache,
seconds}], seconds}`。`workspace/invalidate` はメモリとディスクの両方を捨て、`disk` に消した件数を返す。
環境変数 `ORION_ENGINE_LOG=<ファイル>` で、受けたメソッドを 1 行ずつ(時刻・メソッド・kind/file/symbol・結果・ms)追記する。

**図ごとの計算量**(2026-12-07): `views` はグラフ全体を図ごとに走査しない。索引(`views._Shared`)はグラフごとに 1 つ
(弱参照で保持、ノード数が変わったら作り直す。辺だけを足し引きしたら `views.forget(g)`)で、隣接は問われたノードだけ
networkx の隣接表から読み、関数の本体の前順は初めて要ったときに 1 回、名前の表(関数・変数・型・ファイル)は初回に
ノードを 1 回なめて作る。`build_view` の間は循環 GC を止め、エンジンはグラフを読み込んだ後に `gc.freeze()` する
(sqlite3.c のグラフは約 100 万オブジェクトで、図の途中に全世代の回収が入ると 0.2 秒かかった)。
実測(sqlite3.c、35 万ノード・70 万辺、メモリ命中): 2 枚目のフローチャート 0.003 秒、コールツリー 0.002 秒、
DFD 0.08 秒、構造体関連図 0.001 秒、2,986 ノードの sqlite3VdbeExec 0.3 秒。


### 12.12 #if の全分岐グラフ(2026-12-07 追記)

**定義**: 起点ファイルと利用者ヘッダ(システムヘッダ以外)の条件コンパイルについて、既定の構成で無効な枝も解析して
1 つのグラフに持つもの。各ノード・辺は `active`(既定の構成にあるか)と、あるグループの全ての枝には無いとき
`variant_constraints`({"ファイル:行": [枝番号]}。枝番号は `#if` が 0、`#elif`/`#else` が順に 1, 2 …、どの枝も選ばない
が枝の数)を持つ。`variants`(条件の列)は従来どおり。`orionparser.graph.variants.build_all_variants(path, …)`、CLI は
`graph --all-variants`。**既定は「既定の構成だけ」**(全分岐はオプション。理由は性能: 枝ごとに 1 回解析し直すので
sqlite3.c のような条件の多いファイルでは現実的でない)。

**構成を指定してグラフを得る入口は 1 つ**(2026-12-08): `graph_for_config(全分岐グラフ, defines)`。`select_config` で取り出せれば
それを、取り出せなければ(`NotExtractable`)その構成で前処理し直して普通に解析したグラフを返す。どちらでも戻りは
`build_c_graph` のグラフと同一(ノード ID まで)で、`g.graph["variants_source"]` に `select_config` / `repreprocessed`
(後者は `variants_reason` も)を記録する。呼び出し側に NotExtractable は漏れない。前処理・解析そのものができない構成だけは、
普通の解析と同じ ValueError。エンジンの graph/build の `variants`、`build_view(…, variants=…)`、CLI の `--all-variants` は
すべてこの入口を通る。検査 `check_c_variants.py` はこの入口の結果と前処理し直したグラフを全ノード・全辺・全属性で比べ、
コーパスでは条件に現れるマクロの 1 つずつの反転と 2 つずつの組合せの全部を試す。

**select_config の契約**(2026-12-07 再監査で改訂): 返すグラフは、その `-D` で前処理し直して `build_c_graph` で作ったグラフと
**ノード ID・全ノードの全属性・全辺(多重集合)の全属性が同一**。保証できない構成は `NotExtractable`(理由の列)で断り、
近似を返さない。

**作り方**(グループ単位の線形な解析。枝を選び直したファイル全体を解析して差分を取る。理由: 枝の中身を単独でパースすると
typedef・宣言の文脈が要り、文脈を作る処理がパーサの複製になる。全体を解析し直せば文脈は正しく、揃っているかの判定も機械的):

1. 既定の構成を解析する(基準の実行)。
2. 実行で到達したグループごとに、既定以外の枝 k(`#else` が無ければ「どれも選ばない」も)を
   `Preprocessor.preprocess(force={(ファイル, 行): k})` で選び、ファイル全体を解析し直す。入れ子のグループは、外側の枝を
   選んだ実行の中で同じことをする(外側の選択を引き継ぐ)。
3. **揃っている**の判定: 2 つの枝の行の外で、ノード(番号つき ID のものは 種類・位置・綴りの位置・名前で、名前つき ID のものは
   ID と行で。Unresolved と組込み関数は除く)と、その AST の親が同じであること。揃っていない枝は構成ごとに解析
   (`config_only_regions`)。
4. 揃っていれば、その実行で増えた・消えたノードと辺(全層)を要素として加え、どの枝のときにあるかを `variant_constraints`
   に持つ。枝の外のノードで変わる属性(列挙子の値、呼び出しの解決 `resolved`/`reason`、宣言の型の文字列など)は
   グループ・枝ごとの上書き `variant_attrs` に持つ。前処理後テキスト上の位置で決まる属性(`text`・`src_text`・
   `src_text_exact`・`line`・`col`・`end_line`)は構成ごとに持たず、各ノードの元のトークン範囲(どの構成でも同じになる
   トークンの鍵: 綴りのファイル・行・桁・文字列・展開の連鎖)を記録し、select_config がその構成の前処理結果から計算し直す。
   AST の子の `index` は、要素を持ち込んだ実行での番号に「この構成で前に増えた兄弟」「その実行にあってこの構成で消えた兄弟」の
   数を足し引きして求める(`default:` の本体が 1 のような固定の番号はそのまま)。File の子はマクロとそれ以外を別に数える。
   番号つきの ID(`path::symbol#n`)は、要素の作られた順(既定の実行の順の間に、各実行で増えた要素をその位置で挟んだ順)で
   振り直す。関数の `complexity` は枝ごとの増減(`complexity_delta`)の和。File の `inactive_regions` はその構成の記録から。
5. `#error` を含む枝は「到達すると #error」と記録して解析しない。include guard と、2 回以上取り込まれるヘッダのグループは
   対象外(後者は config_only_regions)。

**構成の取り出し** `select_config(graph, defines, undefines=None, layers=None)`: 指定の `-D` の組(既定の構成の `-D` を
置き換える完全な列)で組込み前処理系を走らせ、グループごとに取った枝で要素を選び、上書き・位置の属性・index・ID を
上のとおり求める。次の場合は `NotExtractable`:
- 解析していない枝・構成ごとに解析する枝を取る。全分岐の対象外のグループ(システムヘッダ、include guard、複数回取り込まれる
  ヘッダ、既定では到達しない条件)が既定と違う枝を取る。この構成が前処理できない。
- コードに展開されるコマンドラインのマクロの値が違う(トークンが変わる)。
- 既定と違う枝を取る 2 つのグループ(入れ子の関係を除く)のうち、一方の枝が宣言する(または消す)ファイルスコープの名前を
  他方の枝が使う(各枝は相手を既定のまま解析しているので、名前の解決が組み合わせで変わる)。
- 既定と違う枝を取る 2 つのグループ(入れ子の関係を除く)が同じ名前を宣言する(ヘッダの `extern` 宣言と .c の定義、関数の
  宣言と定義、型・タグの再宣言)。通常の解析では同名の宣言と定義が 1 つのノード(`decls` に両方、定義側の位置、記憶域は
  宣言のもの)にまとまるが、各枝は相手を既定のまま解析しているので別々のノードのまま残る。同じマクロの 2 つの枝
  (`zutil.h` と `zutil.c` の `ZLIB_DEBUG`)もこの形。
- 1 つのグループの枝が、枝の外のノード(定義・先の宣言)の宣言を書く。ノードは最初の宣言の位置に置かれるので、枝の外の
  構造(兄弟の並び、`decls`)が変わる。枝の外の構造が変わる枝として扱う(`config_only`)。
- 2 つのグループが同じノードの同じ属性を上書きする。
- (cfg・dfg を求めたとき)2 つのグループが同じ流れの辺を消す、または dfg で両方の新しい部分が同じ変数を使う(制御・データの
  流れはグループごとにしか解析していないので、組み合わせの流れは観測していない)。それ以外の 2 グループの組み合わせ
  (互いに独立)は cfg・dfg も合成して取り出す。入れ子のグループは外側の枝を引き継いで解析しているので常に合成できる。

**制限**: 枝の中の `#define`・`#include` が後続を変える枝、`case` の直後の文を入れ替える枝、式・宣言の途中を切る枝は
構成ごとに解析。名前でつながる 2 グループ・同じ流れを変える 2 グループの同時変更は断る。

**図**: `build_view(…, variants="all")`(CLI は `graph --all-variants --kind flowchart`)は既定の構成を描き、無効側の枝のうち
解析できたものは、従来の「#if X の N–M 行は無効」variant ノードの先に、その枝の文を variant 型のノード(`variants` に条件)
として並べる。全分岐グラフを既定(`variants="active"`)で描くと既定の構成だけ。エンジンの `graph/build` の `variants`
入力は、取り出せる構成なら全分岐グラフ(ファイルごとにメモリに 1 つ。6 万ノードを超えるファイルでは作らない、解析は 64 回
まで)から `select_config` で返し、取り出せなければ従来どおり前処理し直す。どちらを使ったかを `stats.graphs[].variants_source`
(`select_config` / `repreprocessed`、後者は `variants_reason` も)に記録する。

**検証** `tools/conformance/check_c_variants.py`: 取り出した構成と前処理し直したグラフを **全ノード(ID と全属性)・全辺**
で比べる(差は ファイル・構成・ノード・属性・双方の値 で 1 件ずつ)。コーパス(Tri-View の samples と zlib)は、既定と、
条件に現れるマクロを 1 つずつ反転した構成(取り出せたものが 5 通り未満なら 2 つずつの反転も)。`--cases` は
`tests/conformance/c_variants/`(検証役の 21 本。先頭の `// MACROS:` / `// VALUES:` の全組合せ、計 92 構成)。合格条件は
取り出せた全構成で差 0。断った構成は理由の種類別に、`config_only_regions` は重複を除いた領域数と翻訳単位ごとの延べ数を出す。
pytest: `tests/conformance/test_c_variants.py`(差 0 と、4 種類の図が同一であること)、`tests/engine`(エンジンの select_config
経路と前処理し直す経路の 4 種類の図が、ノード ID まで同一)。

**解析できない構成(2026-12-10 追記)** 入口も新しい解析も失敗した構成は、そのまま「n/a」として信用しない。前処理は通り
構文解析かグラフで失敗したときは、Orion の前処理後のテキスト(`analyze_c_unit` の `edit_preprocessed` で受け取る、
変えないもの)を clang にかける(`c_clang_oracle.py` の `CLANG_FLAGS` から AST の出力を除いたもの、拒否されたら
`LENIENT_FLAGS` も足した第 2 段)。clang が受理すれば「different」(理由 `clang accepts, Orion rejects`、差に数える)、
拒否しても、clang の最初のエラーの (ファイル, 行, 桁) が Orion の最初のエラーと違えば「different」(`both reject, different
place`)、同じときだけ「n/a (clang rejects too)」。桁は clang の UTF-8 のバイトを `.i` の行で文字に直して比べる。その `.i` の行が
元の行とその桁まで同じでない(手前でマクロが展開された・コメントが消えた)ときは、桁は元の行の桁と比べられないので、行が
同じなら「n/a (clang rejects too (same line, column not comparable))」として別に数える(表の `line`)。clang の設定は `CLANG_FLAGS`(`-fgnu-keywords` つき、§12.1.2)。前処理で
失敗した構成は、前処理系の正解役と同じ GNU cpp(WSL の `cpp -E -std=c17 -pedantic-errors`。解析の前処理と同じく GCC の pedantic な警告はエラー。構成の `-U`/`-D`/`-I`)にかけ、GNU cpp も
失敗したときだけ「n/a (preprocess)」(通れば `GNU cpp preprocesses it, Orion does not`、走らなければその理由で差)。
入口か新しい解析が `ValueError` 以外の例外で落ちたら、常に差(`Orion crashed`。新しい解析の例外も記録して検査を続ける)。
表には差のうちこれらの理由のもの(`clang+`)と、n/a の内訳(`pp` / `clang-`)を出す。`--state` の保存結果には版
(`state_version` 4)を入れ、別の版の結果は使わずにやり直す(再開はできる)。

### 12.13 組込み前処理系の記録による由来(2026-12-07 追記)

`orion-cpp` の経路では、パーサの文字位置 → `Result.offsets` → トークンの対応で、各 AST ノードの先頭・末尾トークンを引き、
推定を使わずに次を出す(`orionparser.languages.c.recorded`):

- `file`/`line`/`col`: ソース上で「見える」位置。マクロ展開から来たトークン(引数に書かれたものも含む。clang の
  expansionLoc と同じ)は最も外側のマクロ呼び出しの名前の位置、それ以外はトークン自身の位置。`end_line` は末尾トークンの
  見える位置の行。
- `spelling_file`/`spelling_line`/`spelling_col`: 先頭トークンが綴られた位置(`#define` の中や引数の中)。`##` で作った
  トークンは `<scratch space>`(clang と同じ)で、位置は左の被演算子。前処理系は `##` の結果に `PASTED`(128)、`#` の
  文字列化と組込みマクロ(`__LINE__` など)の結果に `SYNTH`(256)を `Token.flags` に付ける(どちらもソースに綴られていない
  トークン。§3)。
- `macro_stack`(外側→内側のマクロ名)、`macro_calls`(各段の呼び出し位置 [file, line, col])、`from_macro`
  (= `macro_stack`。候補の列ではなく記録)、`from_arg`(先頭トークンを最後に置いた置換が引数の置換 = clang の
  isMacroArgExpansion)、`provenance: "recorded"`。
- `src_text` / `src_text_exact`: ノードのトークンが元ソース上で 1 つの連続した範囲(次のトークンが空白・コメントだけを挟んで
  続き、どれもマクロの本体から来ていない)なら、その範囲の文字列で exact=True。そうでなければ、先頭の見える位置(マクロ
  呼び出しの始め)から末尾の見える位置(最も外側の呼び出しの閉じかっこ)までの元ソースで exact=False(前処理指令の行と、
  どの取り込みでも取られなかった枝の行は除く)。前処理系は呼び出しの終わりの位置(`Expansion.end`)も記録する。
- `variants`: 前処理系の条件の木(`Result.conditionals`)から。File の `inactive_regions` は、どの取り込みでも取られなかった
  枝(外側だけ)、`includes` は `#include` の記録(include guard で中に入らなかったものも含む)、Macro ノードは定義の履歴
  (`Result.macros`。`undef_at`・`redefined_at` つき)から。
- キャッシュの依存は前処理系が読んだ全ファイル(`Result.files`、システムヘッダの写しも含む)と、`#include` ごとに見つかった
  場所より手前で探すディレクトリにある同じ名前の、今は無い場所(`absent`)。前処理系のファイル読み込みの再利用は内容の
  SHA-256 で判定する(同じ大きさ・同じ更新時刻の書き換えも見逃さない)。キャッシュの鍵にはターゲット設定の `profile.json`
  の SHA-256 も入る。グラフの版 `GRAPH_SCHEMA_VERSION` は 4。

**clang との突き合わせ** `tools/conformance/check_c_macro_origin.py`(定義はスクリプトの先頭に固定): 関数ごとの「マクロ展開から
来た直接呼び出し」の (呼び先名, 展開位置の行, 綴りのファイル, 綴りの行, 引数由来) の列を clang の AST の CallExpr の
`range.begin`(無ければ `loc`)の `expansionLoc` / `spellingLoc` / `isMacroArgExpansion` と完全一致させる。**仕様からの
変更**: 依頼の「clang には従来の .i を渡す」は、.i にマクロの情報が無い(clang の JSON に expansionLoc が出ない)ため不可能。
clang には .c を、`-undef -nostdinc`・ターゲット設定の定義済みマクロと `-U`/`-D` と stdc-predef.h を入れた強制取り込み・
sysroot の `-isystem` で前処理させ、.c からの clang の関数名・呼び出し列・分岐数が .i の正解と一致することを確かめてから
比べる(違えば理由つきで失敗。比較不能という結果は無い)。結果は oracle の JSON に関数ごとの `macro_calls` として加える
(他の項目は変えない)。


### 12.14 再監査 (audit4) での由来・位置の補足(2026-12-07 追記)

- **合成されたトークン**: `#x` の文字列化、`##` の連結、組込みマクロ(`__LINE__`・`__FILE__` など)の結果は元ソースのどこにも
  綴られていないので、`spelling_file = "<scratch space>"`(clang と同じ。行・桁は左の被演算子または呼び出しの位置で、比較には
  使わない)。そのトークンは「元ソース上で連続した範囲」に入れない(`src_text_exact` にならない)。
- `__func__` / `__FUNCTION__` / `__PRETTY_FUNCTION__` は、関数ごとの暗黙の Var(`implicit=True`)と、それを指す Use
  (`predefined=True`)。clang では宣言の無い PredefinedExpr で、全ノード比較ではこの Use と対応させ、暗黙の Var は比べない。
- **`in_system_header` の定義**(両方の経路で同じ): ノードが「見える」位置(マクロ展開から来たものは最も外側の呼び出しの位置)が
  システムヘッダの中にあること(clang の isInSystemHeader が展開位置で判定するのと同じ)。GNU cpp は利用者のファイルの行でも
  システムヘッダのマクロ(`NULL` など)を展開した行に行マーカーのフラグ 3 を付けるが、それではシステムヘッダとしない。
- **推定の経路の桁**: GNU cpp は 1 行の元ソースを、システムヘッダのマクロの前後で複数の出力行に分けて出すことがある
  (`whence != SEEK_SET && whence != SEEK_CUR`)。同じ綴りの何番目かは、出力行ではなく元の行ごとに数える。マクロが同じ綴りの
  トークンを出す行(`Z_NULL` → `0` の後に `x[0]`)では、どの書かれた綴りかを文字列から決められないので `col = 0`(推定の限界。
  誤った桁は出さない)。
- **推定の経路に残る差**(zlib・Lua・Tri-View samples で、記録の経路と比べた件数。マクロ由来でないノードのみ):
  `col` 0 件、`end_line` 8 件(複数行のマクロ呼び出しを GNU cpp は先頭行に展開して出すので、推定の経路では末尾が先頭行になる)、
  include 辺 1,601 本は記録の経路にだけある(include guard で中に入らなかった `#include` も辺にするため。推定の経路は行マーカーの
  出入りだけを見る)。マクロ由来のノードの `col` / `from_macro` は経路で定義が違う(§4・§12.13)。
- **全ノード種の突き合わせ** `check_c_macro_origin.py --all-nodes`(2026-12-08 改訂): 関数の木(引数と本体)の **全** ノードについて、
  展開位置の行・桁、綴りのファイル・行・桁、引数由来を、種類ごとの多重集合で clang と完全一致させる。種類の対応は
  `tools/conformance/c_node_kinds.tsv`(clang の JSON・libclang・Orion の 3 つの側の行。透過する包み、対応する Orion の種類、
  比べる位置 begin / loc / end / dot)。表に無い種類が 1 つでも出たら失敗。分類して残す差は無い。
  - clang の JSON(意味上の形)が出さないものは libclang から取る: 型の中に書かれた式(宣言子・キャスト・複合リテラル・`sizeof`/
    `_Alignof`・`va_arg`・`__builtin_types_compatible_p` の型名の要素数、`__typeof__(式)`。カーソルが 2 回現れる
    `sizeof(int[n])` の境界は 1 回、JSON にも子として出る VLA の境界は JSON の方を数える)、InitListExpr と
    `__builtin_offsetof` の部分木(構文上の形: 過剰・上書き・並べ替えの項目と指示子をそのまま)。InitListExpr / OffsetOfExpr
    の下の JSON のノードは、libclang の構文上の形の同じ位置に全部あることを確かめる(コーパスで 9,243 件、食い違い 0)。
    `_Generic` の関連の型名の要素数は libclang も辿らないので clang-query(`expr(hasParent(typeLoc()), …)`)から取る
    (テキストの dump は綴りの位置だけなので、マクロの関わらない `_Generic` に限る。マクロが関わるものは失敗にする)。
  - libclang の位置: 展開位置は `clang_getExpansionLocation`。綴りの位置は libclang が直接出さない(`clang_getSpellingLocation`
    は getFileLoc)ので、`clang_tokenize` が範囲 [L, L] を `getDecomposedSpellingLoc` から字句解析することを使い、返る最初の
    トークンの位置とする。引数由来(isMacroArgExpansion)は、位置 L で作ったトークンの `clang_getTokenExtent` の末尾がマクロの
    位置のまま残るのは引数の展開のときだけ(translateSourceRange)であることを使う。どちらも推定ではない。
  - 対応の主なもの: `a.b` / `a->b` は MemberExpr(Ope、range.begin)とメンバ名(Use、range.end = メンバ名のトークン)、
    `&&label` は AddrLabelExpr(Ope)とラベル名(Use、range.end)、無名のメンバを通る MemberExpr(名前が空)は透過、
    `__extension__` は UnaryOperator(Ope)、`_Generic` は GenericSelectionExpr(Ope。選ばれなかった関連も `inner` にある)、
    文式は StmtExpr(Block。中の CompoundStmt は透過)、指示子は `.` / `[` の位置の Init、`offsetof` の部材は最初の名前と後の
    `.` / `[` の位置の Init、ブロック内の関数宣言は FunctionDecl(Func。Orion は宣言の位置と引数の位置を decl 辺の
    `decl_place` / `param_places` に持つ。名前の無い引数は名前が来る位置 = clang の ParmVarDecl の loc)、無名の構造体・
    共用体のメンバは clang の名前の無い FieldDecl と Orion の `anonymous=True` の Var、無名のビットフィールドは名前の無い
    FieldDecl と `unnamed=True` の Var(宣言の先頭)、`_Alignas` の `AlignedAttr` は透過(GNU の `aligned` 属性は Orion が
    持たないので読まない)、`__func__` の暗黙の Var は比べない(宣言がソースに無い。参照の Use は PredefinedExpr と比べる)。
  - 結果(2026-12-08): コーパス 423 ファイル・4,991 関数で 554,586 ノード全一致、`--cases`(`c_origin_cases` 23 本と、
    clang が厳密に受理する `c_cases` 56 本)で 3,930 ノード全一致。
  - `macro_stack` そのもの(外側と内側の間のマクロの連鎖)は clang の JSON にも libclang にも無いので比べない(両端と引数由来は比べる)。
- CLI の `analyze` / `graph` は `-U NAME`、`-std STD`、`-iquote DIR`、`-isystem DIR`、`-idirafter DIR`、`-include FILE`、
  `-imacros FILE` を受け付け、compile_commands.json の `-iquote` / `-idirafter` / `-imacros` も読み替えずにそのまま渡す。
- ターゲット設定がなく組込みも無いときは stderr に 1 回だけ警告を出し、`preprocessor` に `"target": "minimal"` と
  `"warning"` を入れる(エンジンは initialize の `warnings` にも)。組込みを使ったときは警告ではなく `"builtin_target": true` と
  `"note"`(上の「組込みターゲット」)。
- `check_c_mutations.py`: 壊し方ごとに、差し替えた関数が各検査の中で呼ばれた回数を数える(0 なら「n/a」で検出と数えない)。
  壊し方を適用できないとき(名前の誤り、差し替えの失敗)は ERROR として失敗にする。

### 12.15 定数式・`__extension__`・字句位置の補足(2026-12-08 追記)

- **整数定数式**(`graph/c_constant.py`、`CGraphBuilder.constant` が使う): C17 6.6 の整数定数式を、値の型(幅・符号)を
  持って通常の算術変換で評価する(`-1U`、`1 << 31`、`(unsigned char)300`、`'a'` は対象の char の符号で int に、
  整数リテラルの型は C17 6.4.4.1 の候補の列を型の名前で持つ: `1LL` は long long、`2147483648` は LP64 で long・ILP32 で
  long long。浮動小数点定数の `q` / `Q` は __float128。文字列リテラルの長さは連結全体の接頭辞の符号化で数える。§12.21.1)。シフトと桁あふれは clang の評価器(ExprConstant の handleIntIntBinOp)と
  同じ: 負の数のシフトは逆向き(`1 << -1` は `1 >> 1`)、幅以上のシフトは幅 - 1(`1 << 32` は `1 << 31` = -2147483648)、
  符号つきの桁あふれは折り返す(`0x7fffffff + 1`、`INT_MIN / -1`。2026-12-11、監査 audit5。以前は定数でないとしていた)。`sizeof` / `_Alignof` / `__alignof__` / `__builtin_offsetof` はターゲットの
  型の配置で求める: スカラーの大きさと整列は `profile.json` の `type_layout`、構造体・共用体は System V の規則(メンバは
  整列に合わせて並べ、ビットフィールドは宣言の型の単位をまたがない位置に詰め、幅 0 は次の単位へ。名前の無いビット
  フィールドは整列に効かない。`_Alignas` も効く)、列挙型は値が int に収まれば 4 バイト。`sizeof` の式は式の型を求めて
  (変数・メンバ・添字・`*`・`&`・キャスト・算術の変換・文字列リテラルの長さ)。浮動小数点の定数のキャストは clang と同じく
  畳む。GNU の `__attribute__((packed))` / `aligned(N)` と `#pragma pack` も配置に効く(2026-12-11、監査 audit6 R2。下の
  「配置を変える属性」)。
- **配置を変える属性**(`graph/c_layout.py`、配置は `c_constant.Evaluator.record` = clang の ItaniumRecordLayoutBuilder):
  字句解析が捨てた属性(`systemHeaderExtensions` の位置と綴り)を、struct / union / enum はキーワードから `{` までと `}` の直後に
  書かれたものを型のものとして読む(キーワードの前の `__attribute__((packed)) struct S {…}` は clang と同じく型には効かない。
  typedef・オブジェクトの `packed` も無視)。メンバは宣言の指定子(全宣言子)と自分の宣言子の属性、typedef の `aligned` は
  その型の整列にする(下げることもある: `typedef int I2 __attribute__((aligned(2)))`)。`#pragma pack(N)` / `pack()` /
  `pack(push[, 名前][, N])` / `pack(pop[, 名前])` は前処理後のテキストの行から読み、定義の `{` の位置の値を使う。
  規則(clang): 整列は 1 から。`packed` のメンバ(構造体の `packed` は全メンバ)の整列は 1、`aligned` / `_Alignas` はその上限を
  上げる、`#pragma pack` は(`aligned` も含めて)上限で切る。ビットフィールドは単位をまたぐとき型の整列まで進めるが、
  `packed` のビットフィールドは進めず(幅 0 は除く)、`#pragma pack` があるときはまたいでも進めない(幅 0 は進める)。
  構造体の `aligned` は構造体の整列を上げる。`aligned` の引数が無いときはターゲットの最大(x86-64・AArch64 は 16、32 ビット
  ARM は 8)。`packed` の列挙型は値の入る最小の char / short / int。`aligned` の引数は整数の定数(リテラルと演算子、組込み型の
  `sizeof` / `__alignof__`: clang の stddef.h の `max_align_t`)だけ読み、読めないときは大きさを不明(None)にする。GNU の `__alignof__(式)` / `_Alignof(式)`(厳密モードは pedantic のエラー
  「'_Alignof' applied to an expression is a GNU extension」、`_Alignof` の位置)は clang の getDeclAlign: 変数はその
  `_Alignas` / `aligned`、メンバは構造体の整列とオフセットの最下位ビットで切った整列。
- **整数定数式の補足(監査 audit6)**: `_Generic` は選ばれた関連の値(制御式は評価しない。選択は完全な型 `c_types` で、
  制御式の型は左辺値変換の後。ビットフィールドは幅で拡張: int より狭いものは int、int と同じ幅は符号に従う int /
  unsigned int、広いものはその型)。条件演算子の型で、片方が帰無ポインタ定数ならもう片方の型(C17 6.5.15p6)。
  複数文字の文字定数は clang の値(各文字の UTF-8 のバイトを上位から詰め、32 ビットで折り返した int: `'ab'` = 24930、
  `'abcde'` = 1650680933、エスケープも 1 バイト)、1 文字は char の値、`u'…'` は unsigned short、`L'…'` は int、`U'…'` は
  unsigned int。浮動小数点から整数へのキャストは APFloat::convertToInteger(0 へ切り捨て、型の範囲で飽和: `(int)1e30` =
  2147483647、NaN は 0)、`_Bool` へは 0 でなければ 1(`(_Bool)0.5` = 1)。浮動小数点の 0 による除算は IEEE の無限大・NaN
  (`-1.0 / 0` は定数の初期化子)。`__builtin_types_compatible_p(T1, T2)` は最上位の修飾子を除いた互換性で 1 / 0。
  整数定数式の規則は clang の CheckICE: 浮動小数点の定数はキャストの直接の被演算子のときだけ(型に収まらない値はだめ)、
  整数・void へのキャストでない(浮動小数点やポインタが関わる)キャスト、可変長配列の `sizeof` は整数定数式でない。
  畳めるもの(浮動小数点の比較、`(int)-3.99`、`(int)1e30`)は GNU モードで受理、厳密モードは「folding it to a constant is a
  GNU extension」(式の先頭)。畳めないものは「expression is not an integer constant expression」で、位置は clang の評価器が
  最初に失敗した部分式(読んだ変数・呼び出しの名前、代入・`++` の演算子、可変長配列の `sizeof`。0 による除算は式の先頭)。
  列挙子の値が int に収まらないときは厳密モードで「ISO C restricts enumerator values to range of 'int'」(列挙子の名前)。
- **整数定数式の判定と畳み込み(監査 audit7、§12.20)**: clang の Sema::VerifyIntegerConstantExpression(C)をそのまま写す。
  (1) 型: 列挙子・case・ビット幅の式が整数型でなければ「integer constant expression must have integer type, not 'double'」
  (式の先頭)、配列の要素数は「size of array has non-integer type 'double'」、`_Static_assert` の条件は bool への変換を
  かけてから(浮動小数点・ポインタの条件は畳む)。(2) 整数定数式かどうか: `c_checks.ice_kind` が ExprConstant.cpp の CheckICE
  (ICE / IK_ICEIfUnevaluated / NotICE)を写す: 列挙子と整数の定数、`sizeof`(VLA でなければ)、`_Alignof`、整数の変換だけの
  キャスト、C99 のコンマ(評価されない側だけ)、`?:` の選ばれない側、`__builtin_choose_expr` の選ばれた側、
  `__builtin_constant_p` を条件にする `?:` と組込み関数の呼び出しと `__builtin_offsetof` は CheckEvalInICE(定数の文脈で畳んで
  副作用の無い整数なら ICE)。変数(const でも)・添字・メンバ・`&`・`*`・文字列・複合リテラル・文式・代入は NotICE。
  (3) ICE でなければ定数の文脈(InConstantContext)で畳み(`Evaluator.fold(e, constant=True)`)、副作用の無い整数なら
  GNU モードは受理(値は畳んだ値)、厳密モードは「folding it to a constant is a GNU extension」、畳めなければ
  「expression is not an integer constant expression」。配列の要素数の畳み込み(§12.19.1 の VLA)は clang と同じく ICE でない
  ものを VLA にし、直すときは定数の文脈でない EvaluateAsInt(`vla_fold`)。(4) 位置: 評価器は clang のノート(EvalInfo の
  FFDiag / CCEDiag、最初の失敗のノートが残り、CCEDiag は後の FFDiag に置き換わる)を `Evaluator.notes` に記録する。ノートが
  note_invalid_subexpr_in_const_expr の 1 つだけならその部分式の getExprLoc(二項演算子は演算子、`?:` は `?`、メンバは名前、
  添字は配列の側、呼び出し・識別子・キャストは先頭。読んだ左辺値はその先頭で、括弧も含む: `1 + (x)` は `(`。ただし呼び出しの
  引数の括弧は含まない。`__builtin_choose_expr` / `_Generic` が選んだ左辺値の読み出しはその式の先頭)、それ以外(別の種類の
  ノート、ノート無し、ノートが 2 つ以上)は式の先頭。Orion の評価器が clang のノート無しに失敗したときだけ、以前の構文上の
  規則(`_syntactic_failure`)。
- **アドレスの畳み込み(監査 audit7)**: 畳み込みのポインタ(`c_constant.Ptr`)は clang の LValue: 基底(変数、関数、文字列
  リテラル・複合リテラルはその式ごと、整数から作ったものは基底なし)、バイト単位のオフセット、指示子(配列の添字とメンバの
  並び。別の型の指す先へのキャスト(`void *` へは除く)と、配列の範囲(終端の 1 つ先まで)を出た添字で無効)、整数の型へ
  キャストしたもの(`as_int`)。ポインタの差は同じ基底のときだけバイトの差を要素の大きさで割る(違う基底は演算子の位置の
  ノート、要素の大きさ 0 は別のノート)。比較: 同じ基底はオフセットを比べる(関係演算子は基底の大きさを超えると演算子の位置の
  ノート、不完全な型も)、違う基底は `==` / `!=` だけ「等しくない」(整数から作ったポインタ、2 つのリテラル、weak の宣言、
  一方の先頭と他方の終端の 1 つ先、大きさ 0 の配列は畳まない)。整数へのキャストはポインタと同じ幅だけ(狭い整数はキャストの
  位置のノート)、それに整数を足し引きしたものはアドレスのまま(整数定数式の値にはならない)、ほかの演算はノート。
  読み出しは指示子で const の物(`const_fold`)・文字列リテラル・複合リテラル(配列は const のときだけ、clang の GCC 互換の規則)
  から。配列の型の添字・メンバ・`*` の結果は先頭の要素へのポインタに崩す(2 次元の const 配列の `&m[1][2] - &m[0][0]` も畳む)。
- **組込み関数の値(監査 audit7、`graph/c_constant_builtins.py`)**: clang 18.1.8 の Builtins.def で定数評価の印(`E`)の付いた
  組込み関数のうち C にあるもの全部(Microsoft だけ・C++ だけのもの、GNU モード(gnu17)だけの `bcmp` と C++ だけの
  `__builtin_is_constant_evaluated` は除く。ターゲットの組込み関数(x86・ARM・AArch64)には印が無い)を ExprConstant.cpp
  と同じに計算する: popcount / clz / ctz / ffs / parity / clrsb / bswap / bitreverse / rotate(引数は型の文字列の型に変換。
  clz・ctz の 0 は定数でない)、`__builtin_classify_type`(GCCTypeClass: 整数 1、列挙型 1、`_Bool` 4、ポインタ・配列・関数 5、
  浮動小数点 8、複素数 9、構造体 12、共用体 13)、`__builtin_constant_p`(定数の文脈で定数でなければ 0、そうでなければ
  副作用のあるときだけ 0)、strlen / strcmp / strncmp / memcmp / wcslen / wcscmp / strchr / memchr(文字列リテラルと const の
  配列を読む。memcmp・memchr は 1 バイトの文字だけ)、`__builtin_object_size`(型 0〜3)、`__atomic_always_lock_free` 等(
  インラインの最大幅はターゲットの定義済みマクロから: x86-64 は 8 バイト、AArch64 は 16、`arm-linux-musleabi` は 0。§12.21.1)、`__builtin_is_aligned` / `align_up` / `align_down` / `assume_aligned`、`__builtin_expect`、
  `__builtin_eh_return_data_regno`、浮動小数点の inf / huge_val / nan / nans / fabs / copysign / fmax / fmin と分類(isinf、
  isnan、isnormal、issubnormal、iszero、issignaling、isfpclass、fpclassify。float の引数は float の範囲で分類)、
  `__builtin_launder` / `addressof` / `function_start`。結果を別の物に書く overflow の組込み関数と memcpy 等は定数でない。
  ライブラリ関数(`strlen` など)は `static` でない宣言のときだけ組込み関数(暗黙の宣言も)。`__builtin_choose_expr` の条件は
  畳まない整数定数式で、そうでなければ「'__builtin_choose_expr' requires a constant expression」(clang の位置)。ほかの関数
  (`__builtin_abs` も: clang 18 は定数評価しない)の呼び出しは定数でない(呼び出しの位置)。`__builtin_complex(a, b)` は
  複素数の値(Python の complex。`__real__` / `__imag__`、実数型へのキャストは実部、`+` `-` `*` `==` `!=` と真偽。除算は
  C の算法が Python と違うので畳まない)、`__builtin_os_log_format_buffer_size` は clang の OSLog.cpp の配置(2 バイトと、
  項目ごとに 2 バイトとデータ: 既定の格上げの後の引数の大きさ、`%m` は 0、`%.<n>s` は int、`%{mask.…}` は 8、`*` の幅・精度
  の引数)。分類の組込み関数の引数が実浮動小数点でなければ「floating point classification requires argument of floating point
  type (passed in 'int')」(引数の位置。整数も)。
- **浮動小数点の畳み込み(監査 audit7、`graph/c_float.py`)**: clang の APFloat と同じく、演算ごとに型の形式へ最近接偶数
  丸め(非正規化数・符号つきの 0・無限大・NaN を含む)。値は正確な有理数(fractions.Fraction)で計算して 1 回だけ丸める。形式:
  float は binary32(float の演算は float で: FLT_EVAL_METHOD 0)、double は binary64、long double はターゲットの形式
  (x86-64 は x87 の 80 ビット拡張: 仮数 64 ビット、指数 15 ビット。AArch64 は IEEE binary128。32 ビット ARM は double)、
  `_Float128` / `__float128` は binary128、`_Float16` は binary16。浮動小数点定数(10 進・16 進)は型の形式へ直接正しく丸める
  (`1e-4000L` は x86-64 で非正規化数、ARM で 0。範囲を超えれば無限大で、clang と同じく警告だけ)。整数への変換は 0 方向の
  切り捨てで、範囲外・NaN は飽和(clang の値)。NaN は演算の NaN の被演算子の符号を保つ(`1.0 - -NaN` は -NaN)。
  評価器の値: double は Python の float、他の形式は `c_float.FP`(float の派生、近似の double を持ち、正確な値は `r`)。
  未定義の動作(符号つき整数の桁あふれ、`INT_MIN / -1`、`-INT_MIN`、NaN になる浮動小数点の演算、整数の型に入らない浮動小数点
  からの変換)は、CheckEvalInICE(EM_ConstantExpression)では評価を止める(組込み関数の呼び出しは ICE でなくなり、畳み込みの
  拡張になる)。それ以外の畳み込み(EM_IgnoreSideEffects)では続ける。
  CheckICE の `x / -1`・`x % -1` の判定は通常の算術変換後の型で行う(`(signed char)0x80 / -1` は int の -128 の除算で ICE、
  監査 audit7 ce01)。
- **複素数(監査 audit7)**: `c_float.Cx`(実部・虚部は同じ形式の浮動小数点、または GNU の整数の複素数の Int)。
  `__builtin_complex`、虚数の定数(`2.0i`、`3i`)、複素数の型へのキャスト(整数の複素数も)、`__real__` / `__imag__`、
  単項の `-` と `~`(共役)、`+` `-` `*` `/`(clang の ComplexExprEvaluator: C11 Annex G の乗算の NaN・無限大の扱い、除算の
  ilogb / scalbn による尺度合わせと NaN の場合分け、片方が実数のときの式)、`==` / `!=`、真偽、実数型へのキャスト(実部)。
- **複合リテラルの型(監査 audit7)**: 要素数を書かない配列の複合リテラルは初期化子から長さを決める(`Evaluator.literal_type` /
  `list_length`: 組立器の walk_list と同じく指示子と波括弧の省略を辿る。`(char[]){"abc"}` は 4、`(int[]){[9] = 1}` は 10、
  `(char[][3]){"ab", "cd"}` は 2 行)。完全な型(`c_types`)も同じ長さ(以前は VLA とみなしていた)。`__typeof__(式)` の型名の
  `sizeof` は typeof の配列の要素数も使う(`type_name_typed`)。文字列で初期化する配列は clang の IsStringInit: 狭い・u8 の
  文字列は文字型の配列、`L` は wchar_t(x86-64 は int、ARM・AArch64 は unsigned int: ターゲットの `types.wchar_signed`)、`u` は unsigned short、`U` は unsigned int と互換な
  要素の配列(`int w[] = { L"ab" }` は 3 要素。宣言の配列も同じ)。
- **`vector_size` と `mode`(監査 audit7、`graph/c_layout.py`)**: ベクトル型は ctype の基底に `__vector_size_<N>_<要素>` という
  名前を使い、`vector_types` に要素の型と大きさを持つ。大きさは N、整列は大きさを 2 の冪に切り上げたもの(大きさもそれに
  合わせる: `char` の `vector_size(3)` は 4 / 4)をターゲットの上限(x86-64 Linux は無し、32 ビット ARM は 8、AArch64 は 16)で切る
  (ASTContext::getTypeInfoImpl)。指定子に書いた `vector_size` は指定子の型の、宣言子の後ろのものは宣言の型のベクトル
  (`typedef __attribute__((vector_size(16))) int *p` はベクトルへのポインタ、`typedef int *p __attribute__((vector_size(16)))` は
  「invalid vector element type 'int *'」)。エラー(属性の名前の位置): 要素が整数(`_Bool`・列挙型でない)・実浮動小数点で
  ない、要素数が整数の定数でない、0、要素の大きさの倍数でない。`mode` は宣言の型を Sema::AddModeAttr の規則で変える:
  QI / HI / SI / DI / TI は同じ符号の、その幅の整数型(getIntTypeForBitwidth: `int` の DI は LP64 で `long`、`unsigned` の QI は
  `unsigned char`、TI は `__int128`)、`byte` / `word`(レジスタの幅)/ `pointer` / `unwind_word`、SF / DF / XF(x87 の long double:
  x86 だけ)/ TF・KF(x86 は __float128、AArch64 の TF は long double)、SC / DC などの複素数、`V4SI` のベクトル。エラー:
  「unknown machine mode」、整数と浮動小数点の食い違い「type of machine mode does not match type of base type」、整数・浮動
  小数点でない型「mode attribute only supported for integer and floating-point types」、ターゲットに型の無い幅「unsupported
  machine mode」(ARM の XF など)。typedef・変数・メンバのどれにも効く。
- **暫定定義の配列(監査 audit7)**: 翻訳単位の終わりに、要素数がどの宣言でも決まらず初期化もされない配列の最後の暫定定義
  (clang の acting definition: `int t[];`、`static int u[];`)を 1 要素にする(C17 6.9.2p2、clang の ActOnEndOfTranslationUnit)。
  変数の `array_lengths` とその宣言の `decls` の記録(`array_lengths`、型 `int [1]`)が変わる。それより前の暫定定義と
  `extern` の宣言は `[]` のまま。
- **`type_layout`**: `profile.json` の任意の項目(形式は 2 のまま。無ければ定義済みマクロ `__SIZEOF_*__` から整列 = 大きさで
  作り、それも無ければ x86_64-linux-gnu の値)。`make_target` は書き出す。既存の 2 か所(コーパスの
  `C:/tmp/orion-c-corpus/target/gnu-11.4-glibc-2.35` と `%LOCALAPPDATA%/orion-parser/targets/gnu-11.4-glibc-2.35`)に追加済み。
  `.i` の入力でも、選ばれたターゲット(ユーザの設定、無ければ組込み)の値を使う。最小設定(組込みも無いとき)は
  x86_64-linux-gnu の値。素の `char` の符号はターゲットの `types.char_signed` に従う(arm の組込みは符号なし:
  `'ÿ'` は 255、`char` の定数式は 8 ビットの符号なし)。
- 定数の結果はノードに: Var の `array_lengths`(先頭の配列の要素数: 整数 / 定数でない `"?"` / 書かれていない `null`。
  初期化子で決まる分は決めた値)、typedef の Type の `array_lengths`、Sel(case)の `value` / `last_value`、
  Ope(StaticAssert)の `value`、列挙子の `value`、メンバの `bit_width`。
- **`__extension__`**(GNU モード): 式の中では単項演算子(Ope Unary、`name` `__extension__`。値・型・データの流れは
  被演算子のまま)。ブロックの項目の先頭では、後ろが宣言(型指定子・記憶域クラス・typedef 名など)なら読み捨て、そうでなければ
  連続する `__extension__` のうち最初の 1 つだけが演算子(clang の ParseExpressionWithLeadingExtension)。式を書けない場所
  (ファイルの先頭・メンバの並び・引数の並び)では読み捨て。厳密な C17 では従来どおり(システムヘッダでは読み捨て、
  利用者のコードでは名前)。文法に `unary : GNU_EXTENSION cast` を足した(C17 の表は 241 生成規則・474 状態・競合 0)。
- **行継続の直後のトークンの位置**: clang の字句解析は、行継続(`\` と改行。間に空白が無い)の直後から始まるトークンを
  その `\` の位置に置く(続けて行継続があれば最初の `\`)。GNU cpp は文字そのものの位置。グラフの `line`/`col` と
  `spelling_line`/`spelling_col` は clang の位置(`recorded.Recorded.lexer_place`。`#define X \` の次の行頭の `{` など)。
- **複合リテラルの初期化子の並び**(Init list)の位置は `{`(clang の InitListExpr)。`offsetof` の部材の Init は、最初の
  名前はその位置、後の部材は `.` / `[` の位置。
- **`__typeof__(式)`** の被演算子は、宣言の最初の宣言子(変数・typedef・メンバ)または型名を使う演算子のノードの下の
  `ast(typeof)`(`index` は要素数より前)。評価されない式で、clang の JSON には出ない(libclang の TypeLoc に出る)。
- **無名のビットフィールド** `int : 3;` は Var(`role=field`、`name=""`、`unnamed=True`、`bit_width`)。初期化の対象の
  メンバ(`fields`)には入れない(C17 6.7.9p9)。無名の構造体・共用体のメンバの Var(`anonymous=True`)にも構造体の Type
  から `ast(member)` 辺を張る。

### 12.16 一覧 `list`(2026-12-08 追記)

`orion-parser list <path> --kind K [--format json|csv|tsv|markdown] [-o 出力] [--include-system]` と、エンジンの
`workspace/list`(`kind`, `files`, `includeSystem`)。実装は `graph/lists.py`(`build_rows` / `render_rows`)。入力は `graph`
と同じ(`.c`、フォルダ、`compile_commands.json`、`-I -D -U --std --target …`)。`analyze` の出力は変えない。

**グラフに足した属性**(既存のノード・辺の数と他の属性は変えない。`GRAPH_SCHEMA_VERSION` は 4 → 5):

| 場所 | 属性 | 内容 |
|---|---|---|
| Func / ファイルスコープの Var(`role=global`) | `decls` | ファイルスコープの宣言ごとの記録 `{file, line, col, in_system_header, type, storage, is_definition[, inline]}`(`line`/`col` は名前の位置、由来の `spelling_*` つき)。ノード自体は 1 実体に併合されたまま。ブロック内の `extern` 宣言と、ビルトイン・暗黙の関数は記録しない |
| Type | `file_scope`、typedef・メンバの `type_value` | ファイルスコープか。`type_value` は配列長を定数式の値で書いた型(`char[15*sizeof(int)]` → `char[20]`)。`typedef … __attribute__((mode(M)))` は mode を反映した整数型(`register_t` は `long`) |
| Macro | `undef_at`、`variadic` | `#undef` の位置(`[file, line]` か None)、`...` / `name...` の引数を持つか |
| `graph.graph` | `header_macros` | システムヘッダの `#define`(ノードにすると数が変わるのでグラフ属性。`{name, params, body, function_like, variadic, file, line, col, undef_at}`)。プロジェクト結合では和集合 |
| include 辺 | `header`, `angled`, `skipped`, `directive`, `col` | 探した名前、`<>` か、ガード / `#pragma once` で読まなかったか、`include` / `include_next` / `import`、`#` の桁。同じ(取り込む側, 取り込まれた側, 行)を何度も読んだときは 1 本で、`skipped` は 1 度でも読んだら偽。プロジェクト結合では全翻訳単位で読まなかったときだけ真 |

**行の決め方**:

- `functions` / `globals` は `decls` の 1 件が 1 行(名前の位置)。`type` は宣言の書かれた型で、再宣言は Clang と同じく前の宣言の綴りを受け継ぐ
  (複合型 C17 6.2.7: `uLong` と書かれた宣言の後の `unsigned long` の定義は `uLong` のまま。`int a[]` の後の `a[3]` は `[3]`、
  初期化子で長さが決まる `int a[] = {1, 2}` は `int[2]`、`int f();` の後のプロトタイプはプロトタイプ)。
- `structs` / `enums` は型(タグ)ごとに 1 行。位置は `struct` / `union` / `enum` の語。定義があればその位置、無ければ最初の宣言。無名は `(anonymous)`、
  `typedef struct { … } T;` の型は `struct T`(Clang の綴り)。`members` は宣言順。
- `includes` は取り込む側のファイルがユーザのものを既定とする。`entered` は実際にファイルを読んだか(読まなかったのは `#include` の行はあるが
  ガードで読み飛ばしたもの)。
- 数: `refs` は Func / Var は `ref` 辺の数、Type は `type` 辺(メンバ・不完全型の辺を除く)の数、Macro は `from_macro` にその名前を持つノードの数。
  `callers` / `callees` は直接呼び出し(`certainty=direct`)の相手の関数の数(重複なし)。

**検証**(`tools/conformance/check_c_lists.py`): コーパスの各 `.c` を Clang(`-ast-dump=json`)・`clang -E -dD`・libclang・WSL の GNU cpp(`-E -dI`)で
読み、`--include-system` の行(システムヘッダも含む)と全件比較する。型の文字列の正規化規則 T1〜T9 は検査の冒頭に書いてある。

### 12.17 監査 audit4 を受けた変更(2026-12-10)

独立監査 4 回目(244 ファイル。clang 18.1.8 / libclang / GNU cpp を正解役に、受理・最初のエラーの位置・名前の参照・全ノード・
意味上の形・CFG を比べた。62 件の不一致)を受け、ユーザの決定(GNU モードの前処理は `-pedantic-errors` なしの GNU cpp、
CFG は clang に合わせる、構文で決まる制約は clang と同じく拒否する)に沿って直した。

**字句**(`languages/c/lexer.py`。clang の NumericLiteralParser / CharLiteralParser / StringLiteralParser を移したもの。位置は
clang が指す文字):
- 数値: 不正な接尾辞は接尾辞の先頭(`10ulu` の `ulu`)、8 進・2 進・10 進の不正な数字はその数字、`0x1.8` は指数の来る位置
  (`requires an exponent`)、`1e` は `e`(`exponent has no digits`)、16 進浮動小数点の仮数の無いもの、どの整数型にも入らない
  整数(`integer literal is too large`、リテラルの先頭)、`1z`(C++23 の `size_t` 接尾辞: C ではエラー)。x86_64 で clang が
  受理する浮動小数点の接尾辞 `q` `Q`(`__float128`)と `f16` `F16`(`_Float16`)を受理する。GNU の虚数 `i` `j` は接尾辞の
  どこにあってもよい(`1iU` `1.0if`)。C23 の `wb` / `WB`(`_BitInt`)は拡張(厳密モードは拒否、リテラルの先頭)。
- 文字・文字列: `\e` `\E` `\(` `\{` `\[` `\%`、知らないエスケープ(`\q`)、区切り付きの `\x{…}` `\o{…}` `\u{…}`、名前つきの
  `\N{…}`(Python の `unicodedata` で引き、大文字小文字を区別)は拡張(GNU は受理、厳密は拒否)。エラー: `\x` の後に数字が
  無い、8 進・16 進の範囲外(char 8 ビット、`u` 16、`U` `L` 32)、UCN の不正(サロゲート・範囲外・基本文字・制御文字)、
  空の文字定数、ワイド・Unicode の複数文字(`L'ab'`、リテラルの先頭)、型に入らない文字(`'é'`、`u'😀'`)、異なる接頭辞の
  文字列の連結。普通の `'ab'` は clang と同じく警告だけ。
- `u8'a'`(C23)は C17 では `u8` と `'a'`: 宣言されていない識別子 `u8` のエラー(下の名前の検査)。

**構文で決まる制約**(`languages/c/declarations.py` / `pipeline.py`。clang の DeclSpec と Sema の対応する検査):
- 型指定子の組み合わせ(C17 6.7.2p2、clang の `SetTypeSpecWidth/Sign/Complex/Type` と `DeclSpec::Finish`): 2 つ目の幅・符号・
  型は「cannot combine with previous …」(その指定子)、同じものの繰り返しは拡張(厳密は拒否)、`long char` `short double`
  `long long double` `signed float` `unsigned _Bool` `_Complex _Bool` などは最初の幅・符号・`_Complex` の位置、`_Imaginary` は
  未対応、`_Complex int` と素の `_Complex` は拡張。記憶域クラスの 2 つ目も同じ規則(`static extern` は `extern`)。
- `inline` / `_Noreturn` は関数以外(変数・typedef・引数・関数へのポインタ)に付けられない(指定子の位置)。`typeof` の型は
  分からないので検査しない。型名・メンバの記憶域クラス・関数指定子はその指定子の位置。
- `struct S { … }` / `enum E { … }` の定義の後に型指定子(キーワード・`struct`・`_Thread_local`・`_Alignas`・`_Noreturn`・
  `__extension__`・`typeof`)、`*` か識別子が続く識別子(`} T y;`)、型指定子が続く修飾子・記憶域クラスは
  「expected ';' after struct」(`}` の終わり。clang の isValidAfterTypeSpecifier と DiagnoseMissingSemiAfterTagDefinition)。
- 記憶域クラスの場所: ファイルスコープの `auto` / `register`(変数は名前、関数は記憶域クラスの位置)、ブロックスコープの関数の
  `static` / `auto` / `register`、`static` / `extern` の無いブロックスコープの `_Thread_local`。
- `restrict` はポインタ型だけ: 指定子の `restrict`(ポインタの typedef 以外)はその位置、関数へのポインタの `* restrict` は `*`。
- 型指定子の無い宣言の最初の識別子に識別子・`*` が続いて構文エラーになるとき(`typedef Byte FAR Bytef;` の `Byte`、
  `static Foo *p;`)は、clang と同じくその識別子で「unknown type name」。
- 同じスコープで別の種類として宣言し直した名前(typedef 名を変数・関数・列挙定数に、またはその逆)は名前の位置で
  「redefinition of 'x' as different kind of symbol」(宣言子を読んだ時点。メンバは別の名前空間)。
- `_Static_assert(式)`(メッセージ無し、C23)は拡張(厳密は `)` の位置で拒否)。`default` の重複は switch の終わりで、最後から
  2 つ目の `default` の位置(clang の ActOnFinishSwitchStmt の順)。前方参照の `enum E`(定義の前)は拡張(厳密はタグの位置)。
- **宣言されていない識別子**(オーケストレータの裁定、2026-12-10): 両モードとも、どの宣言も名前を与えない識別子は
  「use of undeclared identifier」(clang の err_undeclared_var_use は警告にできないエラー)。関数呼び出し `f(…)` は GNU モードでは
  暗黙の関数宣言として受理し(§12.8 の寛容な段。第 3 の裁定から `lenient=True` のときだけ)、既定は両モードとも「call to
  undeclared function」で拒否する。§12.12 の全分岐
  グラフだけは構成によってマクロが定義されない識別子を `Unresolved` に残す(`analyze_c_unit(keep_undeclared=True)`)。
  `graph_for_config` はそのような識別子が残る構成を select_config で返さず、前処理し直して普通の解析と同じく失敗させる。
  構文エラーの直前の識別子(`u8'a'`)も同じ。
- 負の要素数(要素数の式の位置)、ファイルスコープの可変長配列(名前の位置)。
- 整数定数式(case・列挙定数・ビットフィールドの幅・`_Static_assert`): const でない物の読み・関数呼び出し(`__builtin_*` を
  除く)・代入・`++`・文式・複合リテラルは「not an integer constant expression」(式の位置、括弧を含む)。const の物・コンマは
  clang が畳み込む拡張(厳密は拒否)。浮動小数点の case の値はエラー。`_Static_assert` の条件が 0 は「static assertion failed」。
- 同じ switch の case の値の重複(値の小さい順、後ろの case の値の位置)と、GNU の範囲との重なり(範囲の下限の位置)。
- `return`: 非 void の関数で void の式を返す(式の位置)、厳密モードの `-Wreturn-type`(void の関数が値を返す・非 void の関数が
  値を返さない。`return` の位置)と、void の関数が void の式を返す(拡張)。void の式で初期化・代入する(名前・演算子の位置)。
  片側だけ void の `?:`(拡張、その側)。
- `void *` と関数へのポインタの算術(`+` `-` `++` `--` `+=` `-=`、演算子の位置)と `sizeof` / `_Alignof` の void・関数型
  (型名はキーワード、式は被演算子の位置): 拡張(厳密モードは拒否)。
- 外部結合の `inline` 関数の中での static な関数・ファイルスコープの static 変数の使用(C17 6.7.4p3、拡張、使用の位置)。
- 型の異なる typedef の再定義(名前の位置。型は組込み型の正規形・タグ・typedef をたどった形で比べ、分からないものは比べない)。
- 拡張の報告は `__extension__` の被演算子とシステムヘッダの中では出さない。

**前処理**(§3、§3.1): GNU モードは pedwarn を警告に(マクロの再定義、`#ifdef A junk`、`#endif junk`)。check_c_variants の
GNU cpp も `-pedantic-errors` なし(`STATE_VERSION` 5)。マクロ展開から来たエラー(`defined` の誤り、閉じていない呼び出し)の
解析メッセージは clang の位置。厳密モードの `defined` を作る関数形式マクロ(clang の拡張の報告)、`__has_builtin` /
`__has_c_attribute` / `#include` のヘッダ名の clang の扱い。

**グラフ**(`GRAPH_SCHEMA_VERSION` 10 → 11):
- 関数定義の戻り値の型の要素数(`int (*row(int i))[4]` の `4`)は Func の `size` 子(clang の TypeLoc)。
- `typeof(int[3])` の要素数は宣言の `size` 子、配列の長さは初期化の形に使う(`array_lengths` は書かれた宣言子のものだけ)。
- 関数型の typedef による宣言 `fn_t f;` は Func(以前は大域 Var)。
- ブロックスコープの前方宣言 `struct S;` は decl 辺の `decl_place` に場所(後の定義が型を完成させ、Type はそこへ移る)。
- プロトタイプの引数に配列の要素数があるとき(`void va(int n, int a[n]);`、`void g(char b[16]);`、関数へのポインタの
  引数の中の `void h(int (*cb)(int a[N]));` も)、式をノードにし(clang の ParmVarDecl の TypeLoc の式。評価はしない)、引数を
  `Var(prototype=True, role=param)` にする(Func の ast には入れない。定義の引数とは別。要素数の式は Var の `ast(size)`)。
  宣言子の中の関数型の引数の要素数(変数・typedef・メンバ・型名の `int (*)(int a[N])` など)は宣言された物の `ast(size)` で、
  `derivation` は `…(i)` + その引数の分(`*(0)[]`: ポインタの指す関数の 0 番目の引数の配列)。その引数の `Var(prototype=True)`
  は後の要素数が名指すためだけで ast には入れない。関数宣言の返す型の要素数(`int (*h(void))[N];`)は Func の `ast(size)`。
  ブロックスコープの関数宣言では、これらの式は decl 辺の `decl_children`(その関数の式: clang の FunctionDecl の TypeLoc)。
  どれもプロトタイプのスコープで読む: 引数は宣言子から先で見え、そこで宣言したタグ(`int a[sizeof(struct S {…})]`)は
  プロトタイプのもので外からは見えない(定義では本体から見える)。同じタグの定義を 2 度読んでも定義は 1 つ(評価器が型名を
  読み直しても `defined_tags`)。
- `Func.noreturn`、`Call.noreturn`、cfg の枝 `noreturn`、定数条件で刈った辺(§6.2)、`static` 局所変数の初期化子(§6.3)、
  可変長配列の要素数の評価(§12.6)。

**検証役の数え方との差で、Orion が正しいもの**(監査の `one_file.py` / `summary.py` / `cfgcmp.py` を直した。§12.8.1 の audit3 の
説明と同じ判断):
- 厳密モードの比較相手は `-pedantic-errors` だけ(`-pedantic` なしの clang との比較は `-v` の参考表示)。
- libclang は `sizeof` / `_Alignof` の型名の可変長配列の要素数と、`a ?: b` の `a` を 2・3 度見せる(1 度に数える)。
- 無名の構造体・共用体のメンバを通る暗黙の MemberExpr は書かれていない(libclang は一部の段だけ見せる)。
- `&&label` は AddrLabelExpr の LABEL_REF で LabelDecl を参照する(Orion の Use → Label と同じ: 数えるようにした)。
- `__func__` の暗黙の Var・宣言なしの組込みの `Func(builtin=True)` は clang にファイル内の宣言が無い(数えない)。
- `typedef union { … } fu;` に `union fu` というタグは無い(libclang の綴りが typedef 名を返す)。
- 別ファイル(ヘッダ)で定義された関数をこのファイルで再宣言したときの宣言(Func の `decls` の記録で数える)。
- cfgcmp: 関数の見出しの読み方(`int (*row(int i))[4]`)、印の名前の変数(`size_t s1`)、マクロ引数の中の `&&` / `||`、
  `a ?: b` の数え方、ヘッダの関数の複雑度。

**オーケストレータの裁定(2026-12-10)を受けた追加**:
- **GNU モードの前処理の正解役を検査の側で使う**(`tools/conformance/c_gnu_pp_oracle.py`): GNU cpp 11(`-pedantic-errors` なし)
  が拒否すれば、その最初のエラーが正解(clang の前処理も拒否するときは、解析が clang の位置で報告する §3 の規則どおり clang の
  位置)。GCC と clang の前処理後のトークン列が違うときは、GCC の条件の選び方を反映した写し(`gcc_resolved_copy`: 同じ行と桁、
  条件指令と GCC が飛ばす群を空行に、マクロで書いた `#include` を GCC が見つけたヘッダ名に)を clang が構文解析する(clang
  自身の位置のまま)。check_c_pedantic と監査の one_file.py がこれを使い、x07・x31・x32・x33・p04・pp_u12 は既知の差でなく
  一致する。Orion の GNU モードの前処理結果のトークン列も GCC と比べる。
- **`__has_attribute` / `__has_builtin` の表**(§3.1): `make_target.compiler_names` で GCC の cc1 の中の識別子をすべて GCC に
  問い合わせ、非 0 のものを足した(`refresh_has`)。x31 の `__has_attribute(nodiscard)` が表に無く 0 になっていた。組込みターゲット
  の表も同じ方法で足した(arm は `__builtin_ia32_*` を除く)。
- **-Wreturn-type**: clang 18 の `ext_return_has_expr` / `ext_return_missing_expr` は DefaultError なので、GNU モードも拒否する
  (x27)。暗黙の int・暗黙の関数宣言も第 3 の裁定で既定は拒否、§12.8 の `lenient=True` で受理。
- **エラーの順**: 構文エラーで止まったとき、寛容モード(§13)で解析できた部分を検査つきで組み立て、構文エラーより前に
  意味の検査のエラーがあればそれを最初のエラーとして報告する(clang は位置順)。構文エラーのある宣言・文の中の、それより前の
  意味のエラーも 2026-12-11 から報告する(下の第 3 の裁定)。
- `__declspec(…)` は clang と同じく「'__declspec' attributes are not enabled」。型指定子の無い宣言の最初の識別子に識別子・`*` が
  続く構文エラーは「unknown type name」(その識別子)。
- **CFG の比較は射影**(`cfgcmp.py` + `cfg_model.py`): clang の式単位のブロックと Orion の文単位の cfg を、各文の式を clang の
  評価順(`=` は右辺が先、呼び出しは呼び先・引数・呼び出し、`&&` `||` `?:` は分岐、`if`/`while`/`for` の条件の `&&` `||` は直接
  分岐し `do` の条件は値を求めてから分岐、`sizeof` は評価しない、`_Generic` は選ばれた関連だけ、noreturn の呼び出しは EXIT へ)
  に展開して比べる。ENTRY から到達できる印だけを比べる。飛ばす関数は無い。そのため Orion に足したもの: `?:` / `&&` / `||` の
  被演算子が整数定数式ならその値を `value` に記録(clang が式の中で枝を刈る)、定数条件で取られない `?:` の腕の GNU 文式の文は
  cfg で到達しない(辺を張らない)、`_Generic` の関連の ast 辺に `selected`(制御式の型が分かるとき)。
- 残る範囲外の候補: なし(上のとおり検査の側で正解役を使い分けた)。

**オーケストレータの第 3 の裁定**(2026-12-11):
- **A. 暗黙の int・暗黙の関数宣言は clang に従う**: 既定は clang 18 の既定(DefaultError)どおり拒否し、位置も clang
  (暗黙の int は宣言子の始まり、K&R の宣言の無い引数は識別子の並びのその名前、暗黙の関数宣言は名前)。寛容な段は明示の
  オプション `lenient=True` / `--lenient`(§12.8 の表)。寛容な段が依る DefaultError はほかに `-ffreestanding` の外す `main` の
  検査(clang の CheckMain: 戻り値が `int` でない「'main' must return 'int'」は最初の型指定子、`inline` はその位置、引数の数・型は
  名前。`char **` は内側の `const` も可。厳密モードでは `_Noreturn`・可変長も)で、既定は検査する。`-Wint-conversion` /
  `-Wincompatible-pointer-types` は既定では拒否し、寛容な段で受理する(§12.17.1)。§12.12 の全分岐グラフは
  暗黙の関数宣言の呼び出しが残る構成を(`lenient` でなければ)select_config で返さず、解析し直して clang と同じく失敗させる。
- **B. 同じ宣言・文の中の、構文エラーより前の意味のエラー**: 構文エラーの位置までの本文を、構文解析器の表で閉じて
  (`)` `]` `}` `0` `;` `:` 名前 のうち表が受け取るものを、翻訳単位が終わるまで足す: `pipeline.completion`。`int a[-1] = ;` →
  `int a[-1] = 0 ;`)、検査つきで組み立てる。検査のエラーはそれが対象とする構文(式・宣言子・`return` の値・`_Static_assert`
  の宣言全体・switch 全体)の終わりとともに集め、終わりが構文エラーより前のものだけを数える(clang の Sema は構文を読み終えた
  ところで検査する。重複する case は switch の終わり、`_Static_assert` は `;` の後なので数えない)。閉じられないときは従来の
  寛容モードの組み立て。ついでに見つけて直した検査: ビットフィールドの幅(負「bit-field 'a' has negative width (-1)」、
  名前つきで 0「named bit-field 'a' has zero width」。名前の位置、名前の無いものは宣言の始まり)、整数定数式の中の 0 での
  除算・剰余(評価される側だけ。`0 ? 1/0 : 2` `0 && 1/0` は定数。評価されない側の変数・呼び出しは「folding」の拡張)、
  `void` の引数(他の引数と一緒・名前つき・修飾つき)。厳密モードの `()`(`-Wstrict-prototypes`)は §12.1.3 の決めたことの
  とおり従わない(`int main()` を clang -pedantic-errors は「deprecated in all versions of C」で拒否する。残る差)。
- **C. ZLIB_DLL の構成の位置**: 新しく解析したときに 220:8、入口(`graph_for_config`)が 220:1 だったのは、check_c_variants が
  前処理結果を見るために渡す `edit_preprocessed` があると、構文エラーの位置を組込み前処理系の記録(マクロ展開は呼び出しの位置、
  clang の getFileLoc)で直す処理を飛ばしていたため。本文を変えない `edit_preprocessed` では直すようにした(本文を変えるのは
  check_c_recovery だけで、そこは変えた本文の位置のまま)。clang は .c では 220:1(`ZEXTERN` の位置)。check_c_variants は
  入口の位置も新しい解析の位置と比べ、.i の上の clang の位置がマクロ展開のため比べられないときは clang に .c そのもの
  (ターゲットの sysroot と GNU cpp の定義済みマクロ、`c_clang_oracle.source_flags`)を通して比べる(`STATE_VERSION` 6)。

### 12.17.1 型の互換性と宣言の制約(2026-12-11、監査 audit5 の 45 件を含む)

clang 18 の Sema が型の情報で拒否するものを、Orion の型の情報で決まる範囲で同じ位置で拒否する。clang の診断の重さ
(DiagnosticSemaKinds.td、clang 18.1.8 で各モードを実測して確認)をそのまま使う:

- `err_*`: どのモードでもエラー。
- DefaultError の警告(`-Wint-conversion`、`-Wincompatible-function-pointer-types`): GNU モードと厳密モードでエラー。寛容な段
  (`lenient`、`LENIENT_FLAGS` の `-Wno-error=int-conversion -Wno-error=incompatible-pointer-types`、GNU モードのみ)では警告。
  システムヘッダの中では報告しない(clang は警告扱いの診断をシステムヘッダで出さない)。
- ExtWarn(`-Wincompatible-pointer-types`、`-Wincompatible-pointer-types-discards-qualifiers`、`-Wpointer-sign`、
  `-Wcompare-distinct-pointer-types`、`-Wpointer-integer-compare`、`-Wpointer-type-mismatch`、`-Wconditional-type-mismatch`、
  `-Wvoid-ptr-dereference`、`-Wknr-promoted-parameter`): **GNU モード(clang 18 の既定)では警告なので受理**、厳密モード
  (`-pedantic-errors`)ではエラー。`__extension__` の中でも消えない(実測)。
- Extension(`-Wpedantic` の関数ポインタと `void *` の変換・比較、0 との大小比較、`void *` の添字、同じ構造体へのキャスト、
  末尾でない可変長構造体のメンバ): 厳密モードだけエラー、`__extension__` で消える。

**型**(`graph/c_types.py`): ビルダーの `ctype` は修飾子・引数の型・配列の長さを持たないので、検査用に完全な型を別に持つ
(`("b", 名前, 修飾子)` / `("s", Type ノード, 修飾子)` / `("e", …)` / `("p", 指す型, 修飾子)` / `("a", 要素, 長さ)` /
`("f", 戻り値, 引数 or None, 可変長, K&R 定義の引数)`)。分からない型(未知の `typeof`、型を変える GNU 属性
`vector_size` `mode` `transparent_union` などが書かれた宣言、`_Float128` など)は None で、None の関わる検査は何も報告しない。
列挙型は clang と同じく負の値が無ければ `unsigned int`、あれば `int` と互換。式の型は宣言の型から C17 6.3 の変換
(配列・関数の型の変換、整数拡張、通常の算術型変換)で求める。合成型(C17 6.2.7p3)は再宣言で引き継ぐ(配列の長さ、
プロトタイプ)。

**位置**(clang 18 で実測): 代入・複合代入・二項演算子・比較は演算子、初期化は宣言の名前(波括弧の中は要素)、
引数は引数(呼び出しの括弧は含めない)、`return` は式、引数が足りないときは `)`、多すぎるときは最初の余分な引数、
関数でないものの呼び出しは `(`、`.` / `->` の誤りは演算子(`int` への `->` と知らないメンバは名前)、添字は `[`
(関数へのポインタの添字は基の式)、`if` / `while` / `do` / `for` / `switch` の条件の型は文のキーワード、`?:` は `?`、
キャストはオペランド(構造体へのキャストは `(`)、再宣言は名前、配列・関数の宣言子の形は `[` / `(`、`_Atomic(…)` と
`_Alignas` はキーワード、定数でない初期化子は clang の `getExprLoc`(演算子・メンバ名・それ以外は先頭)。

**検討した診断と扱い**(実装の場所。clang の名前):

| 診断 | 扱い |
|---|---|
| `ext_typecheck_convert_int_pointer` / `_pointer_int`(DefaultError) | 実装(`c_types.check_conversion`)。帰無ポインタ定数(整数定数式 0、`(void *)` に限る)は除く |
| `err_typecheck_convert_incompatible`(構造体・浮動小数点とポインタなど) | 実装(`check_conversion`)。GNU の透過共用体の引数は検査しない |
| `ext_typecheck_convert_incompatible_pointer` / `_pointer_sign` / `ext_typecheck_convert_discards_qualifiers` / `ext_nested_pointer_qualifier_mismatch`(ExtWarn) | 実装(`check_pointer_conversion`、clang の checkPointerTypesForAssignment の順) |
| `ext_typecheck_convert_incompatible_function_pointer`(DefaultError) | 実装 |
| `ext_typecheck_convert_pointer_void_func`(Extension) | 実装 |
| `warn_typecheck_convert_incompatible_function_pointer_strict` | 既定で無効: 対象外 |
| `err_typecheck_convert_*` の Error 版、ブロック・アドレス空間・所有権・ベクトル | C++ / ObjC / OpenCL / 拡張型: C17 では到達しない |
| `err_conflicting_types`、`err_redefinition_different_type` / `err_redeclaration_different_type` | 実装(`check_function_redeclaration` / `check_variable_redeclaration`、C17 6.2.7・6.7.6.3p15。K&R 定義とプロトタイプの合成は clang の MergeFunctionDecl の規則) |
| `ext_knr_promoted_parameter`(ExtWarn) | 実装(`knr_promotions`) |
| `err_static_non_static` / `err_non_static_static` / `err_redefinition` / `err_extern_non_extern` / `err_non_extern_extern` / `err_redefinition_different_kind` / `err_param_redefinition` | 実装(`check_local_redeclaration`、`check_kind_redefinition`、`c_decls.check_parameter_names`、二度目の初期化子・本体) |
| `err_typecheck_invalid_operands`、`err_typecheck_sub_ptr_compatible` | 実装(`operand_types`) |
| `ext_typecheck_comparison_of_distinct_pointers` / `_of_pointer_integer` / `ext_typecheck_ordered_comparison_of_function_pointers`(ExtWarn)、`ext_typecheck_ordered_comparison_of_pointer_and_zero` / `ext_typecheck_comparison_of_fptr_to_void`(Extension) | 実装(`comparison_types`) |
| `err_typecheck_unary_expr`、`err_typecheck_indirection_requires_pointer`、`ext_typecheck_indirection_through_void_pointer`、`err_typecheck_invalid_lvalue_addrof`、`err_typecheck_address_of`(レジスタ変数・ビットフィールド)、`err_typecheck_illegal_increment_decrement` | 実装(`check_unary_types`) |
| `err_typecheck_assign_const`、`err_typecheck_array_not_modifiable_lvalue`、`err_typecheck_non_object_not_modifiable_lvalue`、`err_typecheck_expression_not_modifiable_lvalue`、`err_typecheck_incomplete_type_not_modifiable_lvalue`、読み取り専用の左辺値 | 実装(`check_modifiable`) |
| `err_typecheck_subscript_value` / `_not_integer`、`err_subscript_function_type`、`ext_gnu_subscript_void_type` | 実装(`check_subscript_types`) |
| `err_typecheck_member_reference_struct_union` / `_arrow` / `_suggestion`、`err_typecheck_incomplete_tag`、`err_no_member` | 実装(`check_member_types`) |
| `err_typecheck_call_not_function`、`err_typecheck_call_too_few_args*` / `_too_many_args*` | 実装(`check_call_types`、プロトタイプのある関数だけ) |
| `err_typecheck_statement_requires_scalar` / `_integer`、`err_typecheck_cond_expect_scalar`、`err_typecheck_cond_incompatible_operands`、`ext_typecheck_cond_incompatible_pointers` / `_pointer_integer_mismatch`(ExtWarn) | 実装(`check_condition_types`、`check_conditional_types`) |
| キャストの `err_typecheck_expect_scalar_operand`、ポインタと浮動小数点、構造体への「used type」、`ext_typecheck_cast_nonscalar` | 実装(`check_cast_types`)。共用体へのキャスト(GNU)は検査しない |
| `err_illegal_decl_array_of_functions`、配列の不完全な要素型、`err_func_returning_array_function` | 実装(`c_decls.check_declarator_shape`) |
| `err_typecheck_decl_incomplete_type`、`err_tentative_def_incomplete_type`(翻訳単位の終わり)、`err_typecheck_incomplete_array_needs_initializer`、`err_sizeof_alignof_incomplete_or_sizeless_type` | 実装(`check_object_type`、`finish_checks`、`check_sizeof_complete`) |
| `err_field_incomplete_or_sizeless`、`err_field_declared_as_function`、`err_flexible_array_not_at_end` / `_empty_aggregate` / `_union`、`ext_variable_sized_type_in_struct`(Extension)、`err_duplicate_member`、`err_anonymous_record_member_redecl`、`err_redefinition_of_enumerator`、`err_not_integral_type_bitfield`、`err_bitfield_width_exceeds_type_width` | 実装(`check_member`、`check_flexible_members`、`check_anonymous_member`、`check_enumerator_name`) |
| `err_illegal_initializer`、`err_block_extern_cant_init`、`err_init_element_not_constant`、`err_variable_object_no_init` | 実装(`check_initializer_allowed`、`check_constant_initializer`: clang の Expr::isConstantInitializer の「犯人」、`check_vla_initializer`) |
| `err_field_designator_unknown`、`err_array_designator_too_large` / `_negative` | 実装(`check_designators`) |
| `err_assoc_compatible_types`、`err_generic_sel_no_match` | 実装(`check_generic`) |
| `err_atomic_specifier_bad_type`、`err_alignment_not_power_of_two`、`err_alignas_underaligned`、`_Thread_local` の関数 | 実装(`check_atomic_specifier`、`check_alignas`、`check_thread_local_function`) |
| `err_redefinition`(タグ)、`err_use_with_wrong_tag` | 実装(`check_tag`) |
| `switch` から可変長の型の宣言の後の `case` へ、可変長の型の `typedef` を越える `goto` | 実装(c_builder の jumps に `case` と VM の typedef を加えた) |
| GNU モードの `case k:`(`const int k`)の重複 | 実装(`folded_case_value`: 畳み込んだ値で重複を見る。ノードの `value` は変えない) |
| `warn_atomic_member_access`(DefaultError、`-Watomic-access`) | 実装(`check_member_types`、演算子の位置)。実測: GNU・厳密・寛容のどれでもエラー(寛容な段のフラグは下げない)。`_Atomic` は完全な型の修飾子として持つ(`_Atomic(T)` も。clang の AtomicType: 修飾の違う型とは互換でない) |
| `ext_initializer_union_overrides`(DefaultError) | **警告だけ、すること無し**。C では clang は `warn_initializer_overrides`(Warning、`-Winitializer-overrides`)を使い、`ext_` 版は C++ のもの。実測: `union U u = { .a = 1, .b = 2 };`・`{ .a = 1, .a = 2 }`・入れ子の `.s.x` の後の `.a` は GNU・`-pedantic-errors`・寛容のどれでも「warning: initializer overrides prior initialization of this subobject」で受理(`tc_more_n04` `n05` `n06` `n24` `n25`) |
| `warn_builtin_unknown`(DefaultError、`-Wimplicit-function-declaration`)と `__builtin_*` 一般 | 実装(`pipeline.undeclared`、名前の一覧は clang 18.1.8 の Builtins.def / BuiltinsX86(_64).def から生成した `languages/c/clang_builtins.py`、`ORION_CLANG_TARGET` が ARM / AArch64 ならその一覧)。実測: 知らない `__builtin_x(…)` の呼び出しは GNU・厳密でエラー「use of unknown builtin」(名前の位置)、寛容な段は警告(受理)、呼び出しでなければ「use of undeclared identifier」。知らない `__sync_x` / `__atomic_x` … は暗黙の関数宣言(同じ扱い)。システムヘッダの中は報告しない(警告扱い) |
| 組込み関数の呼び出しの検査: プロトタイプの引数の数、`I` の引数(`err_constant_integer_arg_type`)、`warn_argument_invalid_range` / `err_argument_invalid_range`、x86 の丸めモード・gather / scatter の scale・AMX のタイル(範囲 [0,7] と `err_x86_builtin_tile_arg_duplicate`)・32 ビット専用(`err_32_bit_builtin_64_bit_tgt`)、`__builtin_alloca_with_align`(2 の冪・8 以上・2147483647 以下)・`__builtin_assume_aligned`(定数・2 の冪)、ARM / AArch64 の即値(手書きの `CheckARMBuiltinFunctionCall` / `CheckAArch64BuiltinFunctionCall`、NEON の型コード `err_invalid_neon_type_code` と RFT による範囲、SVE / SME の ImmCheck の種類ごとの範囲・倍数・回転の値) | 実装(`c_decls.check_builtin_arguments`、呼び出しの先頭。引数の数の誤りは `)` / 最初の余分な引数)。表は clang 18.1.8 の Builtins*.def の型文字列・SemaChecking.cpp と、clang-tblgen 18.1.8 が arm_neon.td / arm_fp16.td / arm_sve.td / arm_sme.td / arm_mve.td / arm_cde.td から作る .inc から生成した `graph/c_builtin_args.py` と `languages/c/clang_builtins.py`(生成: `tools/conformance/gen_c_builtin_tables.py`、入力の取り方はその説明)。ターゲットは `ORION_CLANG_TARGET`(既定 x86-64、`aarch64*` / `arm*`)。実測: 範囲外は 3 モードともエラー(x86 の即値は DefaultError の警告で寛容な段でもエラー、評価されない式・到達しない分岐・システムヘッダでは出ない)。ARM は `tools/conformance/check_c_target_builtins.py`(`tests/conformance/c_target_builtins/` を aarch64-linux-gnu と armv8a-linux-gnueabihf の clang と比べる)、x86 は `tc_builtin_*` |
| MVE / CDE の組込み関数(`__builtin_arm_mve_*` / `__builtin_arm_cde_*`) | 型文字列が空で、clang は直接の呼び出しを「use of unknown builtin」とする(実測)。arm_mve.h / arm_cde.h の `__clang_arm_builtin_alias` の付いた overloadable な関数からだけ届き、Orion はその宣言を扱わないので、範囲の表(生成済み)は使われない |
| AArch64 の SVE / SME の型(`__SVInt8_t` … `__SVCount_t`) | 実装: `ORION_CLANG_TARGET` が AArch64 なら clang の予約する型名(AArch64SVEACLETypes.def、`system_headers._target_types`)。実測: `-march` に SVE が無い既定のターゲットでは SVE 型の局所変数(名前)と、SVE 型の引数・戻り値の関数定義(関数の終わりに関数名で)が「SVE vector type … cannot be used in a target without sve」、`sizeof` は「sizeless type」(`check_sve_local` / `check_sve_function` / `check_sizeof_complete`) |
| SME の ZA 状態・ストリーミングモード(`-Wundefined-arm-za`、`checkArmStreamingBuiltin`) | **警告だけ、すること無し**(実測: `__builtin_sme_svzero_mask_za(255)` は `-pedantic-errors` でも警告で受理) |
| `__builtin_cpu_supports` / `__builtin_cpu_is`(x86-64 だけ。ARM / AArch64 の clang 18 は「use of unknown builtin」) | 実装(`c_decls.check_special_builtin`、呼び出しの先頭)。文字列リテラルでなければ「expression is not a string literal」、一覧は llvm の X86TargetParser.def の X86_FEATURE_COMPAT と X86_MICROARCH_LEVEL(44)/ X86_VENDOR・CPU_TYPE(_ALIAS)・CPU_SUBTYPE(_ALIAS)(64)に無ければ「invalid cpu feature string for builtin」/「invalid cpu name for builtin」。3 モードともエラー |
| ARM / AArch64 の `__builtin_arm_rsr` / `rsrp` / `wsr` / `wsrp` / `rsr64` / `wsr64`(AArch64 は `rsr128` / `wsr128` も) | 実装(`check_special_register`、clang の SemaBuiltinARMSpecialReg): 文字列リテラル、`:` で区切った欄の数(ARM の 64 ビット版は 3、他は 5、名前だけも可)、ARM の `cp`/`p` と `c` の接頭辞、各欄の範囲、AArch64 の PSTATE への書き込み(`spsel` … `tco` は [0,15]、`allint` `pm` は [0,1])。「invalid special register for builtin」は呼び出しの先頭 |
| 排他的ロード・ストア(`__builtin_arm_ldrex` / `ldaex` / `strex` / `stlex`)と AArch64 の MTE(`__builtin_arm_irg` / `addg` / `gmi` / `ldg` / `stg` / `subp`) | 実装(`check_exclusive` / `check_memory_tagging`、clang の CheckARMBuiltinExclusiveCall / SemaBuiltinARMMemoryTaggingCall): 引数の数、アドレスがポインタか、指す型(整数・浮動小数点・ポインタ、ARM は 64 ビット・AArch64 は 128 ビットまで)、`const` / `volatile` 以外の修飾子を落とす(ExtWarn: 厳密モードだけ)、`strex` の値の変換、MTE の引数の型、`addg` の [0,15]、`subp` の互換な型。位置は呼び出しの先頭(値の変換は引数) |
| NEON のポインタ引数の要素型(`PtrArgNum`) | 実装(`neon_pointer`、型コードの要素型へのポインタへの代入として: clang の getNeonEltType。AArch64 は多項式が unsigned、64 ビットは long)。実測: 違う要素型は「incompatible pointer types」(ExtWarn: GNU は警告で受理、厳密はエラー)、整数は int-conversion(エラー)。位置は引数 |
| 組込み関数の引数の型(プロトタイプの引数への変換) | 実装(`builtin_signature_types`: 型文字列の各引数の型へ、普通の関数呼び出しと同じ変換の検査。ベクトル・half・va_list などの型は検査しない) |
| 不完全な構造体の値(`*p;`、`(void)*p`、`?:` の腕、引数・代入・初期化・演算子のオペランド) | 実装(`c_types.check_value_complete`: clang の DefaultLvalueConversion「incomplete type … where a complete type is required」、式の位置)。実測: 3 モードともエラー、`&*p` は受理。不完全な型へのポインタの演算(`p + 1`、`p - q`、`p++`: 「arithmetic on a pointer to an incomplete type」、演算子)、添字(「subscript of pointer to incomplete type」、`[`)、可変長引数の不完全な型(「argument type … is incomplete」)も |
| `-Wstrict-prototypes` | 従う(§12.1.3、2026-12-11 の決定): 厳密モードは `()` の `(` でエラー |
| (監査 audit6)`err_typecheck_convert_incompatible` の複素数とポインタ・構造体 | 実装(`check_conversion`: `_Complex` は他の検査では「分からない型」のまま、この組だけ判定) |
| `err_typecheck_cond_expect_scalar` / `err_typecheck_statement_requires_scalar` / `err_typecheck_invalid_operands` / `err_typecheck_unary_expr` の `void` のオペランド | 実装(`void` を除外していたのをやめた。`?:` の条件は `?`、文の条件はキーワード、演算子は演算子) |
| `err_typecheck_address_of`(レジスタ配列の暗黙の変換) | 実装(`check_register_array`: `register` の配列を括弧に包まずに書いて配列からポインタへ変換するところ、識別子の位置。`sizeof` / `&` / `typeof` の被演算子は変換しない。呼び出しの唯一の引数の括弧は ParenExpr でない) |
| `err_array_init_wide_string_into_char` / `_narrow_string_into_wchar` / `_incompat_wide_string_into_wchar`、`err_array_init_not_init_list` | 実装(`check_array_init` / `string_init_kind` = clang の IsStringInit。wchar_t は x86-64 Linux で int、ARM・AArch64 で unsigned int(`types.wchar_signed`)、char16_t / char32_t は unsigned short / unsigned int。宣言の名前の位置。波括弧の中の文字列は IsStringInit が成り立つときだけ文字列の初期化、そうでなければ最初の要素の初期化) |
| `ext_excess_initializers`(配列・構造体・共用体・スカラー・char 配列)、`ext_initializer_string_for_char_array_too_long`、`ext_many_braces_around_init`(ExtWarn) | 実装(`init_extension` / `check_string_length`: 意味上の形を作るとき。最初の余分な要素、文字列、内側の `{` の位置) |
| `err_flexible_array_init` / `ext_flexible_array_init`、`ext_flexible_array_in_array`、`ext_flexible_array_in_struct` | 実装(`check_flexible_init`: 静的記憶域の変数のいちばん外の対象と空の `{}` は Extension、それ以外はエラー。配列の要素は `[`、入れ子のメンバは名前。可変長構造体を持つメンバの構造体・共用体も可変長) |
| `ext_typecheck_cast_to_union` / `err_typecheck_cast_to_union_no_type` | 実装(`check_cast_types`: メンバと同じ型からのキャストは Extension、それ以外はエラー。`(` の位置) |
| `ext_integer_increment_complex` | 実装(`check_unary_types`: `++` / `--` の演算子の位置、Extension) |
| `err_typecheck_lvalue_casts_not_supported` | 実装(`check_modifiable`: キャストの先頭)。文法の代入の左辺を `conditional` にした(clang と同じく左辺値でない左辺は意味のエラー「expression is not assignable」で、構文エラーにしない)。`++` / `--` の被演算子も `cast` |
| `err_vla_decl_in_file_scope` / `err_vm_decl_in_file_scope` / `err_vla_decl_has_static_storage` / `err_vla_decl_has_extern_linkage` / `err_vm_decl_has_extern_linkage` / `err_typecheck_field_variable_size` / `ext_vla_folded_to_constant` | 実装(`fix_variably_modified`: §12.19) |
| `cleanup` 属性の引数(未宣言、関数でない) | 実装(`check_cleanup_attribute`: 引数の位置) |
| `ext_enum_value_not_int` | 実装(`check_enumerator_range`: 名前の位置、Extension) |
| ポインタの代入で配列の要素の修飾子(`int (*)[3]` → `const int (*)[3]`) | clang は getUnqualifiedArrayType で要素の修飾子を指す型の修飾子として比べる: 受理(以前の Orion は互換でないとしていた) |

**「expected ';'」の位置**(`languages/c/pipeline.py` の `expected_after_previous` / `after_previous_error`、
`source_map._recorded_error_message`): clang の ExpectAndConsume は区切り記号を期待するとき **前のトークンの末尾**
(getLocForEndOfToken)で報告する。構文エラーのトークンで LR 表が `;` を受け取れるなら(式文・宣言・`return`・`break`・
`goto`・`do … while`・メンバ宣言・`_Static_assert` の後)「expected ';'」を前のトークンの末尾に、`case` / `default` の `:`、
列挙子の間の `,` も同じ。除くもの: `for` の見出しの `;`(clang はトークンの位置)、`:` と `,`(clang の IsCommonTypo)、
宣言指定子だけの後(「expected identifier or '('」はトークンの位置)、`)` `]` `}`(clang の BalancedDelimiterTracker は
トークンの位置)。前のトークンがマクロの展開から来たときは、それが(最も外の)展開の最後のトークンなら呼び出しの末尾、
そうでなければ clang の位置は無効になり今のトークンで報告する。関数の宣言子でない宣言子(またはプロトタイプ)の後に
宣言指定子や `{` が来たとき(`int x int y;`)も「expected ';' after top level declarator」を前のトークンの末尾に置く。
`break` / `continue` がループの外にあるときは、その後の構文エラーより先に報告する(clang は `;` を探す前に Sema が動く)。

**検証**: `check_c_pedantic.py` のケースに `tc_*`(変換・演算子・再宣言・初期化)、`dc_*`(宣言の制約、定数の初期化子)、
`sc_semi_*`(「expected ';'」)、`a5_*`(監査 audit5 の 45 件の入力)を加え、clang と機械的に比べる。`tests/graph/test_c_type_checks.py`
は各ケースの Orion の判定を書き、clang があれば clang の判定とも比べる。壊し方(`check_c_mutations.py`):
`int-conversion-accepted`、`pointer-qualifiers-ignored`、`redeclarations-unchecked`、`declaration-constraints-off`、
`semicolon-at-next-token`(pedantic が検出)。

**厳密モードの ext 診断の確認**(2026-12-11): 上の表の ExtWarn / Extension の各々に clang が `-pedantic-errors` でエラーにする
ケースがあり(`-Wincompatible-pointer-types` `tc_conv_a48` `a69` `tc_ops_c13` `c73`、`-Wpointer-sign` `a50` `a65` `c18`、
`-Wincompatible-pointer-types-discards-qualifiers` `c02` `a49` `e18`、`-Wpedantic`(関数ポインタと void ポインタ) `a51` `c48`、
0 との大小比較 `c45`、`-Wcompare-distinct-pointer-types` `a27` `c44`、`-Wpointer-integer-compare` `a28`、関数ポインタの大小比較
`tc_more_n37`、`-Wpointer-type-mismatch` `a30`、`-Wconditional-type-mismatch` `a31`、`-Wvoid-ptr-dereference` `a21` `c76`、
`-Wknr-promoted-parameter` `d01`、`-Wgnu-pointer-arith` `c65`、同じ型へのキャスト `e12`、
`-Wgnu-variable-sized-type-not-at-end` `dc_decl_j24`)、Orion も同じ位置で拒否する(`check_c_pedantic.py`)。
`ext_param_not_declared` は K&R の担当(別の作業)。

### 12.18 監査 audit5 を受けた変更(2026-12-11)

独立監査 5 回目(162 ファイル。正解役は clang 18.1.8: GNU モードは `-std=c17 -fgnu-keywords` と前処理の GNU cpp(`-pedantic-errors`
なし)、厳密モードは `-std=c17 -pedantic-errors`。桁は文字単位)の指摘のうち、型の互換性・Sema の検査(別の作業)以外を直した。

**1. clang の畳み込み**(`graph/c_constant.py` の `Evaluator.fold` / `fold_value` / `fold_truth` / `try_bool`): 整数定数式の外で
clang の評価器が値を出すもの。
- const 修飾で volatile でない、初期化子が畳めるオブジェクト(局所・`static`・ファイルスコープ。整数・列挙・浮動小数点・
  ポインタ、const の配列の要素・構造体のメンバ。配列と構造体は位置の初期化子と 1 段の指示子 `[i] =` `.f =` まで。
  初期化子は宣言の位置の有効範囲で 1 度だけ評価して覚える: `CGraphBuilder.const_fold`)。初期化子の無いもの(`const int k;`、
  `extern`)、`volatile`、副作用のある初期化子は畳まない。
- アドレス: 文字列リテラル・関数・静的記憶域のオブジェクト(配列は先頭)とその要素・メンバ(`&g` `ga` `gf` `"s"` は真)。
  自動変数のアドレスは定数でない(CheckConstantExpression)。ポインタの比較(同じ物の中の位置、別の物どうしの `==` は偽、
  null との比較)・加減算、`(void *)0` は偽・`(void *)1` は真、ポインタの整数へのキャストはポインタの幅のときだけ。
  文字列・const 配列の添字と `*` は要素の値(`"abc"[1]`、`*""`)。
- カンマ演算子は右の値(左が畳めなければ副作用として記録: `EvaluateAsInt` は副作用を許さない)、`({ 式; })` は式の値、
  `__builtin_constant_p` は畳めれば 1、畳めず副作用があれば 0、それ以外は不明(clang の CFG は刈らない。整数定数式の中では 0)。
- CFG(`if` `while` `do` `for` の条件、`?:` `&&` `||` の被演算子)は tryEvaluateBool: 上の畳み込みに `x * 0` `x & 0`(どちらかの
  被演算子が副作用なしに 0、かっこで包むと対象外)と `checkIncorrect{Logic,Equality,Relational,BitwiseOr}Operator`(clang 18
  CFG.cpp をそのまま移した)。条件は文を作るとき(その有効範囲)に判定し、`_Fn.known` / `switch_value` に持つ。定数の
  `switch` の値は `EvaluateAsRValue`(副作用があっても畳む: `switch ((s(), 1))`)。
- case の値・列挙子・ビットフィールドの幅・`_Static_assert` の値は、GNU モードで clang が畳み込みを拡張として受理する
  (`-Wgnu-folding-constant`)ので畳んだ値(`const int k = 2; case k:` は 2。重複する case もこの値で調べる)。厳密モードは
  従来どおり「folding it to a constant is a GNU extension」で拒否。配列の要素数は、clang が型を直す宣言でだけ畳む
  (2026-12-11、監査 audit6: §12.19 の「可変長配列の畳み込み」。ブロックの中の普通のオブジェクトでは VLA のまま)。
- 確かめ方: 刈る / 刈らないの各形(上のすべて、約 120 個)を clang の `-analyze -analyzer-checker=debug.DumpCFG` の到達で
  比べて一致(`tests/graph/test_c_audit5.py` に代表)。式の中の `?:` `&&` `||` の被演算子が const の Use のとき、Orion は
  その Use に `value` を持つが、監査の射影(`cfg_model.py`)は Use の値を列挙子からしか読まない(検査の側の限界)。

**2. dfg は到達できる cfg だけ**: §6.3。`_Flow.reachable`。

**3. GNU の指示子**: §12.1 の表。生成規則 272 → 275、状態 535 → 546、LALR 競合 0(`check_tables.py`)。
`c_node_map` は libclang の `name: value` の DesignatedInitExpr を指示子として読む(`?:` と誤読しない)。

**4. `[*]` の位置**: プロトタイプの外は `[` で「star modifier used outside of function prototype」(Sema::BuildArrayType)、関数定義
の引数は、`[*]` を持つ最初の引数の名前(無ければ名前の来る位置)で「variable length array must be bound in function
definition」(CheckParmsForFunctionDef。引数の中の関数宣言子の引数の `[*]` は対象外)。

**5. K&R の宣言されていない引数**(audit6 R22 で「最初」→「最後」): 暗黙の int の K&R 定義では、宣言されていない引数の
うち**最後のもの**(clang の ActOnFinishKNRParamDeclarations は識別子の並びを後ろから見る。`int add(a, b)` は `b`)のエラー
(名前の位置)が型の無い
ことより先(clang は K&R の宣言を閉じてから定義を始める)。どのモードでも(厳密モードでも最初のトークンでは止めない)。
寛容モードの宣言されていない引数の Var は名前の位置(clang の ParmVarDecl)。

**6. 厳密モードの前処理は clang -pedantic-errors**(§12.1.3)。GNU cpp の `-pedantic-errors` と clang の `-pedantic-errors` が
違うもの(約 90 形を両方と Orion で比べた。`ppsurvey`):

| 形 | GNU cpp -pedantic-errors | clang -pedantic-errors(厳密モード) |
|---|---|---|
| `#if` の整数の桁あふれ(`0x7fffffffffffffff + 1`、`* 2`、単項 `-`、`/ -1`、`1 << 63`) | エラー(pedwarn) | 警告(受理) |
| 複数文字の文字定数 `'ab'`、長すぎる `'abcde'` | 警告 | 警告(以前の Orion はエラーにしていた) |
| ワイド・Unicode の複数文字 `L'ab'` `u'ab'` | 警告 | エラー(文字定数の先頭) |
| 素の文字定数の非 ASCII 文字 `'é'` | 警告(複数文字) | エラー(文字定数の先頭) |
| 範囲外・不明のエスケープ `'\777'` `'\x100'` `'\q'` | エラー(文字定数の先頭) | エラー(`\` の位置) |
| `#if (1, 2)`(評価されるかっこの中のカンマ) | エラー(右のかっこ) | エラー(カンマ)。評価されないものは受理 |
| `#if 1, 2`(いちばん外のカンマ) | エラー(pedwarn) | エラー「expected end of line」(カンマ。GNU モードは GCC どおり受理) |
| `#undef __FILE__` `__STDC_VERSION__` など clang の組込み・定義済みの `__STDC*` | 受理 | エラー(名前) |
| 指令の中の識別子の `$`(`#define $x 1`) | 受理 | エラー(`$`。本文の識別子は従来どおり C の字句段) |
| 読み飛ばす群の中の閉じていない `'a` | エラー(pedwarn) | 受理(clang は読み飛ばす行を raw で読む) |
| 不正な `##` | エラー(左の字句) | エラー(`##` の位置 = マクロの呼び出しの名前) |
| `#` の後ろが引数でない | エラー(引数の並びの終わり) | エラー(`#` の次の字句) |
| `__has_include "x.h"`(`(` が無い) | エラー(被演算子) | エラー(名前の直後) |
| オブジェクト形式マクロが作る `defined` | エラー(pedwarn) | 受理(関数形式のときだけ報告。従来どおり) |

GNU モード(GNU cpp、`-pedantic-errors` なし)の受理は変えない。両方の前処理系が拒否するもの(不正な `##`、`#` の後ろが引数
でない、`__has_include` に `(` が無い)は §3 のとおり両モードとも clang の位置(GCC の位置から直した)。

**7. エラーの順**: (a) clang は前処理と構文解析を 1 回で通す。順は**処理の順**(テキストの位置の順ではない: 2026-12-11
監査 audit6 R27 で改めた)。前処理でエラーになったら、組込み前処理系をエラーの後も続けるモードで前処理し直し、解析・組み立て
をする。構文エラーは、パーサが止まった字句(「expected ';'」のように前の字句の後ろで報告するものは、それを見つけた次の
字句)が、前処理のエラーが起きたときまでに出力された字句(前処理系の診断に `out_index` = それまでに出力した字句の数を持つ)
なら先、そうでなければ前処理のエラーが先(`source_map._trigger_index`)。マクロ呼び出しの引数を読む間・展開する間に起きた
前処理のエラーは、その展開の字句での構文エラーより先(`LOG("x")` の可変引数の省略は `3:23`、展開された `printf("x", )` の
`)` より先)。構文エラーでない意味のエラーは従来どおり位置で比べる(`source_map._error_before_preprocessing_error`)。(b) 暗黙の int は宣言子が
終わったところで報告する(§12.1)。

**8・9. キャッシュ**: §12.10。

**10. シフトと桁あふれ**: §12.15。

**11. `check_c_cases._json_init_places`**: clang の JSON の桁(バイト)を文字に直して libclang の位置と比べる
(`c_clang_oracle.char_place`)。

**暗黙の関数宣言**(オーケストレータの裁定): §6.1。clang と同じく暗黙の Func を作り、暗黙の宣言の位置を `implicit_at` に
持つ。監査の名前の比較(検証役のハーネスの写し)は、clang の暗黙の FunctionDecl(libclang では書かれた木に無く、参照の
`referenced` の位置 = 作った呼び出しの名前で分かる)と `implicit_at` を (名前, 行, 桁) で突き合わせる。

**GCC だけが拒否する前処理エラー**: GNU モードの最初のエラーはテキスト順で最初のもの(前処理の誤りは GCC の位置、構文の
誤りは clang の位置)。正解役 `c_gnu_pp_oracle.gnu_verdict` も、GCC だけが拒否するとき clang の最初のエラーが手前ならそれを
採る。GCC 11 だけが拒否する形の例: `#define F(a,...) #__VA_OPT__(a)`(GCC 11 は `#` の後ろが引数でないとして拒否、
clang は C23 の `#__VA_OPT__` を受理)。厳密モード(clang)では `#__VA_OPT__(…)` を受理して、置き換えた群を文字列にする。
ケース `c_pedantic/a5_gcconly_*.c`、`a5_va_opt_stringify.c`。

**残る差(監査 5 の 162 ファイルのうち)**: 型の互換性・Sema の検査の 45 ファイル(別の作業)。

壊し方(`check_c_mutations.py`): `const-objects-unfolded`、`cfg-tautologies-unpruned`、`dfg-unreachable-defs`、
`gnu-designators-rejected`、`star-error-old-places`、`kr-undeclared-late`、`kr-param-unplaced`、`pp-gcc-pedwarns`、
`pp-errors-first`、`implicit-int-at-start`、`cache-key-drops-false`、`cache-probes-ignored`、`shift-count-unsolved`、
`json-columns-bytes`(`constant-conditions-kept` は新しい判定 `known_condition` を壊すように直した)。
ケース: `tests/conformance/c_cases/f01_folded_constants.c`(畳んだ定数)、`f02_utf8_init_columns.c`(UTF-8 の初期化子の桁)、
`f03_gnu_designators.c`(GNU の指示子、`--all-nodes` も)、`tests/graph/test_c_audit5.py`、`tests/graph/test_cache.py`。

### 12.19 監査 audit6 を受けた変更(2026-12-11)

独立監査 6 回目(119 ファイル、根本原因 33 系統。正解役は §12.18 と同じ)は 2 つの作業で直した。前半(**定数・配置・Sema**)と後半(**前処理・エラーの位置・属性・暗黙の宣言・文式・noreturn・`build_project`**)。両方の変更で出力(厳密モードのマクロ、畳み込み、配置、属性の名前、
宣言の始まりの行)が変わるので `GRAPH_SCHEMA_VERSION` 11 → 12(古いキャッシュは作り直す、§12.10)。

#### 12.19.1 定数・配置・Sema

独立監査 6 回目(119 ファイル。正解役は §12.18 と同じ)の指摘のうち、定数・型の配置・Sema の層の R1〜R6、R8、R10〜R21
(st11 `#elifdef` を除く)、R23、R32、R34 と、仕様に書いていた既知の差 ty48(ファイルスコープの配列の要素数を畳まない)を直した。
前処理・エラーの位置・暗黙の宣言の有効範囲・文式の CFG・寛容モードの noreturn・属性の行・`build_project` の引数は別の作業。

- **R1 `_Generic`**: 定数式の中で選ばれた関連の値を使い、制御式は評価しない(§12.15)。
- **R2 配置**: `packed` / `aligned` / `#pragma pack`(§12.15「配置を変える属性」)。
- **R3・R4・R5・R19・R20 定数**: 複数文字の文字定数、`_Bool` へのキャスト、浮動小数点の 0 除算、整数定数式の浮動小数点の規則と
  エラーの位置、列挙子の範囲(§12.15)。
- **R6 `_Alignof(式)`**: 文法に `unary : _ALIGNOF unary` を足した。R23 で代入の左辺を `conditional`、`++` / `--` の被演算子を
  `cast` にした(clang と同じく、左辺値でないものは意味のエラー)。C17 の表は生成規則 275 → 276、状態 546 → 540、LALR 競合 0
  (`check_tables.py`)。
- **R8・R10〜R18・R21・R23**: §12.17.1 の表の(監査 audit6)の行。
- **可変長配列の畳み込み**(R14・R16・ty48、clang の TryToFixInvalidVariablyModifiedType): 要素数が整数定数式でない配列は VLA
  (`ice_problem` が None でない要素数も含む: `int a[(1, 2)]`、`const int k; int a[k]`)。clang が型を直す宣言 — ファイルスコープの
  オブジェクトと typedef(ポインタ・配列の中の要素数も)、ブロックの `static` の配列・`extern`、メンバ、初期化子のある
  ブロックの配列 — では、副作用なしに畳めて負でない要素数を畳んで定数の配列にし、厳密モードは「variable length array folded to
  constant array as an extension」(名前の位置)。畳めなければファイルスコープ「variable length array / variably modified type
  declaration not allowed at file scope」、`static`「… cannot have 'static' storage duration」、`extern`「… cannot have 'extern'
  linkage」、メンバ「fields must have a constant size: 'variable length array in structure' extension will never be supported」
  (負の値のメンバと typedef は「array size is negative」)、初期化子のあるブロックの配列は従来の「variable-sized object may not be
  initialized」。畳んだ要素数は `array_lengths` と完全な型の長さに入る(`int table[k]` は [3])。可変長配列の `sizeof` は整数
  定数式でも定数の初期化子でもない(`sizeof` の位置)。`__builtin_expect(n, 0)` は第 1 引数が定数のときだけ定数、
  `__builtin_object_size(p, t)` は `p` が副作用を持つか、指す物の分かるアドレスのときだけ定数(帰無ポインタは定数でない)。
- **R15・R34**: §12.4 のブロック内の `extern`。式の型名の中で定義した構造体(`sizeof(struct { int:(…); })`)は clang の JSON の
  関数に宣言が無く、Orion もその Type を関数の木に入れない: `c_node_map` の libclang の側も式の下の STRUCT_DECL / UNION_DECL /
  ENUM_DECL の中を辿らない(以前は中の `__builtin_types_compatible_p` の型名の式だけを拾っていた)。
- **R32 `__builtin_types_compatible_p`** の値(§12.15)。
- **CLI**: `--call-tree` の `call_details` で、宣言の無い暗黙の Func への呼び出しは `unresolved`(§6.1)。

ケース: `tests/conformance/c_pedantic/a6_*.c`(225 本。値は clang の値で `_Static_assert` を書いて機械的に比べる)、
`tests/graph/test_c_audit6.py`。壊し方(`check_c_mutations.py`): `generic-controlling-evaluated`、`layout-attributes-ignored`、
`multichar-as-char`、`float-ice-accepted`、`vla-bounds-unfolded`、`init-extensions-unchecked`。

#### 12.19.2 前処理・エラーの位置・属性・暗黙の宣言・文式・noreturn・build_project

R7、R9 + H6、st11、R22、R24〜R31、R33。

**R7 C23 の `[[...]]` 属性**(`system_headers._c23_attribute_groups`、`pipeline.CGrammar.c23_attributes`): `[` `[`(間の空白可、
`<:<:` も)から対応する `]` `]` までを 1 つの字句 `C23_ATTRIBUTE` にする(閉じなければそのまま)。clang 18 は C17 でも拡張
(`-Wc23-extensions`)として受理するので、GNU モードは clang がそれを読む所で `__attribute__` と同じく落とし(綴りを
`systemHeaderExtensions` に記録、ファイルスコープの宣言では名前を `attributes` に持つ: `gnu::unused` は `unused`、`_Noreturn` は
`noreturn`。`[[noreturn]]` の関数は noreturn)、グラフは属性を書かないときと同じ(全ノードの比較 `--all-nodes` も一致。
`c_cases/f05_c23_attributes.c`)。厳密モード(clang -pedantic-errors)は最初の `[[` で「[[]] attributes are a C23 extension」
(`__extension__` の下・システムヘッダは黙る)。置ける所と clang のエラー(各形を clang と比べた。`c_pedantic/a6_c23attr_*.c`
80 本):

| 所 | 扱い |
|---|---|
| 宣言・文の始まり、宣言子の名前の後、列挙子の後、`struct` `union` `enum` の後、引数の始まり | 受理して落とす |
| 宣言指定子の後で宣言子の前、`*` の後、宣言子の `]` `)` の後(型への属性) | clang が知る型でない属性(`maybe_unused`・`gnu::aligned` など)は「'X' attribute cannot be applied to types」(属性の位置。`gnu::` 付きは scope の位置)、知らない属性と型の属性(`vector_size` など)は受理 |
| 宣言指定子の途中(`static [[x]] int`) | 「an attribute list cannot appear here」(`[[`) |
| `[[x]] struct S {…};`(宣言子の無いタグの宣言) | 「misplaced attributes; expected attributes here」(キーワードの直後) |
| `[[x]] _Static_assert(…)` / 式の中など | 「an attribute list cannot appear here」(`[[`)。`_Static_assert(…) [[x]]` は「expected ';' after '_Static_assert'」(前の字句の後ろ) |
| 文の前の宣言の属性(`maybe_unused` `deprecated` `nodiscard` `noreturn` …) | 「'X' attribute cannot be applied to a statement」(ラベルの前は可) |
| `[[fallthrough]]`(`gnu::` `clang::` も) | 空文の前だけ(他は「only allowed on empty statements」)、`switch` の外は「fallthrough annotation is outside switch statement」(名前、読んだとき)。宣言には「cannot be applied to a declaration」。置き場所は下の CFG の判定 |
| 引数 | `maybe_unused` `fallthrough` `noreturn` `_Noreturn` に引数があれば「cannot have an argument list」(`(`)、`deprecated` `nodiscard` の引数が文字列でなければ「expected string literal as argument」 |
| `[[noreturn]]` の宣言子に引数の並びが無い | 「'noreturn' attribute only applies to functions」 |

`__has_c_attribute` の値は GNU モードが GCC 11(ターゲット設定、`fallthrough` は 201904)、厳密モードが clang(下の R9: `201910L`、
`maybe_unused` 202106L、`gnu::x` は 1、`clang::fallthrough` は 0)。

`[[fallthrough]];` の置き場所は clang の DiagnoseSwitchLabelsFallthrough(AnalysisBasedWarnings、関数の本体の終わり)と同じく
CFG で判定する(`_Flow.check_fallthroughs`): 空文は印 `fallthrough`(`[[` の位置)を持ち、cfg のノードは作らず、流れが次に入る
ノードを捕まえる。到達できる注記は、その次が case / default の `Sel` でなければならない(注記の後に同じ基本ブロックの文が
あれば不可、続けて 2 つ書けば前のものは不可、普通のラベルを挟むと不可、ループ本体の終わりは条件へ、`else` の前は `if` の後へ、
内側の `switch` の終わりは外側の次の case へ)。到達できない注記は、その基本ブロック(後ろの一直線の文を含み、`if` やループで
終わるならその後続)が case のブロックへ入れば可(どこにあってもよい)。不可のものがあれば、最初のものの `[[` で「fallthrough
annotation does not directly precede switch label」(関数の組み立ての終わり: 後ろの関数の構文エラーより先、前の構文エラーより後)。
clang と 38 形で一致(`c_pedantic/a6_fallthrough_*.c`)。

**R9 厳密モードの定義済みマクロは clang のもの**(`cpp/clang_predefined.py`、`tools/conformance/gen_c_clang_predefined.py` が
clang 18.1.8 から作る。`--check` で再生成と比べる): ターゲットの三つ組(組込みターゲットは `profile.json` の `clang_target`、
GCC の x86-64 GNU/Linux の設定は `x86_64-linux-gnu`。表の無いターゲットは従来どおり設定のマクロ)ごとに、`clang -dM -E` の
マクロ(c17 と、版ごとの差分)と、clang だけの組込みマクロ `__FILE_NAME__`(推定のファイル名の最後の区切りの後)・
`__has_feature` `__has_extension`(-pedantic-errors では `__has_feature` と同じ)・`__has_warning("-W…")`・
`__has_declspec_attribute`・`__has_constexpr_builtin`・`__is_identifier`・`__is_target_arch/vendor/os/environment`
(OS と環境は llvm::Triple の前方一致の規則、ベンダーは三つ組の綴りそのもの、構成は ARM の版の規則: `clang_predefined_rules.py`、§12.22.18)・`__is_target_variant_*`・`__building_module`
(どちらも 0)、`__has_attribute` `__has_c_attribute` `__has_builtin` の clang の答え(候補の名前を
clang 自身に聞いた 0 でない値。候補の集め方は 2026-12-23 に直した: 下)。`__has_cpp_attribute` は C では定義しない。`__has_attribute(gnu::x)` は C17 では
「missing ')'」(最初の `:`)、`__has_attribute` `__has_c_attribute` `__has_declspec_attribute` の被演算子はマクロ展開する
(clang の ExpandArgs。`__has_feature` `__has_builtin` などはしない)、2 以上の値は `201910L` `20230206L`(`__has_attribute(external_source_symbol)`)と `L` を付けて綴る。
**候補の集め方**(2026-12-23): LLVM のタグ `llvmorg-18.1.8` の定義(`Builtins*.def` `Attr.td` `TokenKinds.def` `Features.def` `TransformTypeTraits.def` `Diagnostic*.td` と
`PPMacroExpansion.cpp`。生成器が取りに行き、SHA-256 で確かめる。リポジトリには入れない)の識別子 28,791、いまの表の名前 6,087(作り直す前)、clang の実行ファイルの識別子の形の文字列 581,452(Linux 版。Windows 版は 285,865)、
ターゲット設定と Orion の組込みの表の名前 13,837 の和、591,322 個。`-W` の名前は同じく 119,489 個(大文字と `#` を含む名前も入れるように直した: §12.22.18)。値はどの候補も clang に聞く。以前は実行ファイルの文字列だけに頼っていて、公式の Windows 版 clang.exe では、
別の文字列の末尾と同じ文字列がまとめられ(`acosf` は `__builtin_acosf` の末尾としてしか無い)、`__has_builtin(acosf)` などが 0 になっていた(§12.22.15)。
`stdc-predef.h`: clang 18 のドライバは Linux でも読まない(`clang -###` で確かめた)ので、厳密モードはそのマクロを残さない
(ファイルは GCC と同じく読み、グラフ(File ノード)は GNU モードと同じ)。比べ方: 空のファイルの Orion の厳密モードの
マクロ表と `clang --target=x86_64-linux-gnu -std=c17 -pedantic-errors -dM -E` が両方向に一致(名前と本体)、組込みマクロの
値も clang の `-E` と一致(`tests/graph/test_c_audit6_pp.py`、`c_pedantic/a6_clang_macros_*.c`)。

**H6 GNU モードの正解役**(`c_gnu_pp_oracle`): GCC の選んだ群の写しを clang に解析させるのは、clang がその写しを GCC と同じ
字句列に前処理するときだけ(clang だけが定義する `__FILE_NAME__` などが展開されるとき、GCC の出力を cpp-output として解析
する)。cpp-output でも clang は組込みマクロを展開するので、clang だけのマクロ(clang と GNU cpp の `-dM` の差と組込み)は
先頭で `#undef` する。

**st11 `#elifdef` / `#elifndef`**: 厳密モードは clang -pedantic-errors の「use of a '#elifdef' directive is a C23 extension」を
指令の名前で(読む群でも読み飛ばす群でも、入れ子の中でも)。GNU モードは GCC 11 のまま(読む群では不正な指令、読み飛ばす群
では無視)。

**R24 行の途中の余計な文字**: `\` `` ` `` `@` 制御文字など ASCII の、字句にならない文字は、clang と同じく 1 字の字句
(`UNKNOWN`、clang の tok::unknown / tok::at)にしてパーサに渡す(`int a = 1 \ + 2;` は `1` の後ろで「expected ';'」)。
寛容モード(§13)は従来どおり字句のエラー。あわせて、文の始まり(`{` の後、文・ラベルの後、`if` などの本体)で止まった
ときは空文の `;` を「expected ';'」としない(clang は式文を読もうとして、その字句で「expected expression」)。厳密モードの
「backslash-newline at end of file」(GCC の pedwarn)は clang -pedantic-errors では受理なので出さない。

**R25 `#pragma GCC error`**: 両方の前処理系が拒否するので clang の位置 = `error` の字句(`_Pragma` からは `_Pragma` の位置)。
同じ理由で、マクロの引数が多すぎるときは最初の余分な引数の最初の字句(空なら前のカンマ)、`#if` の `foo(1)`(関数形式
マクロでない名前と `(`)は名前の位置(clang の「function-like macro 'foo' is not defined」。GNU モードで clang が知る
`__has_feature` などのときは GCC だけが拒否するので GCC の位置)。

**R26 マクロ引数の中の指令**: 厳密モードは指令の名前(null 指令は行の終わり)。

**R28 暗黙の関数宣言の有効範囲**: clang の ImplicitlyDefineFunction と同じく、最も内側の**複文**(ブロック、文式。`if` `while`
の波かっこの無い本体・`for` の見出し・`switch` の条件の範囲ではない: isCompoundStmtScope)に入り、その中のブロックからも
見える。見えない所で呼ぶたびに新しい暗黙の宣言(`implicit_at` に clang の警告の位置)。

**R29 文式の畳み込み**(`c_constant.Evaluator.statement_expression`): clang の VisitStmtExpr / EvaluateStmt(EM_IgnoreSideEffects)
と同じく文を順に評価する。畳めない式文は副作用として飛ばし、自動変数の宣言は初期化子が畳めること(`static` の宣言は
失敗、`typedef`・タグ・`_Static_assert`・`extern` は可)、`if` とループと `switch` は条件が畳めるときに実行(1 万歩で打ち切り)、
`return` `goto` asm は失敗、最後の文は式でなければならない。自動変数を読めるのは const で volatile でないときだけ(C では
他は定数でない)。式文が文式の中で宣言した const でないオブジェクトを名前で使う(読む・書く)と、副作用でなく失敗。`switch` は
clang の EvaluateSwitch と同じく、本体の文の中(入れ子の `if` の両側、ループの本体、ブロック、ラベル。式と内側の `switch` は除く)
の case / default を探し(範囲 `a ... b` も)、そこから実行する(ループの中の case から入ったときは最初の周回だけ条件を飛ばす)。名前は組み立てた後のブロックの有効範囲(`CGraphBuilder.saved_scopes`)で引くので、`if` `while` `do` `for` の
条件は条件の部分木を組み立てた後に判定する。clang の DumpCFG と 113 形で一致(`tests/graph/test_c_audit6_pp.py` に代表)。

**R30 noreturn はモードしだい**: 寛容モード(`LENIENT_FLAGS` の `-ffreestanding`)では `exit` `abort` `_Exit` `longjmp` はライブラリの
組込みでないので、宣言があってもなくても戻る(属性・`_Noreturn` があれば noreturn)。GNU・厳密モード(hosted)では宣言された
`void exit(int);` もライブラリの組込みとして noreturn(宣言の無い呼び出しはどちらのモードもエラー)。`__builtin_*` はいつも。

**R31 属性で始まる宣言**: GNU 属性(落とした `__attribute__`)で始まる宣言・関数定義はその最初の属性から始まる(clang の
Decl::getBeginLoc)。関数定義の `Func` の行・`Entry` はその行(`c_cases/f04_attribute_line_before_definition.c`)。

**R33 build_project の選択肢**: `build_project` / `collect_units` は `gnu_extensions`(False も)・`lenient`・`tolerant` を
真偽値のまま全部の単位へ、`system_include_dirs` `undefines` `forced_includes` `quote_dirs` `after_dirs` `imacros` は各単位の
compile_commands の旗に足し、`standard` は無い単位にだけ。知らない名前は TypeError。キャッシュの鍵は §12.10 のとおり
`gnu_extensions=False` を含む(厳密と GNU、寛容の組合せごとに別のエントリ)。CLI(`graph` `list` `analyze`)は `_c_cli_options` で
同じ名前を渡す(CLI に厳密モード = `gnu_extensions=False` の旗は無い)。

壊し方(`check_c_mutations.py`): `c23-attributes-rejected`、`c23-attributes-unchecked`、`strict-gcc-macros`、
`gnu-oracle-clang-macros`、`elifdef-unreported`、`kr-undeclared-first-first`、`stray-character-lexical`、`pragma-error-gcc-place`、
`embedded-directive-at-hash`、`order-by-place`、`macro-args-gcc-place`、`implicit-per-block`、`stmt-expr-unfolded`、
`lenient-library-noreturn`、`attribute-line-ignored`、`project-drops-false`、`fallthrough-unchecked`、`switch-case-not-hunted`。
ケース: `tests/conformance/c_pedantic/a6_*.c`(この作業の分 201 本)、
`c_cases/f04`・`f05`、`tests/graph/test_c_audit6_pp.py`。

### 12.20 監査 audit7 を受けた変更(2026-12-11)

独立監査 7 回目(164 ファイル、根本原因 10 系統 R1〜R10。正解役は §12.18 と同じ)。出力(列挙子・case・`_Static_assert` の値、
暫定定義の配列の `array_lengths` と `decls` の型、`vector_size` / `mode` の型の配置)が変わるので `GRAPH_SCHEMA_VERSION`
12 → 13(古いキャッシュは作り直す、§12.10)。

#### 12.20.1 定数の評価(R1〜R3、R5、R6)

規則は §12.15 の「整数定数式の判定と畳み込み」「アドレスの畳み込み」「組込み関数の値」「複合リテラルの型」「`vector_size` と
`mode`」「暫定定義の配列」。

- **R1 アドレスの差・比較**(ce15、ce17): `&arr[5] - &arr[1]`、`&arr[3] > &arr[1]`、`(char *)&gs.a[2] - (char *)&gs` は ICE でなく
  畳める: GNU モードは受理、厳密モードは式の先頭で「folding it to a constant is a GNU extension」(以前は NotICE の識別子の位置で
  「not an integer constant expression」)。同じ方法で clang と比べた形: 違う物の差(演算子の位置)・関係比較(式の先頭)、
  整数へのキャスト(`(long)&g`)とその差・比較・狭い整数へのキャスト、文字列リテラル 2 つ、別の型のポインタを通した読み出し、
  範囲外の関係比較、終端の 1 つ先と別の物の先頭、weak、不完全な配列、const の物・複合リテラル・文式・コンマ・浮動小数点の
  比較とキャストの畳み込み、ローカルのアドレスの差、2 次元の const 配列、`_Static_assert` の浮動小数点・ポインタの条件、
  `__builtin_choose_expr` / `_Generic` / 括弧の中の読み出しの位置。
- **R2 複合リテラル**(fr10、ce18、ce19): 要素数を書かない配列の大きさ、`__typeof__((int[]){1, 2})` の `sizeof`(以前は VLA と
  みなして拒否)。比べる道具の修正: `check_c_cases` の「clang が落とした初期化子」の比較は、`typeof(式)` の被演算子の中の
  初期化子の並びをどちらの側でも数えない(clang の JSON は typeof の式を書かず、型だけを書くので、どちらの形にも無い)。
- **R3 組込み関数**(ce19〜ce23、cf18): §12.15 の一覧。整数定数式の判定は CheckEvalInICE(`__builtin_popcount(k)` は const の `k`
  でも ICE、`__builtin_abs(-3)` は定数でない)。値は列挙子・case(重複の検出)・ビット幅・`_Static_assert`・ファイルスコープの
  配列の要素数(負の要素数のエラー)・CFG の刈り込み(`if (__builtin_popcount(0))`)に効く。
- **R5 `vector_size` / `mode`**(ly05): x86-64 と ARM(`ORION_CLANG_TARGET=arm-linux-musleabi` と `builtin:arm`)で clang と比べた。
- **R6 暫定定義**(ty26)。
- **前からの差で直したもの**: 波括弧の中の幅の広い文字列で初期化する配列の要素数(`int w[] = { L"ab" }` は 3。以前は 1)。
  プロトタイプの引数の配列の負の要素数(`void g(int (*p)[-1]);`、clang の位置)。
- **浮動小数点・複素数**(監査役の追加の指示): §12.15 の「浮動小数点の畳み込み」「複素数」。生成した 660 個の列挙子
  (float / double / long double の混ざった四則・比較・分類、float だけの連鎖、複素数の四則と分類)を x86-64・ARM・AArch64
  (`ORION_CLANG_TARGET=aarch64-linux-gnu`、clang `--target=aarch64-linux-gnu`)の clang と比べて全部一致。
- **厳密モードのエラーの順序**(監査役の追加の指示): 構文解析が出す pedantic のエラー(`require_gnu` の GNU 拡張、字句の
  拡張 `$`・2 進数・虚数の定数、`[[...]]` 属性、プロトタイプの無い宣言)は clang では警告がエラーになっただけで、解析は
  続く。その前に終わった構文の Sema のエラーが先(`enum { A = sizeof((char[]){ { "x" } }), B = sizeof((int[]){ }) };` は
  A の 1:31)。`pipeline.pedantic_error` が CParseError に `pedantic` の印を付け、`source_map._semantic_error_before` が
  拡張を集めるだけにした解析(`_collect_pedantic`)で全文を読み、拡張の位置より前に終わった構文のエラーを探す。同じ宣言の中の
  列挙子・初期化子・指示子・メンバ・引数の組合せで clang と比べた。

監査 7 の比較(`C:/tmp/orion-c-audit7` の道具の写しで、この作業の 12 ファイル ce15 ce17 ce18 ce19 ce20 ce21 ce22 ce23 cf18
fr10 ly05 ty26): `files 12 agree 12 disagree 0`。

壊し方(`check_c_mutations.py`): `address-fold-off`、`builtins-unevaluated`、`builtin-calls-ice`、`literal-length-unknown`、
`vector-mode-ignored`、`tentative-arrays-incomplete`、`float-formats-as-double`、`complex-division-naive`、`ub-ignored-in-ice`、
`pedantic-before-sema`、`prototype-bounds-unbuilt`、`nested-parameter-bounds-skipped`、`kr-names-visible`、`typedef-vla-ignored`、`oracle-expanded-columns`、`minimum-before-promotion`。ケース: `tests/conformance/c_pedantic/a7_*.c`(495 本、clang と受理・最初の
エラーの位置を比べる)、`c_cases/a7_*.c`(39 本、定数の値を libclang と比べる)、`tests/graph/test_c_audit7_constants.py`。

- **宣言子の中の式の検査**(監査役の追加の指示): プロトタイプの引数・関数へのポインタの引数・関数宣言の返す型・typedef・
  キャスト・`sizeof` / `_Alignof` / `_Generic` / 複合リテラル / `va_arg` の型名・K&R の宣言の要素数の式を、clang と同じく
  いつも組み立てて検査する(上の「プロトタイプの引数に配列の要素数があるとき」)。式の中の検査(厳密モードの pedantic を
  含む)は要素数の型の検査(「size of array has non-integer type」)より先(`size_expression_pedantic`)。タグはプロトタイプの
  スコープ(`function_ft` と `parameter_bounds` が scope を積む)。可変長配列の typedef を使う `static` / `extern` の変数・メンバ
  (`typedef int T[n]; static T x;`)は宣言の要素数と同じく検査し、typedef から来る可変長配列は畳まない(clang の
  TryToFixInvalidVariablyModifiedType は宣言子に書かれた VariableArrayType だけを直す)。可変長の型を返す関数の宣言は
  「function declaration cannot have variably modified type」(名前)、`_Generic` の関連の可変長の型は「type 'T' in generic
  association is a variably modified type」(型名の先頭)。K&R の識別子の並びの名前は、その宣言までは見えない
  (`int f(a, n) int a[n]; int n;` の `a[n]` は「use of undeclared identifier 'n'」、外の `n` があればそれ)。暗黙の int
  (「type specifier missing」)は宣言子を読み終えたところで処理する(宣言子の中の引数の検査のエラーが先)。`(void)0` は
  要素数 0 ではない(構文解析の「zero size array」の判定)。`typeof(int[-1]);` のように何も宣言しない typeof の型名も要素数を
  検査する。宣言子の位置(14 種)× 要素数の式(12 種)の組合せと、typedef・`_Generic`・複合リテラル・`va_arg`・`_Alignof` の
  位置を加えた 252 本を clang と比べて一致、受理されるものは名前と参照・全ノードの比較も一致。
- 検証役の道具の修正: `c_node_map` の全ノードの比較は、ブロックスコープの関数宣言の decl 辺の `decl_children` も読み、
  `__builtin_va_arg(ap, T)` の型名の式は libclang の子の並び(型名の式が先、`ap` が最後)で取る(以前は `ap` を型名の式と
  みなしていた: 型名に要素数があると差になった)。
- `GRAPH_SCHEMA_VERSION` 13 → 14(プロトタイプ・宣言子の中の要素数のノード、`decl_children`)。
- 検証役の道具の修正(監査役の裁定): GNU モードの正解役(`c_gnu_pp_oracle.gnu_verdict`)は、GCC と clang の前処理の字句が
  違うとき clang に GCC の出力を読ませる。その位置の桁は GCC が展開した行の文字で数えたもので、元のファイルの桁ではない
  (`#include <stdarg.h>` の `va_arg(ap, int(*)[-1])` の `-1` は 2:63、元のファイルでは 2:75)。受理と最初のエラーは
  GCC の出力の clang のまま、clang が元のファイルで同じ行に同じメッセージのエラーを出すときは、その位置(マクロの引数は
  書かれた所、展開はマクロの名前: ほかのファイルと同じ数え方)を使う(`original_place`)。それ以外は GCC の出力の位置の
  まま。ケース `c_pedantic/a7_va_arg_macro_argument.c`、壊し方 `oracle-expanded-columns`。

#### 12.20.2 担当 F の項目

監査 7 回目の差のうち、担当 F(noreturn・固定の基底型・引数の
型・入れ子の関数定義・UCN の連結・暗黙の宣言の衝突・前処理の既知の差・意味検査の残り・検証ツールのメモリ)の分。定数
(R1・R2・R3・R5・R6)は担当 E の節。

- **R4 noreturn は呼び先の関数型から**(§6.2): 全型の関数型が clang の noreturn の印を持つ(`("f", 戻り値, 引数, 可変, knr,
  True)`)。GNU の `noreturn` 属性は clang の SemaType と同じく宣言子の名前に最も近い関数の部分へ、無ければ指定子の型をポインタ
  越しに関数型まで下りて付く(`__attribute__` はどこに書いても、`[[gnu::noreturn]]` は宣言の先頭と名前の直後だけ。宣言子の
  部分の `[[gnu::x]]` は clang と同じく無視して受理)。条件演算子の合成型は両方が noreturn のときだけ、再宣言の合成はどちらか
  なら noreturn。呼び出しは呼び先の式の型が noreturn の関数へのポインタか、`getReferencedDeclOfCallee` の先の関数がその時点で
  noreturn なら Exit へ。`[[noreturn]]` / `[[_Noreturn]]` を関数でないもの(typedef・メンバ・引数・変数)に書くのは「'noreturn'
  attribute only applies to functions」(属性の名前の位置。typedef された関数型の宣言 `[[noreturn]] fn_t f;` は関数)。
  noreturn の関数ポインタを普通の関数で初期化するのは `IsFunctionConversion` の incompatible-function-pointer-types。型の綴りは
  `void (*)(void) __attribute__((noreturn))`。
- **R7 固定の基底型を持つ列挙型** `enum E : T { … }` / `enum E : T;`(clang の拡張): 字句の流れで `enum` `enum タグ` の後の
  `:` を `ENUM_COLON` にする(構造体のメンバではその後ろが宣言指定子のときだけ — clang の isEnumBase、`_Generic` の連想の `:`
  はそのまま)。文法は `enum_base : builtin_specs | named_specs`(`%prec ENUM_BASE` で指定子を最後まで取り、`{` は本体。
  LALR の衝突 0)。厳密モードは `:` の位置で「enumeration types with a fixed underlying type are a Clang extension」(基底の型の
  エラーの後)。名前の無いものは本体が要る(「unnamed enumeration must be a definition」、続くトークン)、名前のあるものは `;` か
  本体が続かなければ DefaultError の -Welaborated-enum-base(`:` の位置)。整数でない基底(「non-integral type 'T' is an invalid
  underlying type」、`_Atomic(T)` は T の位置)、異なる基底での再宣言・固定と非固定の再宣言(タグの位置)、表せない列挙子の値
  (明示: 「enumerator value is not representable in the underlying type 'T'」、前の値 + 1: 「enumerator value N is not
  representable …」、列挙子の位置)は clang と同じ。列挙型と列挙定数の型・大きさ・整列・整数昇格・変換・ビットフィールドの幅は
  基底の型(`Type.fixed_type`)。固定のものは `enum E : int;` だけで完全な型。非固定の列挙型で int に収まらない値の定数は
  clang と同じく列挙型の整数型(`sizeof(X)` が 8 など)。
- **メンバ宣言の宣言子なし**: `struct S { enum F { A }; int x; }`・`struct T;`・`int;` は clang と同じく受理(厳密モードは
  ext_no_declarators「declaration does not declare anything」、指定子の位置)。名前のあるメンバが 1 つも無い構造体・共用体は
  「struct without named members is a GNU extension」(厳密モード、キーワードの位置、メンバの検査の後)。
- **R8 引数の型**(§12.8.1): 引数の宣言子を clang の ActOnParamDeclarator と同じ順(書かれた順、引数の中の関数宣言子の引数を
  先に、型の後に「redefinition of parameter」)で調べ、不完全な要素型の配列は `[` の位置。関数定義の不完全な型の引数は
  「variable has incomplete type」。前方宣言だけの列挙型は不完全。
- **R9 入れ子の関数定義**: ブロックの中の宣言の最初の宣言子が関数で `{` が続けば `{` の位置で「function definition is not
  allowed here」(`for` の宣言も。`int x, g(void) {` は「expected ';'」)。定義でない宣言の識別子の並び(`int g(a);`)は最初の
  識別子の位置で「a parameter list without types is only allowed in a function definition」、ブロックの中では宣言子の後の構文
  エラーより先。
- **R10 UCN の連結**(厳密モード): `caf ## \u00e9` は clang が生の字句として読み直すので UCN が展開されず、綴りのままの別の
  識別子(`RAW_UCN`、マクロにもならない)。前処理系が印を付け、C の字句解析がその位置の識別子の UCN を展開しない。
  同名のマクロ(UCN・UTF-8・`\U` のどれで定義しても)・関数形式マクロ・`#if` の値・マクロから出た `defined(a##b)`・
  `#undef` の後・引数・`#` の文字列化・綴りの違う 2 つの連結を clang と比べて同じ(`c_pedantic/a7_ucn_forms_*.c`、
  前処理の結果も clang `-E` と同じ枝とトークン)。`#ifdef` / `#undef` の名前は展開されないので連結した識別子は書けない。GNU モードは
  GCC と同じく同じ識別子。`c_gnu_pp_oracle.same_preprocessing` はこの識別子(clang の `-E` の出力で、その行の元のソースに
  書かれていない UCN の識別子)を見つけて clang 自身には解析させず、識別子の UCN を文字で書いた写し(桁は元へ戻す)で判定する
  (監査の H6)。`##` で作られたトークン(引数からも)のエラーは、clang と同じく連結したマクロの呼び出しの位置。
- **K1 暗黙の宣言の衝突**(寛容な段): §12.8.1。
- **宣言されていない識別子の報告の順**: clang の遅延した綴りの訂正と同じく、その完全式の途中の構文エラーの後(§12.8.1)。
- **§3 の前処理の既知の差 3 件**(C90 の `//`、生文字列、`#pragma once`)と **§12.8.1 の残り**(asm の型の検査と破壊リスト、
  `goto *p`、VLA へのポインタの範囲)を直した。
- **検証ツールのメモリ**: `check_c_macro_origin.py --all-nodes --cases`(`--jobs 1`)の 1 プロセスの最大の作業セットは
  8.07 GB → 0.19 GB。原因は clang の JSON の字下げ(深さ 1 段ごとに 2 文字で、深い式は深さの 2 乗の大きさ。
  `c_cases/k12_deep_sum.c` 1 本で 8.04 GB、`k13_deep_elif.c` で 7.04 GB)。`c_clang_oracle.stream_top_level` が最上位の宣言の
  最初の 4 行より後の行の字下げを落とす(JSON では意味が無い)。
- `GRAPH_SCHEMA_VERSION` は 14 → 15(担当 E の 21c2cad の後: noreturn の辺、`Type.fixed_type`)。

ケース: `tests/conformance/c_pedantic/a7_*.c`(担当 F の分 332 本、両モード)、`c_pp_cases/std/c90_skip.c`・`raw_splice.c`・
`raw_newline.c`、`tests/graph/test_c_audit7.py`。壊し方(`check_c_mutations.py`): `noreturn-type-ignored`、
`noreturn-distribution-outermost`、`fixed-enum-base-ignored`、`param-shapes-unchecked`、`nested-definition-unreported`、
`ucn-paste-expanded`、`implicit-not-previous`、`typo-immediate`、`asm-lvalue-unchecked`、`pragma-once-by-path`。

### 12.21 監査 audit8 を受けた変更(2026-12-11)

独立監査 8 回目(105 ファイル、根本原因 R1〜R24。正解役は §12.18 と同じ、ARM / AArch64 は clang `--target=arm-linux-musleabi` /
`aarch64-linux-gnu`)。担当 G・H・I が分けて直した。

#### 12.21.1 担当 G の項目(リテラル・定数の値・ターゲットの ABI)

R1〜R6、R8、R9、R19、R22(b)(c) と、監査役が数えなかった「AArch64 の char の符号」(ce19 の F8・F254: AArch64 のターゲット設定が
無かった)、監査役の A6・A8 の確かめ。出力(列挙子・case・`_Static_assert` の値、`array_lengths`、Num の `value`)が変わるので
`GRAPH_SCHEMA_VERSION` 17 → 18(担当 I の 16、担当 H の 17 の後)。

- **組込みターゲット `builtin:aarch64`**(§3.1 の表): musl 1.2.5 の `ARCH=aarch64` のヘッダと `clang --target=aarch64-linux-musl`
  の定義済みマクロ(x86_64・arm と同じ作り方。`make_builtin_targets.py` の `TARGETS` に追加、`--only` で 1 つだけ作れる。
  作り直した x86_64 と arm はバイト単位で同じ)。LP64、素の `char` と `wchar_t` は符号なし、`long double` は IEEE binary128
  (16 / 16)、`__builtin_va_list` は 32 / 8。厳密モードの clang の表(`clang_predefined.py`)にも `aarch64-linux-musl` を
  加えた(`gen_c_clang_predefined.py`)。`aarch64-linux-gnu` と `-musl` の clang のマクロの差は `__NO_MATH_ERRNO__` だけ。
  AArch64 の Orion は `ORION_C_TARGET=builtin:aarch64` か `ORION_CLANG_TARGET=aarch64-linux-gnu` のどちらか 1 つで足りる
  (§3 の「ターゲットの設定は 1 つで足りる」。以前は 2 つとも要り、片方だけでは x86 の ABI の値になっていた)。
- **R1 範囲を超える 16 進の浮動小数点定数**: Num ノードの `value`(近似の double)で `float.fromhex` の OverflowError が
  そのまま異常終了になっていた。10 進と同じく無限大にする(`0x1p1024`、`0x1.fffffffffffffffep16383L`、`0x1p16000Q`)。定数の
  評価(`c_float.literal`)はもとから型の形式へ正しく丸めている。
- **R2 `q` / `Q` 接尾辞**: `__float128`(IEEE binary128)の定数。clang は**どのターゲットでも** `1.0q` を __float128 にする
  (`sizeof(1.0q)` 16、`_Alignof` 16。ARM・AArch64 で型名 `__float128` が使えなくても)。`Evaluator.floating_literal` が
  binary128 で丸め、式の型(`c_types` と `c_constant.type_of`)は `__float128`。値・`__builtin_classify_type`(8)・CFG の
  刈り込み(`if (1.0Q < 0)`)が clang と一致し、厳密モードは「folding it to a constant is a GNU extension」(式の先頭)。
- **R3 整数リテラルの型(C17 6.4.4.1)**: 候補の列を型の**名前**で持つ(`Evaluator.integer_literal` → (Int, 名前))。
  以前は幅から名前を付け直していたので、`1LL` が LP64 で `long`、ILP32 では幅 64 の名前 `long`(4 バイト)になっていた。
  候補は int・long・long long(接尾辞の `l` の数から)で、10 進は符号つきだけ、8 / 16 / 2 進と `u` は符号なしも。どの符号つきの
  型にも入らない 10 進は unsigned long long(clang の「interpreting as unsigned」)。幅はターゲットの `type_layout`。
  演算の結果の型の名前も幅からターゲットの最も低い順位の型(`Evaluator.int_name`)。`size_t` と `ptrdiff_t` は int が
  ポインタと同じ幅なら unsigned int / int(ILP32)、そうでなければ unsigned long / long(`sizeof`、`__builtin_offsetof`、
  ポインタの差の型。以前は常に unsigned long / long)。
- **R4 文字列リテラル**: 連結の型は幅の広い・Unicode の接頭辞のどれか(C17 6.4.5p5、`string_prefix`: `"a" U"bc"` は U の
  リテラル、16 バイト)。各片の文字と UCN を**リテラル全体の**符号化で単位にする(`_string_code_units`: 接頭辞無し・u8 は
  UTF-8、u は UTF-16 でサロゲート対、U・L は UTF-32。8 進・16 進の逃避は値の 1 単位)。`sizeof(u"\U0001F600")` 6、
  `sizeof("\U0001F600")` 5、`sizeof(u"\xffff\U00010000")` 8。完全な型(`c_types`)の文字列の型は長さつき(`'char[3]'`)。
- **R5 基底型が `_Bool` の列挙型**: clang の値は `_Bool` への変換ではなく、幅 1 ビットの符号なし整数への変換
  (ASTContext::getIntWidth。キャストは IntegralCast / FloatingToIntegral): `(enum B)5` は 1、`(enum B)2` は 0、`(enum B)256` は 0、
  `(enum B)0.5` は 0、`(enum B)2.0` は 1(飽和)。`Evaluator.enum_int` が (1, 符号なし) を返す。clang の JSON の
  ConstantExpr の値で 13 通り確かめた。
- **R6 `__float128` の型**: 完全な型(`_canonical_words`)が `__float128` と `_Float128`(GCC のヘッダの名前と、x86-64 の
  `mode(TF)` が作る型)を同じ `__float128` にし、浮動小数点の順位は long double の上(clang の FloatingRank: `q + ld` は
  `__float128`)。`_Generic` の関連・算術の変換・条件演算子が clang と一致。
- **ターゲットに無い型**(R22 の確かめで見つけた差): clang は `__float128` を x86-64 以外(ARM・AArch64)で、`__int128` を
  32 ビット ARM で「__float128 / __int128 is not supported on this target」とする(型指定子の位置、Sema の
  ConvertDeclSpecToType)。構文解析が型指定子の位置を `positions[("type_keyword", id(指定子の並び))]` に残し、組立器の
  `check_target_type`(`specs` から)が報告する。32 ビット ARM では `__int128_t` / `__uint128_t` も宣言されない
  (`system_headers`: 「unknown type name」)。
- **R8 式の中の Sema のエラーと整数定数式の判定の順**: clang は式を組み立てながら検査し(`--0.0` は「expression is not
  assignable」)、その後で VerifyIntegerConstantExpression をする。列挙子の値・case(範囲の両端も)・ビットフィールドの幅
  (名前の有無とも)の検査(ICE、表せる値、範囲、幅)を `hold` で取っておき、式を組み立てた後で `release` が報告する。
  構文エラーより前の部分を集める段(`collected_semantic`)は担当 H の変更(§12.21.2 R20)で検査の順に並べるので、取っておいた
  エラーは式の中のエラーの後に来る。
- **R9 `__real__` / `__imag__` の型**: 複素数なら要素の型、それ以外は被演算子の型そのもの(格上げしない: `__imag__ (char)1`
  は char、`__imag__ (7)` は int。Sema::CheckRealImagOperand)。GNU の整数の複素数(`(_Complex int)…`、`5i`、`7 + 5i`)も
  評価器の型から要素の整数型を取る。分類の組込み関数の「floating point classification requires argument of floating point
  type (passed in 'int')」が clang と同じ位置で出る。虚数の定数の型は `_Complex` + 接尾辞を除いた定数の型(16 進も)。
- **R19 可変長配列の配列**: 要素の型が可変長配列なら、外側の配列も定数の要素数でも VariableArrayType(clang の
  BuildArrayType)。`int b[3][m]` の `array_lengths` は `['?', '?']`、可変長配列の typedef の配列(`row r3[3]`)は `['?']`、
  可変長配列へのポインタの配列(`int (*q[3])[m]`)は `[3]` のまま。`[]` は不完全のまま。
- **R22(b) ARM・AArch64 の型**: `wchar_t` は `profile.json` の `types.wchar_signed`(ARM・AArch64 は unsigned int):
  `L'a'` の型、`L"x"` の要素、`L'\xffffffff'` の値 4294967295、厳密モードの列挙子の範囲のエラー(ce09)。素の `char` は
  `types.char_signed`(`builtin:aarch64` で AArch64 の F8・F254 が一致)。大きさと整列は `type_layout`。
- **R22(c) `__atomic_always_lock_free` / `__atomic_is_lock_free`**: インラインの最大幅(clang の MaxAtomicInlineWidth)を
  ターゲットの定義済みマクロから求める(`target.max_atomic_inline`: `__GCC_ATOMIC_<型>_LOCK_FREE` が 2 の型の最大の大きさ、
  `__GCC_HAVE_SYNC_COMPARE_AND_SWAP_16` があれば 16)。x86-64 は 8、AArch64 は 16、`arm-linux-musleabi`(ARMv4T)は 0 で、
  ARM では `__atomic_always_lock_free(1, 0)` も 0、`__atomic_is_lock_free(4, 0)` は定数でない。マクロの無い設定は 8。
- **配列・関数の被演算子の型の綴り**(ce11 の ARM で見つけた差): 代入の型のエラーは clang と同じく減衰の前の型で綴る
  (`'int[4]'`、`'void (void)'`。以前は `'int *'`)。配列の型の綴りは `int[4]`(以前は `int [4]`)、`int (*)[4]` はそのまま。
- **A6(ty24 のポインタの `_Static_assert`)**: Orion の値 1 が正しい。clang は `_Static_assert("x", "")` を受理し、
  `_Static_assert(!"x", "")` と `_Static_assert("x" == 0, "")` は「static assertion failed」(GNU)。libclang の評価は
  ポインタの条件を評価しない(値 None)ので、ハーネスの限界。
- **A8(ce10 の BT)**: Orion の値 1 が正しい。clang の JSON の `X = BT` の ConstantExpr は `true`、`_Static_assert(BT == 1, "")` は
  通り、`_Static_assert(BT == -1, "")` は「expression evaluates to 'true == -1'」で失敗する。libclang の
  `clang_getEnumConstantDeclValue` が 1 ビットの値を符号拡張して -1 にする。`c_libclang_oracle.enumerator_value` は
  基底型が `_Bool` の列挙子を符号なしで読む(`check_c_cases` の比較もこれを使う)。

監査 8 の比較(`C:/tmp/orion-c-audit8` の道具の写し `C:/tmp/g8`、`cst.py --target` は AArch64 で `builtin:aarch64` も使う):
- x86-64(`one_file.py`、105 本すべて): `files 105 agree 84 disagree 21`(監査時は 73 / 32)。担当 G の 11 本(ce02 ce05 ce06
  ce07 ce08 ce10 ce13 ce20 ce22 cf01 ty12)が一致に変わり、新しく不一致になったものは 0。残る 21 本は担当 H・I の項目
  (R7、R10〜R18、R20、R21)。ty24 の `(harness)` の `_Static_assert` の値は上の A6。
- 3 ターゲット(`cst.py --target`、列挙子のある 33 本 × GNU・厳密 × x86-64・ARM・AArch64): 担当 G の項目の差は 0(ce04 の
  D24・D25、ce07 の ARM の 14 件、ce09 の K3 と厳密モードの最初のエラー、ce11 の ARM のメッセージ、ce13 の ARM・AArch64 の
  エラー、ce19 の F8・F254 を含む)。残る差は ce16(R22(a))・ce17(R7)・ly06(R11)・st17(R15)。
- 生成ファイル(`gen_float.py` の 253 列挙子、`gen_cx.py` の 100 列挙子)を 3 ターゲットで、clang が拒否する列挙子を 1 つずつ
  消しながら最初のエラー(位置とメッセージ)を比べた(`errloop.py`、x86-64 で 48 + 100 回): 不一致 0(監査時は R8・R9 の 9 件)、
  残った列挙子の値の差 0。

壊し方(`check_c_mutations.py`): `hexfloat-overflow-crash`、`q-suffix-unread`、`literal-rank-by-width`、`string-prefix-first-piece`、
`string-units-unencoded`、`bool-enum-as-byte`、`float128-unknown-type`、`ice-before-expression`、`real-imag-promoted`、
`vla-outward-ignored`、`wchar-int-everywhere`、`size-t-unsigned-long`、`lock-free-x86-width`、`target-types-unchecked`、
`oracle-bool-enum-signed`。ケース: `tests/graph/test_c_audit8_literals.py`、`tests/conformance/c_pedantic/a8_*.c`(23 本、両モード)、
`c_cases/a8_*.c`(3 本)、`c_target_builtins/abi_*.c`(9 本。`check_c_target_builtins.py` は AArch64 を `builtin:aarch64` で
動かし、`abi_*` を AArch64 と `arm-linux-musleabi`(`builtin:arm`)で clang と比べる: `_Static_assert` で値を確かめる)。

#### 12.21.2 担当 H の項目(Sema・属性・アトミック・ベクトル・配置・エラーの順)

R7、R10、R11、R12、R16、R17、R18、R20、R21、R22(a)。規則はすべて clang 18.1.8 のソース(SemaDeclAttr.cpp、
SemaChecking.cpp、SemaInit.cpp、SemaType.cpp、RecordLayoutBuilder.cpp、ASTContext.cpp)で確かめ、clang と比べた。

- **R7 配列の要素の大きさは整列の倍数**(BuildArrayType の checkArrayElementAlignment): `typedef char C8
  __attribute__((aligned(8))); C8 a[3];` は `[` の位置で「size of array element of type 'C8' (aka 'char') (1 bytes) isn't a
  multiple of its alignment (8 bytes)」。要素の完全性の検査の後、その `[` の要素数の型・値の検査より前(宣言子の内側の
  `[` から順)。要素の基の型の大きさと整列は typedef の `aligned` を含む(`DeclChecks.specifier_layout`: typedef 名、その
  `__typeof__`、`_Atomic(T)`。完全な型は typedef を持たないため)。変数・メンバ・typedef・引数・型名の全部の宣言子で。
  変数の宣言子の型の検査(`check_parameter_shapes` / `check_declarator_shape`)は clang の GetTypeForDeclarator と同じく
  `declare_var` の最初(可変長配列の畳み込み・再宣言の検査より前)。型名の中の未宣言のタグ(`sizeof(struct X[-1])`)は
  検査の前に宣言する(「array has incomplete element type」が要素数の検査より先)。
- **R22(a) ARM / AArch64 のビットフィールド**: clang の TargetInfo::useZeroLengthBitfieldAlignment(AAPCS と AArch64)では
  名前の無いビットフィールド(幅 0 だけでなく)の整列が構造体の整列に入る(ItaniumRecordLayoutBuilder::LayoutBitField:
  「Anonymous members don't affect the overall record alignment, except on targets where they do」)。名前の無い
  ビットフィールドの `aligned` / `packed` / `mode` も名前のあるものと同じく効く(x86-64 でも `int : 0
  __attribute__((aligned(8)))` は次のメンバを 8 に置く)。`#pragma pack`・`packed`・`aligned`・共用体・入れ子の構造体を
  混ぜた生成 450 構造体(約 900 値)× 3 ターゲットで clang と一致。
- **R10 `_Atomic`**:
  - 波括弧の初期化子: clang の InitListChecker::CheckListElementTypes で AtomicType はスカラ・ベクトル・レコード・配列の
    どれでもないので `{` の位置で「illegal initializer type '_Atomic(int)'」(入れ子の並び、複合リテラル、GCC 11 の
    `<stdatomic.h>` の `ATOMIC_FLAG_INIT` = `{ 0 }` も)。`_Atomic` の構造体へ波括弧を省いて入らない(式が全体を初期化し、
    型が違えば「initializing … with an expression of incompatible type」)。共用体の並びは最初のメンバ(変換を検査)。
  - 指示子のある並びでスカラ・ベクトル・`_Atomic` を初期化するのは「initialization of non-aggregate type … with a
    designated initializer list」(宣言の並び: 名前の位置、複合リテラル: `(`、入れ子の並び: `{`。並びの検査の順の中で)。
  - ポインタの互換性: clang では `_Atomic` は型(AtomicType)で限定子ではない。`_Atomic(struct S) *` を `volatile void *`
    へ渡すのは捨てる限定子が無く受理(以前は厳密モードで「discards qualifiers」)。`_Atomic int *` と `int *` は互換でない
    (「incompatible pointer types」、比較は「comparison of distinct pointer types」、条件演算子は「pointer type
    mismatch」、引き算は「not pointers to compatible types」)。符号だけ違う整数・入れ子のポインタの特別な診断は
    `_Atomic` があると出ない。関数型の引数の型と互換性の比較でも `_Atomic` は残る(`c_types.strip_cvr`: const /
    volatile / restrict だけ外す)。
  - 組込み関数(新しいモジュール `graph/c_atomics.py`): `__atomic_*` / `__c11_atomic_*` は Sema::BuildAtomicExpr、
    `__sync_*`(大きさ付きの `_1`〜`_16` も)は Sema::SemaBuiltinAtomicOverloaded のとおり — 引数の数(足りない: `)`、
    多すぎる: 余分な最初の引数)、アドレスの引数(ポインタ、`__c11` は `_Atomic` へ・const でない、GNU は書き込みなら
    const でない、`_n` と `__sync` は整数かポインタ、算術は許す型(浮動小数点は x86-64 の x87 long double を除く)、
    GNU の総称形は自明にコピーできる型 — `_Atomic` の型・不完全な型・void・関数は不可、`__sync` は 1, 2, 4, 8, 16
    バイト)、その後の引数を最初の引数から決まる型へ代入として変換(書かれた順)。誤りは組込み関数の名前の位置、変換は
    引数の位置。呼び出しの型(結果)も同じ規則。GCC 11 の `<stdatomic.h>` の全マクロ(18 操作 × アトミック・普通・
    volatile・ポインタ・浮動小数点の物、72 本)が clang と一致。GNU の `__auto_type x = e;` は `e` の左辺値変換・配列の
    退化の後の型(stdatomic.h のマクロが使う)。
  - 配置: ASTContext::getTypeInfo の AtomicType — 空の型は 1 バイト、MaxAtomicPromoteWidth(x86-64・AArch64 16 バイト、
    32 ビット ARM 8 バイト)以下なら大きさを 2 の冪に切り上げて整列もそれ(`sizeof`、`_Alignof`、`__alignof__`、
    メンバの配置。ctype は `_Atomic` を持たないので完全な型から `Evaluator.atomic_size_align`)。
  - GNU の空の構造体・共用体(`struct E {}`)は大きさ 0・整列 1(以前は不明)。
- **R11 GNU のベクトル**:
  - `__builtin_convertvector(式, 型名)` を構文に加えた(`BUILTIN_CONVERTVECTOR`、`BuiltinExpression`、LALR の衝突 0)。
    ノードは Ope Builtin(子は式、型名は `type_name_of`)、型は型名の型。SemaConvertVectorExpr の 3 つの誤り(名前の位置)。
  - `__builtin_shufflevector`: SemaBuiltinShuffleVector の誤り(引数 2 個未満は `)`、最初の 2 つがベクトルでない・型が
    違う、添字が定数でない・範囲外は名前の位置)。
  - 波括弧の並び(CheckVectorType、C): 要素は配列の要素と同じ(要素の型への変換、波括弧の省略、余りは厳密モードで
    「excess elements in vector initializer」)。最初の要素がベクトルの式ならベクトル全体を初期化する。GNU の
    `(v4sf){1,2,3,4}` の落とした初期化子が clang と同じ(以前は 2〜4 番目を余りにしていた)。ベクトルの要素の
    `sizeof(((v4si){0})[0])` は要素の型、ベクトルの要素の読み出しは clang 18 の評価器が定数にしない(ファイルスコープの
    初期化子は「not a compile-time constant」)。
  - 検証役の道具: `c_node_kinds.tsv` に `ShuffleVectorExpr` / `ConvertVectorExpr`(json)、`c_node_map` の libclang の
    組込み関数の語に 2 つを加えた。
- **R16 / R17 GNU 属性**(新しいモジュール `graph/c_attributes.py`): 字句解析が落とした `__attribute__((…))` を元の
  文字列から読み直し、属性の名前の位置と引数(文字列・識別子・式)を得る。式は小さな再帰下降で構文解析器と同じ AST の
  辞書にし、評価器と型の検査にかける。
  - 構文解析の時点(宣言子と一緒に読まれる: 宣言子の型の検査より前): 文字列の位置(section・alias・weakref・ifunc・
    tls_model・error・warning・target・target_clones・no_sanitize・deprecated・unavailable・warn_unused_result)に
    文字列でないものは「expected string literal as argument of 'x' attribute」、評価されない文字列の単純でない
    エスケープは「invalid escape sequence」、式の位置の型名は「expected expression」/「unexpected type name」、式の中の
    宣言されていない識別子(属性を知らなくても。最初の引数の単独の識別子は識別子の引数として見ない)。
  - 宣言が処理される時点(ProcessDeclAttributes: 宣言の型の後、再宣言の検査の前。構造体・共用体・列挙は本体の前の属性を
    本体の前、後の属性を本体の後): checkCommonAttributeFeatures の順 — 対象(多くは警告で属性を捨てる。section・alias・
    weakref・mode・tls_model・error / warning・flatten・target・target_clones・no_sanitize・zero_call_used_regs・overloadable
    は誤り)、hot / cold と error / warning の両立しない組(前の宣言の hot / cold も)、引数の数(「takes no arguments」/
    「takes one argument」/「requires exactly N arguments」/「takes at least」/「takes no more than」、属性の名前の位置、
    書かれた綴りのまま)。その後に各ハンドラ: format(識別子、種類、引数の番号 — 範囲外・文字列でない引数・第 3 引数の
    規則)、format_arg、nonnull、alloc_size(番号・整数の引数・32 ビットの範囲)、alloc_align、assume_aligned、sentinel、
    aligned(整数定数・2 の冪・2^32 まで)、constructor / destructor、cleanup、visibility・zero_call_used_regs・pcs の
    文字列、tls_model の値、定義を兼ねる alias / ifunc、weakref(大域でない・別名が無い)、regparm(ARM / AArch64 では
    いつも誤り、x86-64 は 0〜6)、target_clones の "default"。alias / ifunc の宣言の後の定義は「redefinition」。
  - **R16 cleanup**: 局所変数(auto / register)だけ(static・大域・引数では属性ごと無視)。引数が関数を名指す識別子で
    なければ「'cleanup' argument [x] is not a function」(括弧・`&f`・定数: getExprLoc の位置)、引数が 1 個でない関数は
    「must take 1 parameter」、変数へのポインタが引数の型へ代入として Compatible に変換できなければ「parameter has type …
    which is incompatible with type …」(CheckAssignmentConstraints: 符号違い・限定子を捨てるものも不可)。位置は引数。
    変数の型の誤りの後、変数の再定義・不完全な型・初期化子より前。
  - システムヘッダの中の属性は検査しない: GCC 11 向けの glibc は clang 18 の知らない形(`__malloc__ (fclose, 1)`)を
    書き、clang 自身はその枝を読まない(`__GNUC__` が 4 で別の枝。GNU モードは GCC の前処理の結果を読む、§3)。
  - 前からの誤り: 位置の「システムヘッダの中」の印(`_Loc.in_system_header`)が無く、システムヘッダで出さないはずの
    pedantic・DefaultError・ExtWarn の検査がいつも出していた。印を加えた。
  - 調べた範囲: 115 の形(属性 50 種、対象・数・ハンドラ・構文の誤り、引数・メンバ・typedef・タグ)が clang と一致。
- **R18 配列の指示子**: ActOnDesignatedInitializer(指示された初期化子を読んだ時点、並びの検査より前): 添字・GNU の範囲の
  両端は整数定数式(GNU の畳み込みは厳密モードの pedantic、型が整数でなければ「must have integer type」)、負でない、
  範囲が空でない(`...` の位置)。値の中の宣言されていない識別子(遅れた綴りの訂正)より先: 収集された誤りに「綴りの訂正の
  前」の印(`before_typos`)を付け、`_semantic_error_before` は遅れて報告される未宣言の識別子の完全式の終わりまでを見る
  (その識別子を含む構文の検査は数えない — 初期化子が定数でない、などは訂正の後)。
- **R20 後の構文エラーと先の意味のエラー**: `_semantic_error_before` は集めた誤りのうち最初に見つけたもの(以前は
  最も前の位置: `int a[1][] = 0;` は要素の型の誤りが初期化子の誤りより先)。c_pedantic の 2,197 本の末尾に構文エラーを
  足した写しで clang と比べ、次を直した(以前は 69 件の差): 関数の終わりの飛び越しの検査(goto / switch / 計算型 goto、
  `jump_fail` が収集へ)、翻訳単位の終わりの暫定定義(構文エラーより後なので数えない)、識別子の並び・内側の配列の
  `static` / 限定子(その宣言が終わっていれば構文エラーの前に報告、`CGrammar.declarations_end`)、厳密モードの拡張の後に
  構文エラーがある場合(拡張を含む宣言の終わりまでで切った写しでも集める)、clang の字句の pedantic(複数行の `//`
  コメント)が後の構文エラーより先(担当 I の §12.21.3 の報告の時点で正しく並ぶ)、`#line 4294967295` の次の行は clang と同じく 0。写しの全部で一致。
- **R12 厳密モードの列挙子の範囲と後の字句の誤り**: 字句・リテラルの誤り(`0x`、大きすぎる文字定数)の前に、その宣言の
  先の部分が処理される。誤りのリテラルを `0` に置いた写しで集める(`_zero_literal_edit`)。
- **R21 プロトタイプの引数の `__typeof__(式)`**: clang の ParmVarDecl の TypeLoc の式なので、引数の Var の子(`typeof`)
  にし、プロトタイプの引数の Var(`prototype=True`)を作る条件に加えた(関数定義の引数、関数型の中の引数も)。名前と
  参照・全ノードが libclang と一致。
- 32 ビット ARM の `__int128`(clang は「__int128 is not supported on this target」、`__int128_t` は宣言されない)は担当 G
  が直した(§12.21.1 の「ターゲットに無い型」)。
- `GRAPH_SCHEMA_VERSION` 16 → 17(担当 I の 16 の後。ベクトルの組込み関数のノード、プロトタイプの引数の typeof の子、属性・アトミックの
  配置による値)。

監査 8 の比較(担当 H の 16 ファイル ce16 ce17 fr03 fr06 ly05 ly06 st01 st02 ty07 ty10 ty11 ty16 ty17 ty18 ty19 ty20、
`C:/tmp/orion-c-audit8` の道具の写し): 後述の報告どおり。

ケース: `tests/conformance/c_pedantic/a8h_*.c`(380 本、両モード)、`tests/graph/test_c_audit8_h.py`。壊し方
(`check_c_mutations.py`): `element-alignment-unchecked`、`unnamed-bitfields-ignored-on-arm`、`atomic-brace-list-legal`、
`atomic-as-qualifier`、`atomic-builtins-unchecked`、`atomic-layout-plain`、`vector-lists-scalar`、`convertvector-unchecked`、
`attribute-sema-off`、`attribute-parse-off`、`cleanup-any-parameter`、`designators-unchecked`、`jumps-not-collected`、
`deferred-declarators-late`、`typeof-parameters-unbuilt`、`literal-error-uncompleted`、`first-error-by-place`。

#### 12.21.3 担当 I の項目(前処理・ソースの文字コード・プロジェクト・キャッシュ)

監査 8 回目の差のうち R13・R14・R15・R23・R24 と、ハーネスの A5・A7 の分。

- **R13 コメントの clang の診断**(厳密モード、`cpp/clang_lex.py`): clang 18 の `Lexer` がコメントと字句を読む手順をそのまま
  写した走査(`getCharAndSizeSlow` の行継続 = `\` の後の空白と改行、`\r\n` / `\n\r` は 1 つ、三連文字 `??/` は三連文字が
  有効なとき(`-std=c17`)、`SkipLineComment`、`SkipBlockComment`(`*` と `/` の間の行継続でも閉じる)、文字列・文字定数
  (閉じなければ改行の前で終わる)、`#include` の `<…>`、`#error` / `#warning` の行は ReadToEndOfLine でコメントを読まない)。
  - `multi-line // comment`: `//` コメントの改行が行継続(`\`、または `??/`。その後に空白があってもよい)で、継続の後の文字が
    `/` でも、その次の文字が `/` でも、空白でその後の空白でない 2 文字が `//` でもないとき、改行の直前の文字の位置
    (`\` の後に空白があればその最後の空白、`??/` なら `/`)。継続がいくつ続いても 1 つずつ判定する。
  - `invalid UTF-8 in comment`: コメントの中の UTF-8 でないバイトの並びの最初のバイト。`//` コメントは ASCII か正しい文字で
    並びが切れるたびに報告する。`/* */` は clang の 16 バイト境界の速い走査が並びの印を消さないので 2 つ目以降はバッファの
    番地しだい(どのコメントでも最初の 1 つは必ず報告され、比べるのは最初のエラー)。報告するのはコメントの最初の 1 つと、
    ASCII を挟んだ後の並び。
  - 報告の時: clang の字句解析がそこを通る時。行のトークンを読むとき(そのトークンより前のもの)、ファイルの位置で後にある
    診断を出す前、指令の行の終わり(処理の後。`#include` はファイルを探す前: clang は行全体を読んでから探す)、指令の中では
    マクロの引数を読む間だけトークンごと(それ以外の指令は位置の順: `#if 1 +* 2 // é` は `*` の誤りが先)、ファイルの終わり
    (未終端の `#if` の誤りより先、`no newline at end of file` はその後)。
  - 飛ばされたグループ(clang は raw モード)では報告しない。ただし飛ばしを終える指令(一番外の飛ばしの `#elif` / `#else` /
    `#endif`、`#elifdef` / `#elifndef`)の名前の後は通常のモードで読むので報告する(`#elif 0 // é` も)。入れ子の指令・
    指令の名前の前(`# /* é */ endif`)は報告しない。システムヘッダの中は報告しない。
  - GNU cpp との差の調べ(行継続・三連文字のすべての組み合わせ。`c_pp_cases/pp/a8i_*`): cpplib はコメントの中の行継続に
    「backslash and newline separated by space」を出さない(`_cpp_process_line_notes` の `in_comment`。直した)。マクロの
    引数を読む途中でファイルが終わったときの「unterminated argument list」は cpplib の EOF の字句(最後の行の改行の位置。
    最後の行が行継続で終わるなら次の行の 1 桁目。直した: 以前は最後のトークンの直後)。厳密モードでその前に clang の
    `no newline at end of file`(clang の LexEndOfFile が呼び出しの誤りより先)。
  - トークンの中の位置(文字列の中のエスケープ・不正なバイト)は、トークンの中の行継続や三連文字を越えたら物理的な行と桁
    (`cpp/preprocessor.token_char_place`、`LexedFile.place`。以前はトークンの桁 + オフセット)。`#` の文字列化で作った
    文字列の中の位置は、`##` の結果と同じく `#` を持つマクロの呼び出しの位置(clang の scratch space)。
- **R14 行マーカー**(`# 行 "名前" フラグ`):
  - GNU モード(GNU cpp 11 の do_linemarker / read_flag): 名前はマクロ展開した 1 トークン(`"…"` 以外の文字列 `L"x.h"` は
    「"L"x.h"" is not a valid filename」)、フラグは展開しない後続のトークン。フラグは 1 桁の数で、前より大きく 4 以下、4 は 3 の
    直後、2 は最初だけ。外れたら「invalid flag "x" in line directive」で、それまでのフラグで行マーカーは**適用する**(フラグ 4 の
    後の残りは「extra tokens at end of ## directive」)。行番号は 2^32 で回る。フラグ 2 は GNU cpp の include の線形の表
    (`#include` と フラグ 1 の行マーカーで積む 1 本のスタック)の一番上を離れるもので、名前がその表に入る前の名前と同じか
    `""`(その名前になる)のときだけ。違えば・離れる先が無ければ「file "x" linemarker ignored due to incorrect nesting」(行末の位置)
    で**無視**(行も名前も変えない。ただし フラグ 3 / 4 は GNU cpp の buffer->sysp に残り、そのファイルの後の `#include` が
    システムヘッダになる)。本物の `#include` の表も離れられる(取り込んだファイルの中で取り込み元の名前と フラグ 2)。ファイルの
    終わりで GNU cpp は一番上の表を 1 つ離れる: そのファイルで開いたままの フラグ 1 があれば、取り込み元の続きはその表に入る前の
    名前と、入った行の次の行で数える。そのファイルの表をもう離れていれば(上が空)、取り込み元はそのファイルの最後の行の行番号の
    まま続ける。
  - 厳密モード(clang の HandleDigitDirective / ReadLineMarkerFlags): 行番号は GetLineValue(数字以外の文字の位置で「GNU line
    marker directive requires a simple digit sequence」、溢れ(10 倍して戻ったら)は「line marker directive requires a positive
    integer argument」)、名前とフラグはマクロ展開する。名前は普通の文字列(それ以外は「invalid filename for line marker
    directive」)で、StringLiteralParser の検査(エスケープ・不正なバイト)を通す。フラグは 1 か 2 の後に 3、その後に 4 の順
    (外れたら「invalid flag line marker directive」)、2 はそのファイル自身の フラグ 1 の表があるときだけ(無ければ
    「invalid line marker flag '2': cannot pop empty include stack」、名前は問わない)。誤りのある行マーカーは適用しない。
    「this style of line directive is a GNU extension」はフラグを読んだ後、名前の位置(名前が無ければ行末)。`""` で離れたら
    入る前の名前。
  - GNU モードの解析は GCC の結果(どの行マーカーが効いたか)で名前と行を決めるので、最初のエラーのファイル名(st08 の
    `renamed.c:401`)も GCC と同じ。`c_gnu_pp_oracle.gcc_resolved_copy` は GCC が無視した行マーカーを空行にする(A5)。
- **R15 UTF-8 でないソース**(Latin-1 のファイルなど): ファイルは UTF-8 として読み、UTF-8 でないバイトは 1 バイト 1 文字
  (U+DC80〜U+DCFF の代理のエスケープ)。桁は clang と同じく不正なバイト 1 つで 1 桁(検証側の `char_column` も)。
  - コメント: 上の `invalid UTF-8 in comment`(厳密モードだけ)。
  - 文字定数(clang の CharLiteralParser): `\` を含まない文字の並びに不正なバイトがあれば、接頭辞の無いものはそのバイトを
    値にし(1 文字なら char の符号で: x86-64 で `'é'` = -23、ARM は 233。複数文字は GCC・clang と同じ詰め方で `'aé'` = 25065)、
    厳密モードは文字定数の位置で「illegal character encoding in character literal」(ExtWarn)。その並びの正しい文字にも
    「character too large」は出さない。`L` / `u` / `U` は両モードでエラー。`#if` の中も同じ(GNU モードの接頭辞つきは GCC の
    「converting to execution character set: Invalid argument」)。
  - 文字列(StringLiteralParser): 並びの最初の不正なバイトの位置で「illegal character encoding in string literal」、接頭辞の
    無いものは厳密モードだけ(バイトはそのまま要素になる: `sizeof("café")` は 5)、接頭辞つきは両モード。接頭辞は連結した
    文字列全体のもの(`"é" L"a"` は wide でエラー。C の字句解析が後ろに続く文字列を先に見る。エスケープの幅も全体の接頭辞:
    `"\x100" L""` は誤りでない)。`#line` / 行マーカーのファイル名、`#pragma message` / `GCC warning` / `GCC error`(マクロ
    展開、`(` 可)、`#pragma GCC|clang diagnostic <種類>` の文字列も同じ検査(`_Pragma` の中なら `_Pragma` の位置)。
  - 字句の間の不正なバイト: 両モードとも読んだところで「source file is not valid UTF-8」(clang は捨てる。`S(é)` の文字列化も)。
    指令の中では clang の unknown トークン(`#define X é` の展開は構文の誤り)。GNU cpp はそのまま通すので、前処理系の
    `invalid_utf8` は解析(`OrionCpp.preprocess`)だけが有効にする。
  - 異常終了しない: 定数・配列の長さはバイトで数える(`_narrow_bytes`)。前処理済みの `.i` も UTF-8(代理のエスケープ)で読む
    (以前は文字コードを推測して Latin-1 と読んでいた)。`graph` / `list` の出力とエンジンの JSON は、そのバイトを JSON では
    `\udcXX`(読み戻すと同じ文字列)、ほかの形式では `\xXX` と書く(`tests/graph/test_c_audit8_bytes.py`)。
- **R23 GNU89 の inline**(§7): `gnu_inline` 属性(その宣言自身が `inline` のときだけ有効。前の宣言から定義へ受け継ぐ。
  宣言子ごと: `extern inline int a(int), b(int) __attribute__((gnu_inline));` は b だけ)があれば、定義が `extern inline` で
  `inline` だけ(`extern` なし)の宣言が 1 つも無いときだけインライン定義、それ以外は外部定義。無ければ C99 / C17 の規則
  (どれかの宣言が `inline` でないか `extern` なら外部定義)。clang の `isInlineDefinitionExternallyVisible` と同じ。
  プロジェクトの正解役は規則を持たない: 翻訳単位を `clang -c` して `llvm-nm --defined-only` で外部の記号(T / W …)を
  読む(asm ラベルは AST の `AsmLabelAttr` の位置の文字列)。`tests/conformance/c_projects/p13_gnu_inline`。
- **R24 キャッシュ**(§12.10): 読まないで翻訳単位を変えるものを依存にする。`#pragma once` の同一性が比べたファイル(飛ばしたもの
  も読んだものも)の大きさ・更新時刻(秒)・中身、前処理系の答えのままの存在の問い(sysroot の中は名前の大文字小文字、
  `a/../b` は a が要る: `preprocessor.file_found`)、`__DATE__`(同じ日だけ)・`__TIME__`(二度と当てない)・`__TIMESTAMP__`
  (そのファイルの更新時刻)。キーに `ORION_CLANG_TARGET` と、相対パスで渡したときの作業フォルダ。調べたが見つからなかった
  ものは以前から(`absent`)。
- **A7**: `check_c_cases` はどんなバイトのケースも読む(代理のエスケープ)。`check_c_preprocessor` はトークンと診断の
  不正なバイトを `<0xNN>` と書いて比べる(GNU cpp の stderr も同じ)。**A5**: GNU の正解役の写し
  (`gcc_resolved_copy`)は GCC が入らなかった `#include`(once の同一性)と無視した行マーカーを空行にする(st08 の
  正解は `renamed.c:401:20`)。検証ツールも GNU モードの見方で clang に読ませる: `.c` を clang / libclang に渡す
  `check_c_macro_origin`(既定の由来の比較と `--all-nodes`)は `c_gnu_pp_oracle.gnu_view` で、GNU cpp 11 と clang
  (`source_flags`、`-E`)の前処理後のトークン(ファイル名の綴りはそろえる。違いが `__LINE__` / `__TIME__` / `__DATE__` を
  展開した所だけなら同じ読み方: GCC 11 と clang は複数行にわたるマクロの引数の中の `__LINE__` の行が違う。それらを印に
  定義してもう一度前処理し、印の所以外が同じことを確かめる)が同じなら `.c`、違えば GCC に合わせた写しを
  `.c` の隣(`.gnuview_<pid>_<n>_<名前>`、終われば消す。位置のファイル名は `.c` に読み替える)に置いてそれを読ませ、
  写しでも違えば「GNU の見方が無い」で失敗にする(件数を出す: コーパス 423 本はすべて `.c` のまま、`--cases` は
  `c_origin_cases/a8i_marker_ignored.c` の 1 本が写し)。組込み前処理系の出力を clang に読ませる `check_c_cases` と
  `check_c_project --cases` は、その出力のトークンが GNU cpp 11 のもの(`text_is_gnu`)と同じことをファイルごとに確かめ、
  違えば失敗にする(`not-gnu-view`)。`check_c_graph` と `c_oracle_asm` は GCC が作った `.i` を読み、`check_c_recovery` は
  Orion と clang に同じ編集後のテキストを読ませる。壊し方 `gnu-view-ignored`(node_cases が検出)。
- `GRAPH_SCHEMA_VERSION` は 15 → 16(文字定数・文字列の不正なバイトの値、`inline_definition`)。

ケース: `tests/conformance/c_pedantic/a8i_*`(両モード)、`c_pp_cases/pp/a8i_*`(GNU cpp 11 と比べる)、
`c_cases/a8i_latin1.c`、`c_projects/p13_gnu_inline`、`tests/graph/test_cache.py` の audit8 の分。壊し方(`check_c_mutations.py`)
19 個: `comment-trigraph-escape-ignored`、`comment-utf8-unchecked`、`comment-diags-in-skipped-groups`、
`comment-diags-at-line-read`、`literal-bytes-as-characters`、`string-kind-per-token`、`stray-bytes-passed`、
`if-char-bytes-unchecked`、`pp-literals-unchecked`、`splice-places-ignored`、`stringized-places-at-argument`、
`linemarker-leave-unchecked`、`linemarker-clang-as-gnu`、`unterminated-args-after-token`、`gnu-inline-as-c99`、
`cache-once-unstamped`、`cache-clock-ignored`、`cache-probes-case-blind`、`cache-key-env-blind`(どれも狙ったケースで検出)。

### 12.22 監査 audit9 を受けた変更(2026-12-12)

担当 J(D1〜D3)と担当 K(D7〜D10)の項目は、それぞれのコミットのメッセージとテスト(`tests/graph/test_c_audit9_k.py` ほか)に記した。

#### 12.22.1 担当 L の項目(`_Static_assert` の失敗の位置・ポインタのキャスト・初期化子のエラーの順)

監査 9 回目の D4・D5・D11。値の出力(グラフ)は変わらない(`GRAPH_SCHEMA_VERSION` はそのまま)。

- **D4 失敗した `_Static_assert` の位置**(`c_checks.failed_condition_at`): clang の `BuildStaticAssertDeclaration` は
  `findFailedBooleanCondition` で失敗した項を探す。条件を `&&` の項に分け(`IgnoreParenImpCasts` で括弧・暗黙のキャストを
  剥がした二項 `&&` だけを、括弧の中も含めて左右に再帰する。`||`・`!`・比較は分けない)、先頭から順に、剥がしたものが整数リテラル
  (文字・浮動小数点・虚数のリテラルは違う)でなく、`EvaluateAsBooleanCondition` が偽になる最初の項を選ぶ。その項の先頭(括弧の
  内側、明示のキャストは `(` から、マクロならマクロの展開の位置)に「static assertion failed」を出す。選べない(全項が真か
  リテラル)とき、または選んだものが整数リテラルのときは条件全体の先頭(括弧を含む)。`IgnoreParens` が剥がす `__extension__`・
  選ばれた `_Generic` の枝・`__builtin_choose_expr` の選ばれた腕も剥がす(`_Generic(K, int: 0, default: 1)` は 0 のリテラルになり
  全体の先頭)。メッセージの文面(`due to requirement '…'`)は写さない(位置だけ)。
- **D5 条件がポインタのキャストの `_Static_assert`**: `(long)&g` のように、オブジェクトのアドレスをポインタと同じ幅の整数へ
  キャストしたものは clang の評価器が LValue のまま持つ(`Ptr.as_int`)。静的表明の条件は bool に変換されるので畳み込める値
  (真)になり、GNU モードは受理、厳密モードは「folding it to a constant is a GNU extension」(式の先頭)。これまでは `as_int` を
  畳み込めない値にしていたため、ARM(`(int)(long)&g` は 32 ビット = ポインタの幅)で誤って拒否していた。ポインタより狭い整数への
  キャスト(x86-64・AArch64 の `(int)(long)&g`、全ターゲットの `(short)(long)&g`)は clang が注記なしで失敗する(整数の
  CK_IntegralCast は「損失がないときだけ」)ので位置は式全体の先頭(`_ff("other")`)。浮動小数点へのキャスト(`(float)(long)&g`)は
  `EvaluateInteger` の注記で、オペランドの先頭。列挙子・配列の大きさ・case など bool 変換のない文脈は、どのターゲットでも
  整数でないので拒否する。
- **D11 初期化子の中のエラーの順**(`c_builder.run_init_checks`): 指示子のエラー・変換のエラー(`flush_init_checks` が溜めたもの)と
  `-pedantic-errors` で誤りになる警告(excess elements、too many braces: 並びの走査 `check_initializer`)を、これまでは前者を
  全部先に出していた。clang の `InitListChecker` は並びの要素の順に 1 つずつ見るので、両方を溜めて要素の位置の順に並べて出す
  (`hold` / `release`)。入れ子の複合リテラルは外側の並びより先に組み立てられるので、その並びのエラーは外側より先に出す。
  あふれた(excess)要素が出たら、その並びの残りは指示子つきのものも clang は見ない(`{ 3, "s", 1, .zz = 1 }` は GNU で受理、
  値もその要素以降は落ちる)ので、走査もその要素以降を捨てた要素にし、溜めた検査もそれらと中身を飛ばす。
  新しく写した診断: `field designator cannot initialize a non-struct, non-union type`(`.` の位置)と
  `array designator cannot initialize non-array type`(`[` の位置)。
- 指示子のあとの要素の型(`c_types.init_list_targets`): 指示子つきの要素の次の位置の要素は、指示した構造体メンバ(配列の添字)
  の次のメンバ(添字)を初期化する。`.x[1] = v, w` のように配列メンバの最後の要素を指したときは次のメンバ。これまでは最初の
  指示子で止まり、後ろの要素の変換エラー(`{ .a = 5, 7 }` の `7` の `incompatible integer to pointer conversion`)を出さず、
  指示子のエラーが別にあると順が逆になっていた。共用体と、途中で波括弧が省かれる形は従来どおり止める(clang と同じ結果)。

検証: `tests/graph/test_c_audit9_l.py`(3 ターゲット)、`tests/conformance/c_pedantic/a9l_*`(68 本)。

#### 12.22.2 担当 M の項目(組込み関数と同名の宣言・定義、キャッシュの `..`)

正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17`)。**D12 のキャッシュは §12.10 の 2026-12-12 の改訂。**

**D6 組込み関数と同じ名前の宣言・定義**(`graph/c_decls.py` の `check_builtin_function_declaration` / `check_builtin_object_declaration` /
`check_builtin_use`、表は `languages/c/clang_builtin_decls.py`。表は `tools/conformance/gen_c_builtin_decls.py` が clang 自身に
全名前を宣言・定義させて作る)。clang の規則(Sema の MergeFunctionDecl・ActOnStartOfFunctionDef・`FunctionDecl::getBuiltinID`、
名前ごとの分類を実測した):

| 宣言 | 結果 |
|---|---|
| `static` の関数・オブジェクト、`overloadable` の関数 | 別の関数(どの型でも、定義も受理) |
| ライブラリ関数(`printf` `memcpy` `abs` `strlen`、`__sinpi` `__finite` など。LIBBUILTIN / `f`) | 定義も、どの型での再宣言も受理(型が違うと警告だけ) |
| 型検査を自前で持つ組込み(`__sync_*` `__atomic_*` `__builtin_va_*` `__builtin_ms_va_*` `__arithmetic_fence`、ARM の NEON など。表の `NO_REDECLARE`) | 宣言も定義も `cannot redeclare builtin function 'X'`(名前の位置) |
| それ以外の組込み(原型あり: `__builtin_abs` `__builtin_trap` `__rdtsc` `__builtin_ia32_pause` `__builtin_arm_dmb` …) | 原型と合わない型の宣言は `conflicting types for 'X'`(型が Orion に無いベクトル・`va_list` などの組込みは検査しない)。**関数の定義(本体、`extern`・`inline`・K&R・原型なしも)は `definition of builtin function 'X'`**(型が合わない定義は先に `conflicting types`)。位置は名前。先に呼んでいても、再宣言のあとでも同じ |
| 非 `static` のオブジェクト(ファイルスコープ、ブロックの `extern`、`int (*p)(int)` も)が組込み・ライブラリ関数の名前 | `redefinition of 'X' as different kind of symbol`(`typedef`・タグ・列挙子・ラベル・仮引数・ブロックの変数・`static` は受理) |
| 呼ばれない組込み(`p = __builtin_abs`、`&__builtin_trap`、`sizeof __builtin_trap`、`(0, __builtin_abs)(x)`、`if (__builtin_abs)`) | `builtin functions must be directly called`。位置は名前、`sizeof(…)` や `(…)` のように ParenExpr に包まれていれば一番外の `(`。括弧の中の呼び先 `(__builtin_abs)(x)` は呼び |

- 組込みの名前は ターゲット別: `__rdtsc` は x86-64 だけ(arm・aarch64 では呼び出しも `call to undeclared function`)、`__clear_cache` は arm・aarch64
  だけ、`__warn_memset_zero_len` `__xray_customevent` `__xray_typedevent` `__arithmetic_fence` は全ターゲット(接頭辞が `__builtin_` でない組込み。
  以前は `__rdtsc` と `__arithmetic_fence` だけを全ターゲットで暗黙宣言扱いにしていた。`pipeline._EXTRA_BUILTINS`)。`__builtin_fprintf` など `FILE` が要る 6 個は
  clang の組込みではない(表の `ABSENT`)。
- 寛容な段(`-ffreestanding`)ではライブラリ関数は組込みではない(`int printf;` を受理)。`__builtin_` 系は組込みのまま。
- ly04(`<x86intrin.h>`): GCC の `ia32intrin.h:112:1` が `__rdtsc` を `extern __inline` で定義するので clang はここで止まる。Orion も同じ。
  後ろの `__builtin_ia32_bsrsi`(clang 18 に無い名前)の `use of unknown builtin` より前に出すため、`recovery.py` の `_finish` が
  `grammar.alive` の中のリスト(辞書でないノード)で落ちて、寛容な解析による順序づけ(`source_map._semantic_error_before`)が効かなかったのを直した。
- 実測(`C:/tmp/mm9/var/d6` の 104 変種、各ターゲット GNU / 厳密。一致 = 受理か拒否か、最初のエラーの位置): x86-64 103/104・102/104、
  arm 104/104・103/104、aarch64 103/104・102/104。**残る不一致**: (1) 厳密モードで `int __builtin_abs() { return 0; }`: clang は
  `-Wstrict-prototypes`(1:18、宣言子の解析中)が先、Orion は定義のエラー(1:5)が先。同じ形の一般の差が `int f(void){} int f() {}`
  (clang 2:6 の strict-prototypes、Orion 2:5 `redefinition`)にある(宣言子の処理の中の順序: 構文側の pedantic と意味側の検査)。
  (2) `__arithmetic_fence(f)`(w05): x86-64・aarch64 で clang は受理、Orion は戻り値の型の不一致(`void`)で拒否(この組込みの型を Orion が持たない。本変更の前からの差)。

#### 12.22.3 担当 N の項目(文の式の中の代入の流れ・文の式が宣言する名前の型・値の分からない整数定数式)

監査 9 回目の D9 と D1 の取り残し。正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17 -fgnu-keywords` /
`-pedantic-errors`)。グラフの形式は変わらない(`GRAPH_SCHEMA_VERSION` はそのまま)。

- **D9 文の式(`({ … })`)は式の中のその位置で評価する**(`c_builder._Flow.dataflow`・`place`): clang の CFGBuilder は
  `VisitStmtExpr` で文の式の複合文をその位置のブロックに置く(`?:` の腕、`&&` / `||` の右、ループの条件の中)。Orion の cfg は
  文の式の文を、それを含む文の前に置いた文の列にしている(cfg の層はそのまま)。dfg はこれまでその並びを使っていたので、腕の
  中の代入を必ず起きる定義として扱っていた(`p ? ({ x = d2(); 0; }) : 1; u(x);` で `x = d1()` が届かない)。いまは式の評価順の
  細かい節点(§6.3)で、文の式に来たところで最初の文へ入り、文の式の文から次へ出る辺をその式の直後へ戻す。含む文へ外から入る
  辺はその文の評価の最初へ入れる(入れ子の文の式、ループの戻り、`continue`、`for` の更新式の文の式も同じ)。`return` /
  `break` / `goto` で文の式から出る辺はそのまま。決して評価しない腕(clang が刈る枝)の文の式の文は入口にしない: ループの
  戻りの辺がその文へ入っていた(cfg の層の誤りでもあった)のを、評価される最初の文へ直した。`Exit` は最初に辺を張った時点で
  並びに入るので、文の式の中の noreturn の呼び出しのあとでは文の式の範囲の中に置かれることがある: `Exit` への辺(`return`)は
  範囲の判定に使わない。
- **CFGBuilder が文の式の中で畳み込むもの**(`c_constant`): `tryEvaluateBool` は `EvaluateAsBooleanCondition`
  (`EM_IgnoreSideEffects`)で、文の式の文は副作用を無視して進む(`({ c(); 1; })` は真)。ただし評価器の後始末
  `HandleDestruction` は副作用が記録された後は失敗する。このため、(1) GNU `a ?: b` の一時オブジェクト(共通の `a`)は
  その完全式の終わり(式文・宣言・`if` / `switch` / ループの条件・`for` の初期化と更新。最後の式は文の式のブロックの終わり)で
  壊され、そのとき副作用があれば畳み込めない(`({ c(); 1 ?: 0; })`、`(c(), ({ 1 ?: 0; }))`、`({ 0; (c(), (1 ?: 0)); })` は
  刈らない。`({ 1 ?: 0; c(); 1; })` と評価しない腕の `?:` は刈る)。(2) 文の式・ブロック・`for` の宣言の自動変数(関数の
  宣言・`extern`・`typedef` は除く)はそのブロックの終わりで壊され、そのとき副作用があれば畳み込めない(`({ int k = 1; c(); 1; })`
  は刈らない、`({ { int k = 1; } c(); 1; })` は刈る)。(3) ただし左が畳み込めない `&&` / `||` の右(`VisitBinOp` が右で決める
  `X || 1`)で評価する文の式では、この失敗は起きない(`(p || ({ c(); 1 ?: 0; })) + 0` は真。`0 || …` や `(p || 1) && …` の
  ように左が畳み込めれば (1)(2) のとおり)。その `&&` / `||` が畳み込む式の全体(`if ((p || ({ … })))` の括弧の中身)のときは
  この例外は無く、GNU `a ?: b` の条件(OpaqueValueExpr の元)の `a` は全体とみなさない。いずれも DumpCFG で実測した規則で、clang の内部の理由は確かめていない。
- **D1 文の式が宣言する名前の型**(`c_constant.type_of`・`c_types.expr_ft`): 文の式の値の型は、その文の式のスコープ(局所変数・
  `typedef`・タグ・入れ子のブロック・外の名前の隠し)で最後の式の型を求める。ビルダがまだその文の式を組み立てていない時点
  (列挙子・`_Static_assert`・配列の大きさ・ビットフィールドの幅は式を組み立てる前に畳み込んでいた)ではスコープが無いので
  値を出さず(`expr_ft` はその結果を覚えない、`vla_bound` も覚えない)、組み立てた後で畳み込み直す: `_Static_assert` は式の後で
  畳み込む、列挙子・ビットフィールドの幅(名前つき・無名)は値が無くて文の式を含むとき組み立て後にもう一度畳み込み検査を
  やり直す、配列の大きさの負の検査は組み立て後、局所配列の長さ(`int a[sizeof ({ char k; k; }) * 3]` は VLA でなく 3)も
  組み立て後に直す。これまでは型が分からず値が None になり、`_Static_assert(H == 5)` が黙って通っていた。
- **値の分からない整数定数式で止める**(`c_checks.check_value_known`): clang の `CheckICE` で整数定数式(`ice`)なら clang は
  必ず値を持つ。Orion の評価器がその値を出せないまま `_Static_assert`・列挙子・`case`・ビットフィールドの幅・配列の大きさの
  検査を通すと、偽の受理になる。そこで値が None で整数定数式の形のときは「the value of this integer constant expression (…)
  is not known to Orion」で止める(その式の位置)。調べた None の消費先: 列挙子(値が無いと範囲の検査と後続の列挙子の値が
  無い)、`_Static_assert`(`value == 0` だけを拒否)、`case`(重複の検査を飛ばす)、ビットフィールドの幅(負・0・型より広いの
  検査を飛ばす)、配列の大きさ(負の検査を飛ばし、`vla_bound` は VLA 扱い)。既存のコーパス(c_cases・c_pedantic の GNU /
  厳密、監査の 159 本、監査 9 の変種)で整数定数式の値が None のまま受理されたのは 1 件で、`sizeof(__builtin_shufflevector(…))`
  の型を Orion が持たなかったため。結果の型(第 1 引数のベクトルの要素型、要素数は添字の数、2 引数なら第 2 引数の要素数)を
  入れた。
- 検査器 `tools/conformance/c_dfg_oracle.py` の生成する関数に、条件の中の文の式(`?:` の腕、`&&` / `||` の右、GNU `?:` の
  右、`,` の左。入れ子は 2 段まで、中の文はループ・`switch`・`return` も)を足した(GNU モードだけ。厳密モードは文の式を
  使わない)。

検証: `tests/graph/test_c_audit9_n.py`、`tests/conformance/c_cases/a9n_*`(2 本)、`tests/conformance/c_pedantic/a9n_*`(23 本)。

#### 12.22.4 担当 O の項目(変数の `aligned`・複合リテラルの指示子の上書き・最初のエラーの位置)

監査 9 回目の担当 O。正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17`、GNU は `-fgnu-keywords`、厳密は
`-pedantic-errors`)。グラフの形式は変わらない(`GRAPH_SCHEMA_VERSION` はそのまま)。テストは `tests/graph/test_c_audit9_o.py`、
`tests/conformance/c_pedantic/a9o_*` と `c_cases/a9o_*`。

**項目 1: 変数の alignment を下げる `aligned`**(`graph/c_constant.py` の `object_alignment`、`c_constant_builtins._base_alignment`、
`c_layout.var_layout_attrs` / `param_layout_attrs`)。clang の `ASTContext::getDeclAlign`: 宣言に alignment 属性(`aligned`、`_Alignas`)が
あれば、その最大値だけが宣言の alignment で、型の alignment は見ない(`aligned` は下げられる。`_Alignas` は型より下げるとエラー)。
`int r7 [[gnu::aligned(1)]]` は 1、`long r8 __attribute__((aligned(2))) __attribute__((aligned(1)))` は 2(複数は最大)。
メンバは別で、`aligned` は上げるだけ(`packed` を伴うか `packed` の構造体の中なら属性だけ)。タグ・typedef の `aligned` は従来どおり。
`_Alignas(0)` は無効。定義の仮引数の `aligned` も読む(以前は読んでいなかった)。`sizeof` / `offsetof` /
`_Alignof(struct …)` はメンバ・タグ・typedef の規則なので変わらない(x86-64 / arm / aarch64 で実測。`var/a`・`var/b` の 37 変種が 3 ターゲットとも一致)。

**項目 2: 複合リテラルの初期化子で、後の指示子が前の「丸ごとの」初期化子の一部を上書きする**(`c_constant._fill` / `_place` / `_child` /
`_finish`)。InitListChecker の規則:
- 前の初期化子が **波括弧のリスト**なら、そのリスト(InitListExpr)を再利用して一部だけ上書きする(`.p = {{1,2},{3,4}}, .p[1].x = 5` の
  `.p[1].y` は 4)。そのため部分オブジェクトの値は未完のリスト(`slots`)のまま持ち、`.p[1] = {5}` のように丸ごと置き直すと新しいリストになる。
- 前の初期化子が**リストでない式**(文字列リテラル、構造体型の式 = 複合リテラル、`{ "ab" }` の中の文字列)で、指示子がその内側へ入ると、clang は
  新しいリストを作るが前の式はその中に残り、評価がその式で失敗する。`.n = "ab", .n[1] = 'z'` / `.s[0] = (struct S){…}, .s[0].k = 2` /
  `{ "ab" }, .n[1] = 'z'` は、その式の先頭で「整数定数式でない」(`_finish` が `_ff("sub", 式)`)。丸ごとの置き換え(`.n = "ab", .n = "cd"`)は通る。
- 2 つ目以降の指示子が配列の添字で終わる指示(`.n[2] = 7`)の**直後**の文字列リテラルは、その配列の文字列初期化子として吸収される
  (CheckArrayType が「この配列の残りの要素」を調べる。最初の指示子が添字のとき(`[2] = 7, "xy"`)は吸収されず、普通の要素の初期化)。
  吸収された文字列は次の添字の位置に入り、値としては 0(`.n[3] = 5, .n[2] = 7, "xy"` の `n[3]` は 0)、配列はそこで終わる(次の要素は次のメンバへ)。
  文字型の配列だけ(`wchar_t` の配列には `L"…"`、`int` の配列や幅の合わない文字列は吸収されず、`incompatible pointer to integer conversion`)。
  `c_builder.walk_aggregate_list` / `absorb_string` と `c_types.init_list_targets`(`designation_frames`: 指示子の後に続く要素が初期化する先を、
  配列・構造体の入れ子で追う)が同じ規則で型検査の対象を決める。
- 実測(`C:/tmp/mo9/var/{d,e,f,g}` 127 変種 + 元の 16 変種(`var/c`)): 3 ターゲット GNU / 厳密とも最初のエラーの位置と全列挙子の値が一致。

**項目 4: 溢れた要素の後の指示子**(`c_constant._fill`)。リストが一杯になった後の要素(溢れた要素)から先は、clang は何も見ない(指示子も適用しない)。
`(struct P){ 1, 2, 3, .x = 4 }.x` は 1、`(struct P){ .x=1, .y=2, 3, .x=4 }.x` も 1。評価器も溢れた要素で処理を打ち切る(以前は後の指示子を適用した)。
**項目 5: 共用体**: `(union V){ 1, 2, .s = {3,4} }.a` は 1(共用体は最初の初期化で一杯、`2` が溢れ、`.s` は適用されない)。以前は `.s` を適用して
`a` が非アクティブになり「整数定数式でない」と誤って拒否していた。`.s = {3,4}, 9, .a = 1` は `.a` が落ちて `s` がアクティブのまま、`a` の読み出しは定数でない。
実測(`var/j` 32 変種): 3 ターゲット GNU / 厳密とも一致。

**項目 3: 整数定数式でないときの最初のエラーの位置**(`c_checks.note_place`、`c_constant` の `_ff`)。clang の `VerifyIntegerConstantExpression` は、
注(note)が `note_invalid_subexpr_in_const_expr` 1 つだけならその注の位置(`getExprLoc`: 二項・代入は演算子、後置 `++` は演算子、メンバは名前、
呼び出しは呼ばれる側の先頭)、それ以外は式の先頭。直した所:
- 代入・`++` / `--` は C では `Error(E)`(注は演算子の位置): 文の式の中(`({ int a = 1; a = 2; a; })`)でも、その位置。以前は注が無く式の先頭だった。
- 文の式の本体を列挙子の値の評価の前に組み立てる(`c_builder.enumerators`: 本体の宣言したスコープが無いと評価が始まらなかった)。
  `sizeof(({ int a = 1; a; }))` の型(`type_of`)も本体のスコープで引く。
- `if` / `while` / `switch` / `do` の条件の括弧は ParenExpr でない(`if (a)` の `a` の読み出しは `(` でなく `a` の位置)。
- 関数呼び出しは**引数を先に評価**する(`VisitCallExpr`): `f(p) + 1` で `p` が仮引数なら注は `p` の位置(以前は呼び出しの先頭)。
- `_Alignas(式)` の式は整数定数式でなければエラー `'aligned' attribute requires integer constant`(`NoFold`: 畳み込みの拡張は無い)、位置は同じ規則
  (以前は黙って受理)。`c_decls.check_alignas`。
- 範囲指示子(`.a[0 ... 1]`)を含む複合リテラルを列挙子に使うとき、厳密モードで「GNU 拡張」のエラーが整数定数式のエラーより先に出る
  (`c_checks.check_ice` が評価中の指示子の検査で `check_node` を書き換えていたので、エラーの「終わり」が合わず順序づけが外れていた)。
- 実測(`var/i` 32 変種 + `var/k` 168 変種 = 列挙子・配列長・`_Static_assert`・`case`・ビットフィールド幅・`_Alignas` × 28 の式): 3 ターゲット GNU / 厳密とも、
  下の 1 件を除いて一致(メッセージの文言だけの差は除く)。

**残る不一致**: ビットフィールドの幅に、宣言を持つ文の式を書いた場合(`struct B { int a : 1 + ({ int a = 1; a; }); };`、関数内): clang 4:40(`a` の読み出し)、
Orion 4:26(式の先頭)。幅の値の評価(`check_member` の `constant`)が本体のスコープができる前に走るため(列挙子と同じ直し方が要る)。
静的初期化子の `initializer element is not a compile-time constant` は別の担当(扱っていない)。

#### 12.22.5 担当 P の項目(`#pragma diagnostic`・strict-prototypes の順・`__arithmetic_fence` と組込みの型表・`.i` の文字コード・cp932 の端末)

正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
値の出力(グラフ)は変わらない(`GRAPH_SCHEMA_VERSION` はそのまま)。テストは `tests/graph/test_c_audit9_p.py`(271 + 31 件)、
`tests/conformance/c_pedantic/p9p_*.c`(168 件)。

**P1 `#pragma GCC|clang diagnostic`**(`graph/c_diag_pragmas.py`、`graph/c_analysis_warnings.py`)。前処理済みの文章に残る
`#pragma … diagnostic push|pop|error|fatal|warning|ignored "-W名"` の並びを置き換えて、各診断の位置での重大度を決める(clang の
診断状態は位置ごと)。規則(clang で 120 通り × 3 種の診断を実測):
- `error` / `fatal` は常にエラー、`ignored` は常に無視。**`warning` は エラーを下げない**(先に `error` があった診断、DefaultError の
  診断(`-Wint-conversion` `-Wincompatible-function-pointer-types` `-Wimplicit-function-declaration` `-Wreturn-type` の `return;`)は
  そのまま。`ignored` の後なら警告に戻る)。何も言われていない診断は今まで通り(GNU モードは出さない、厳密モードは拡張ならエラー)。
- `push` / `pop` は状態全体を積む。名前が診断を含む群のとき効く(`-Wpointer-arith` ⊃ `-Wgnu-pointer-arith`、`-Wgnu`、`-Wpedantic`(拡張の
  大半。`-Wgnu-variable-sized-type-not-at-end` `-Wpointer-sign` `-Wcompare-distinct-pointer-types` などは含まない。**`-Wgnu-folding-constant` は、`expression is not an integer constant expression; folding it to a constant is a GNU extension` の方は含む**: §12.22.10 P2)、
  `-Wall` / `-Wmost`(`-Wreturn-type` `-Wimplicit-function-declaration`。`-Wextra` は含まない)、`-Wconversion`(`-Wint-conversion`)、
  `-Wincompatible-pointer-types`(`-discards-qualifiers` と `-function-pointer-types`)、`-Weverything`、`-Wdiv-by-zero`)。群の表は
  `GROUPS`(clang で名前ごとに実測)。
- 診断の表(`DIAGNOSTICS`、メッセージ → 名前): 意味検査の拡張(`reject` / `type_reject`)、構文の拡張(`require_gnu`: 空の struct・case 範囲・
  `?:` の省略・文式・`__auto_type`・指示子・`[[]]`・`_Static_assert` の省略 …)、字句の拡張(`0b101`・`1.0i`・`\e`・`$`・不明なエスケープ)、
  `-Wstrict-prototypes`、暗黙の関数宣言。**`_Pragma` はマクロの引数の中でも**同じ(前処理が指令の行にする)。
- 以前は検出していなかった警告を、**昇格する pragma がある時だけ**検出する(ほかの入力は何も変わらない):
  `-Wdivision-by-zero`(`x / 0`、`x % 0`、`/=`、`%=`)、`-Wshift-count-overflow` / `-Wshift-count-negative`(昇格後の左辺の幅。`<<=` `>>=` も)は
  clang の DiagRuntimeBehavior と同じく関数の最後に出す(到達できない文には出さない、ほかの Sema のエラーより後)、`-Wreturn-type`
  (`non-void function does not return a value [in all control paths]`、閉じ `}` の位置。`main` は除く、CFG で終端に届くときだけ。`for(;;)`・
  noreturn 呼び出し・全分岐の `return` は届かない)。
- pragma 自体の読み(PragmaDiagnosticHandler): 文字列が無い・`-W` で始まらない・余分なトークン・`pop` の相手の無い・**知らない群**(`-Wno-x`、
  `-Werror=x`、gcc の名前 `-Wmaybe-uninitialized`)。**GNU モードでは「expected string literal in pragma diagnostic」(エラー)だけ**、
  残りは警告で、厳密モードでは `-pedantic-errors` により全部エラー(clang の群の表 1007 名は `languages/c/clang_warning_groups.py`、clang の
  バイナリの表から読み、名前ごとに pragma で確かめた)。
- **検出しない(昇格しても Orion は何も出さない)警告**: `-Wunused-value` `-Wunused-but-set-variable` `-Wunused-comparison` `-Wunused-local-typedef`、`-Wuninitialized`、`-Wsign-compare`、`-Wformat*`、`-Wdeprecated-non-prototype`、`-Wconversion` の仲間(`-Wint-conversion` 以外)、`-Wshadow`、`-Wcast-*`、`-Wswitch`、`-Wparentheses` など clang の診断の大半。**`-Wunused-variable` `-Wunused-const-variable` `-Wunused-function` `-Wunused-label` `-Wunused-parameter` `-Wpointer-to-int-cast` `-Wint-to-pointer-cast` `-Wvla` `-Wmissing-prototypes` `-Wmain`(`static main`)`-Wextra-semi`(ファイルスコープの `;`)`-Wcomment` は 担当 W が足した(§12.22.11)**。`-Wall` / `-Wextra` / `-Weverything` に昇格すると、clang は上の検出しないものでエラーになる(`#pragma … error "-Wall"` の後の `a + 1;`)が Orion は受理する。
- 実測(`C:/tmp/mp9/var` の変種、clang との一致 = 受理か拒否か、最初のエラーの `行:桁`): `p1`・`p1b`・`p1c`(86 件 × GNU / 厳密)は 166/172(残る 6 判定は上の検出しない警告 3 件 `a23` `a24` `a34`)、重大度の組み合わせ(`m1`: 3 診断 × 40 通りの
  `error` / `warning` / `ignored` の並び × 2 モード)240/240、群の表(`g1` `g2` `g3` `g4` `p2` `p5`)は 736/736・624/624・192/192・80/82・342/342・176/176。

検査: `check_c_cases` 160 件一致(`a9p_arithmetic_fence.c` を足した)、`check_c_pedantic` 3041 ファイル・6082 回で想定外の差 0(`p9p_*` 168 件を足した)、audit9 の 159 件
の調べ(`summary.py`)は 158 件一致(以前 138 件)、残りは `df06_cond_def_forms.c`(担当 N の `?:` の def-use)。

**P2 厳密モードの `-Wstrict-prototypes` の順**(`languages/c/source_map.py` の `_semantic_error_before`、`pipeline.check_redeclared_kind`)。
clang は `f(` の `(` で strict-prototypes を宣言子の解析中に出し、`f` のところの Sema の検査(組込みの定義・再定義・型の衝突・別の種類の
記号)はその後。名前の直後が `(` の strict-prototypes に対しては、名前のところの意味エラーを先に出さない。`int __builtin_abs() { return 0; }`
(1:18 が先)、`int f(void){} int f() {}`(1:31)、`typedef int T; int T() {…}`(1:21)。変種 30 件(`p2o`)の GNU / 厳密 60/60。
Maker M のテストの `int __builtin_abs() {…}` の期待値(厳密 1:5)は clang の 1:18 に直した。
これを測る中で見つけた GNU モードの差も直した: `int f(int); int f() { return 1; }` は clang が `conflicting types`(`f() {}` の定義は引数 0 個の
旧式の定義として原型と照合する。後ろに原型が来る `int f() {…} int f(int);` は受理のまま)。`(h + 1)`(関数名の算術)は厳密モードの
`arithmetic on a pointer to the function type`。`*(c ? a : b)`(型の違うポインタ)は `void` で `returning 'void'`。変種 `kr` 24/24。

**P3 `__arithmetic_fence` と組込みの型表**。clang は x86-64 と AArch64 で受理(結果の型は引数の型の右辺値。引数は 1 個、浮動小数・複素・ベクトル
でなければ `invalid operand of type 'T' where floating, complex or a vector of such types is required` を `)` の位置で)、ARM は
`builtin is not supported on this target`(呼び出しの先頭)。以前は型が `void`(`"v."`)で `returning 'void'` になっていた。変種 25 件(`p3`、
`_Float16` を含む。`__fp16` は Orion に型が無いので別)× 3 ターゲット × 2 モード = 150 判定のうち、以前は 82 が不一致(x86-64 30、aarch64 30、arm 22。arm の他は位置がたまたま一致)、今は 0。
型表の総当たり(`C:/tmp/mp9/bt/compare.py`): 各ターゲットで、Orion の名前表(Builtins*.def)と clang のバイナリの `__builtin_` 系の文字列の全部を
`name();` で呼び、`-ast-dump` の暗黙宣言の型を Orion の型文字列(`c_builtin_args` の ARITY 表と `builtin_signature_types`)と比べる。
clang が組込みとする名前(x86-64 2832、arm 2553、aarch64 10424)のうち、原型を Orion が持つ 681 / 854 / 861 を比べて不一致 **22 / 22 / 22 → 0**
(`__builtin_c*l`(`cabsl` `conjl` …)の `_Complex long double` が `_Complex double` になっていた: 型文字列の `XLd`)。型の文字列が表せない
(ベクトル・`va_list` など)1879 / 936 / 9246 と、型検査を自前で持つ(clang の暗黙宣言が `void ()`・`int ()`)272 / 763 / 317 は比べていない。
clang にあって Orion の名前表に無かった `__builtin_hlsl_*` 2 つと SVE2.1 の `__builtin_sve_{svdup,svget,svset}_neonq_*` 36 を足した(以前は
`use of unknown builtin`)。逆に、`FILE` が宣言される前の `__builtin_fprintf` `__builtin_fscanf` `__builtin_vfprintf` `__builtin_vfscanf`
`__builtin___fprintf_chk` `__builtin___vfprintf_chk` は clang では組込みでない(`use of unknown builtin`)のを合わせた(`<stdio.h>` の後は組込み)。
`__builtin_vectorelements()`(`expected expression`)と非ベクトルの引数も。**残る不一致**: `__builtin_vectorelements(型名)` の型名の形、`__fp16`。

**P4 `tests/core/test_encoding.py::test_preprocessed_file_prefers_utf8_with_legacy_fallback[.i]`**。原因は audit8 R15(コミット b495562)で C の前処理済み
`.i` を「文字コードの推測(chardet)+ Latin-1」から「UTF-8 + 不正なバイトの代理のエスケープ」に変えたこと(§12.21 R15。clang の字句解析も
バイトのまま読む)。テストは古い期待(`.i` も Latin-1 に回す)だったので、`.i` は代理のエスケープ(`"\udcb5s"`)、`.ii`(C++)は従来どおりの
Latin-1 を期待するように直した(コードは直さない: 直すと R15 の `tests/graph/test_c_audit8_bytes.py` が壊れる)。

**P5 cp932 の端末の `--help`**。`UnicodeEncodeError: 'cp932' codec can't encode character '\u2014'` は説明文の長いダッシュ。標準出力・標準エラーの
エラー処理を差し替えた(`cli._tolerant_console`: 端末の文字コードで書けない文字は ASCII の `-` などに、なければ `\uXXXX`)ので、どの出力でも落ちない。

#### 12.22.6 担当 Q の項目(組込み関数の宣言の型・定義してよい実行時関数・静的な初期化子の定数・余分な要素)

正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17 -nostdinc`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
値の出力(グラフ)は変わらない(`GRAPH_SCHEMA_VERSION` はそのまま)。テストは `tests/graph/test_c_audit9_q.py`、
`tests/conformance/c_pedantic/a9q_*.c`(49 件)、`tests/conformance/c_cases/a9q_*.c`(2 件)。

**Q1 定義してよい実行時関数(属性 `i`)**(`tools/conformance/gen_c_builtin_decls.py`、表 `languages/c/clang_builtin_decls.py`、
`graph/c_decls.py` の `runtime_builtin`)。Builtins*.def の属性 `i`(compiler-rt / libgcc の関数、`isPredefinedRuntimeFunction`)の組込みは
ActOnStartOfFunctionDef が定義を許す(型は照合する: 違えば `conflicting types`)。clang 18 では `__clear_cache`(arm・aarch64)だけ。
生成器は .def の属性を読み、表に `RUNTIME_*` を書く(以前は `void __clear_cache(void *a, void *b) { }` を `definition of builtin function` で拒否)。
同時に直した表の誤り: 属性 `h`(ヘッダの組込み)で `f` の無い `_mm_clflush` `_mm_getcsr` `_mm_setcsr` `_mm_sfence` `_mm_lfence` `_mm_mfence`
`_mm_pause`(x86-64)は ライブラリ関数ではない(clang は再宣言の型の違いも定義もエラー、呼び出しは `call to undeclared library function`)→ `HEADER_*`。
`_mm_prefetch` は `h` の無いターゲット組込み → 暗黙宣言される `EXTRA_X86`。ライブラリ関数(`LIBRARY_*`)は属性 `f` の名前だけにした。
表は Windows でも LF で書く。

**Q2 組込み関数の暗黙宣言の型**(`graph/c_decls.py` の `builtin_declared_type`・`builtin_signature_types(declared=True)`・
`builtin_vector_type`)。clang の ASTContext::GetBuiltinType / DecodeTypeFromStr と同じに型文字列を読み、Orion が他では型として持たない
部分を **不透明な型 `("b", clang の綴り)`** にする: `V`/`E` のベクトル(`__attribute__((__vector_size__(N * sizeof(T)))) T`)、`q` の SVE 型
(AArch64SVEACLETypes.def の名前: `__SVInt8_t`、組は `__clang_svint8x2_t`、述語は `__SVBool_t`、`Qa` は `__SVCount_t`)、`h` `x` `y` `LLd`
(`__fp16` `_Float16` `__bf16` `__float128`)、アドレス空間付きのポインタ、`F`(`__NSConstantString`)、`a`/`A` の va_list(x86-64 は
`struct __va_list_tag *`、arm・aarch64 は `__builtin_va_list`)、`P` は宣言された `FILE`(typedef でもタグでもよい。宣言前の 6 個
`__builtin_fprintf` などは組込みでない)。`v.` は原型の無い関数。宣言側で Orion が型を持たない(None)部分は「不明」で衝突にしない。
宣言側が Orion の型(`int` など)なら不透明な型と合わず `conflicting types`。結果の型が不明(ベクトル・SVE 型)でも引数で衝突が分かる
よう、組込みの名前の宣言に限り結果を `("?", …)`(不明)として型を作る(`c_builder.py`、`compatible` は `"?"` を不明として扱う)。
表に型文字列の無かった組込み(`__builtin_assume_aligned`、`__builtin_hlsl_*` 2 つ、SVE2.1 の `*_neonq_*` 36、x86 の `_mm_*` 8)は
`clang_builtins.EXTRA_SIGNATURES`(clang 18 の .def の通り。`svdup_neonq_s64` `svget_neonq_u16` `svset_neonq_u16` は clang 18 自身の誤った文字列のまま)。
- 型表の総当たり(`C:/tmp/mq9/bt/dump.py` が各名前の呼び出しの `-ast-dump` から clang の暗黙宣言の型を取り、`cmp.py` が Orion の型を
  clang の綴りにして比べる。Maker P の方法を全名前に広げた)。Orion が原型付き組込み(`typed`)とする名前 x86-64 2563、arm 1793、
  aarch64 10146 のうち: **以前** 比べられた(型が表せた)のは 670 / 843 / 841(残りは型が表せず照合しない)、**今** 2548 / 1778 / 10131 を
  比べて不一致 0。比べていない 15 は clang の暗黙宣言の無い名前(`__builtin_offsetof` `__builtin_va_arg` `__builtin_choose_expr` などの
  キーワード扱い 12、`__builtin_FUNCSIG` など未定義 3〜4)。
- 再宣言・定義の照合(`C:/tmp/mq9/var/d6s_*`、`gen_sample.py`): 各ターゲットで 308〜324 名(汎用 `__builtin_*` 100、ターゲット組込み、
  NEON / SVE / SME / MVE、接頭辞の無い組込み、`cannot redeclare` の組込み、ライブラリ関数 30、`FILE` の 6)について、clang の型どおりの
  宣言(m)、別の型の宣言(c)、定義(d)、結果の型はそのまま引数だけ違う宣言(r)を GNU / 厳密で clang と比べる(受理か拒否か、最初のエラーの位置):
  変更前 x86-64 1896/2484、arm 2236/2534、aarch64 2072/2438 → **変更後 2484/2484、2534/2534、2438/2438**(種類別・ファイル種別とも全部一致。
  変更前の不一致は c と r の受理(型の表せない組込みの衝突を見逃し)、FILE の 6 個、`__clear_cache` の定義、`_mm_clflush` など)。
  `_Float16` `__fp16` `__bf16` `__NSConstantString` を書いた m・d のファイル(x86-64 108、arm 58、aarch64 26 判定)は前後とも不一致で、上の数に含めない(下の残り)。
- **残り(直していない)**: Orion は `_Float16` `__fp16` `__bf16` という型の語を知らない(`use of undeclared identifier`・`type specifier
  missing`)。これらの型を書いた宣言・定義は clang と合わない(上の別数)。宣言側のベクトル型は Orion に型が無いので、**ベクトルの要素や長さを
  間違えた**再宣言は clang の `conflicting types` を Orion は受理する(型の分かる部分が合っているとき)。`__NSConstantString` の typedef 名も無い。
  arm・aarch64 の `__float128 is not supported on this target` は検出しない(本項目の外)。

**Q3 静的記憶域の初期化子の定数**(`graph/c_decls.py` の `constant_kind` / `converted_kind` / `constant_culprit`)。clang の
Expr::isConstantInitializer と評価器(ExprConstant.cpp)の規則:
- 値の種類を分ける: 数(`arith`)、静的なオブジェクトのアドレス(`addr`)、基底の無いアドレス(`naddr`: 整数をポインタにしたもの、
  `&((struct S *)0)->b`)、**整数に入ったアドレス**(`iaddr`: clang の整数型の LValue、`(long)&g`)。
- ポインタ → 整数(CK_PointerToIntegral)はポインタと同じ幅の整数だけ `iaddr`、狭い・広い整数は定数でない(`(int)&g` は x86-64・aarch64 で
  エラー、arm は受理。`(long long)&g` は arm でエラー)。`iaddr` の整数変換も同じ幅だけ。`naddr` を整数にすると数(`(int)(long)&((struct S*)0)->b` は受理)。
- `_Bool` への変換は真(`(_Bool)&g`、`char v = (_Bool)&g;` は受理)。浮動小数への変換は定数でない(`(float)(long)&g`、`(double)(uintptr_t)&g`)。
- 演算: `iaddr ± 数`・`数 + iaddr` は `iaddr`、`!` と `&&` `||` `?:` の条件は真として読む、`+` はそのまま。それ以外(`& | ^ * / % << >>`、
  単項 `-` `~`、比較、`iaddr - iaddr`、`数 - iaddr`)は定数でない。
- エラーの位置(culprit): 演算子の式はその演算子、明示のキャスト・単項はその先頭。**宣言の型への暗黙の変換**(型が違う: `int v = (long)&g;`、
  `long v = (long)&g == 0;`、`double v = (long)&g & 0;`)があれば、変換が culprit で 式の先頭。同じ型へのキャスト(CK_NoOp)は中を見る
  (`(long)((long)&g & 0)` は `&`)。スカラーを囲む波括弧(`long v = { (long)&g & 0 };`、`int v = { g };`、構造体のメンバの `{ g }`)は
  その `{`。配列の要素はその要素の型への変換を見る。
- 変種(`C:/tmp/mq9/var/d5q` 70 件 + `d5r` 13 件、3 ターゲット × 2 モード): 変更前 x86-64 74/166、arm 82/166、aarch64 74/166 → **変更後 166/166(3 ターゲットとも)**。

**Q4 初期化子の余分な要素**(`constant_culprit`、`c_builder.run_init_checks`)。clang の意味上の初期化子(InitListExpr)には余分な要素も
上書きされた要素も無いので、定数かどうかを見ない(GNU モードは警告 `excess elements` だけで受理: `int a[1] = {1, g};`、`{1, f()}`、
`{1, 2, 1/0}`、入れ子の `{ g }`)。Orion は初期化子の歩き(Maker の D8/D11)が付けた `excess` / `overridden` の項目を飛ばす。
厳密モードの順序: InitListChecker の検査(余分な要素・変換・指示子)は 初期化子全体の構文解析の後なので、その誤りは 初期化子全体についての
ものとして集める(`int a[1] = { 1, 2, undeclared_q };` は clang と同じく 1:20 の未宣言が先、1:17 の余分な要素は後)。
変種(`C:/tmp/mq9/var/d11q` 30 件、3 ターゲット × 2 モード): 変更前 38/60(各ターゲット)→ **60/60**。監査役の変種(`C:/tmp/ck9lm/var` の d5・d5b・d6・d11*、200 ファイル)は 各ターゲット 397/400、残る 3 は担当 O の複合リテラルの指示子(d11v の v01・v03・v04)。

検査: `check_c_target_builtins` 71 ファイル・142 回で差 0、`check_c_pedantic` 3090 ファイル・6180 回で想定外の差 0(`a9q_*` 49 件を足した)、
`check_c_cases` 207 件(一致 162、clang が拒否 45。`a9q_*` 2 件を足した)、audit9 の 159 件の調べは 158 件一致(残りは担当 N の `df06_cond_def_forms.c`)。

#### 12.22.7 担当 S の項目(`_Float16` `__fp16` `__bf16` `__NSConstantString`・ベクトル型・`__float128` のない目標・`__builtin_vectorelements`)

正解役は clang 18.1.8(x86_64 / arm(`arm-linux-musleabi`)/ aarch64 の linux、`-std=c17 -nostdinc`。GNU モードは `-fgnu-keywords`、
厳密モードは `-pedantic-errors`)。**`GRAPH_SCHEMA_VERSION` は 18 → 19**: `__builtin_vectorelements(...)` が Call ノードでなく
`Builtin` の Ope ノード(キーワードの式)になり、すでに受理していた入力のグラフが変わるため。テストは `tests/graph/test_c_audit9_s.py`
(208 例 × 3 目標 × 2 モード)、`tests/conformance/c_pedantic/a9s_*.c`(73 件)、`tests/conformance/c_cases/a9s_*.c`(2 件)。
変種は `C:/tmp/ms9/var/t0b`(24)・`t1`(203)・`t2`(72)・`t3`(78)・`t4`(40)・`t5`(36)・`t6`(136)、比べる道具は `cmp.py`(受理か拒否か + 最初のエラーの位置
+ メッセージの `'` まで)。

**S1 `_Float16` `__fp16` `__bf16` `__NSConstantString`**(clang の測定)。
- 3 つとも全モードのキーワード(KEYALL)。`_Float16` は 3 目標とも使える。`__fp16` も 3 目標とも型として使える。`__bf16` は x86-64 と aarch64 だけで、
  **arm は `__bf16 is not supported on this target`**(型指定子の位置。`__float128` と同じ仕組み: `TARGET_TYPE_KEYWORDS` と `check_target_type`)。
  サイズ・整列とも 2。`sizeof(_Float16)` などはこれまで 2 でなかった(`layout` に無かった)。
- 型指定子の組み合わせ: `signed` / `unsigned` は `'_Float16' cannot be signed or unsigned`、`short` / `long` は `'short _Float16' is invalid`、
  他の型語は `cannot combine with previous '_Float16' declaration specifier`。clang は `__fp16` を **`half`** と呼ぶ(`'half' cannot be signed or
  unsigned`、`'long half' is invalid`、`'_Complex half' is invalid`)ので `declarations._shown` で名前を替える。`_Complex _Float16` は有効、
  `_Complex __fp16` `_Complex __bf16` は無効、`_Complex __float128` は x86-64 で有効(`_COMPLEXABLE` に無かった)。
- **式の型**(`_Generic` で測った。3 目標で同じ): `_Float16` と整数・同じ型の演算の結果は `_Float16`(`h+h` `h*i` `-h` `i?h:h`)、`__bf16` は `__bf16`、
  `__bf16 + _Float16` は `_Float16`、`__bf16 + float` は float。**`__fp16` は単項変換で float になる**(`p+p` `+p` `-p` `p*i` `i?p:p` は float。
  代入 `p=1`・`p++`・`*&p` は `__fp16` のまま)。`__fp16` と `_Float16` / `__bf16` の演算は float。既定の実引数の昇格は `__fp16` → double
  (float を経て)、`_Float16` と `__bf16` は昇格しない。順位は `__bf16 < _Float16 < __fp16 < float`(`c_types._FLOATS`)。`~p` の診断は
  `invalid argument type 'float'`(昇格後の型)、`p % 2` などの二項は昇格前(`'__fp16' and 'int'`)。
- 浮動小数点定数の接尾辞: `f16` / `F16` は `_Float16`(16 進浮動小数 `0x1.8p1f16` も。3 目標とも)、`bf16` は `invalid suffix 'bf16' on floating constant`、
  整数に付いた `f16` は無効(字句解析は以前から正しい。評価器と型が `f16` を知らなかった: 値は定数でなく型は double だった)。
- 定数評価(`c_float`): `_Float16` は binary16(`half`)、`__bf16` は有効数字 8 ビット(`bfloat`)、`__fp16` は値は binary16 で**演算は float**
  (`fp16` という書式で、`fmt_of` は float を返す)。`(int)((__fp16)2049 + 1)` は 2049、`(int)((_Float16)2049 + 1)` は 2048。
  `__builtin_classify_type` は 3 つとも 8。`sizeof(a + a)` の式の型(`c_constant.type_of`)も同じ規則。
- **`__fp16` は x86-64 では値で渡せない**(`allowHalfArgsAndReturns` が偽。arm・aarch64 は可): 戻り値は `function return value cannot have __fp16 type;
  did you forget * ?`、引数は `parameters cannot have __fp16 type; did you forget * ?`。位置は `D.getIdentifierLoc()`: 宣言された名前(`__fp16 (*fp)(void)` は
  `fp`)、抽象宣言子では名前があるはずの所(`void f(__fp16);` は `)`、`(__fp16 (*)(void))0` は `*` の後、`__fp16 (void)` は `(` の後)。**順序**: 関数の
  宣言子の戻り値、次にその引数(GetTypeForDeclarator の chunk の順: 基底の型に近い方から)。K&R の引数宣言は戻り値の後。typedef 経由・関数ポインタ・
  `typeof` の型・型名(`sizeof(void(__fp16))`)も同じ(`c_decls.check_declarator_shape` / `check_half_parameter` / `check_knr_half`)。
- **`__bf16` / `__float128` が使えない目標の誤りの順序**: 引数の型指定子の変換は宣言の型指定子より先(`__float128 f(__float128 a);` は 2 つめ、`void f(__bf16 a);`
  も引数の位置。K&R の引数宣言が最初)。以前は戻り値の型指定子の位置(`1:1`)で、プロトタイプの引数は見なかった(`check_param_target_types`)。
- `__attribute__((vector_size(N))) _Float16`(`__fp16` `__bf16` も)は有効な要素型。`mode(HF)` は `__fp16`(3 目標)、`BF` は `unknown machine mode`。
- `__NSConstantString`(clang が先に宣言する typedef: `struct __NSConstantString_tag` = `{ const int *isa; int flags; const char *str; long length; }`。
  サイズは pointer の 4 倍(32 / 16 / 32)、整列は pointer の幅)。`__builtin___NSStringMakeConstantString` の結果は `const __NSConstantString *`
  (`-pedantic-errors` で `void *` への初期化は修飾子を捨てるのでエラー)。Orion は **型の別名(`system_headers._ALIASES`)** として持つ。
- 同時に直した別の不一致: `_Float128`(GCC の名前)は clang のキーワードでないのにユーザコードで型として通っていた(`unknown type name '_Float128'` になる:
  システムヘッダの中だけ)。`sizeof(void(__float128))` / `sizeof(void(_Float16))` は括弧が引数列でなく括弧づけと読まれて構文エラーだった(型語の先読み)。
  `__attribute__((__vector_size__(8 * sizeof(_Float16))))` の引数の式は `_Float16` を知らなかった(`c_attributes._TYPE_WORDS`)。
- 変種 `t1`(3 型 × 約 65 の使い方 + `__NSConstantString` + 接尾辞)と `t6`(式の型 56 の成否 2 通り + 定数・昇格 24): 変更前 `t1` 54 / 49 / 54 / 49 / 54 / 49 /203
  (x86-64 GNU / 厳密、arm、aarch64 の順)、`t6` 8 / 4 / 8 / 4 / 8 / 4 /136 → **変更後 `t1` は 202 / 202 / 202 / 202 / 202 / 202 /203、`t6` は 136/136 全部**。
  残り 1 件は `nscs_typedef`(`typedef int __NSConstantString;` は clang が `typedef redefinition with different types`、Orion は構文エラー: 位置は同じ)。
- **d6s の再測定**(Maker Q の `var/d6s_*`、3 目標 × m・d・c・r × GNU / 厳密、判定 = 1 ファイルの 1 モード): 変更前 不一致 x86-64 108、arm 58、aarch64 26
  判定(ファイル 54 / 29 / 13)→ **変更後 0 / 0 / 0**(1296 / 1296 / 1232 ファイル)。

**S2 ベクトル型**(`c_types.vector_name` / `vector_shape` / `vector_declaration_ft`、`c_layout.neon_checks`)。
- 宣言側のベクトル型に完全な型を与えた: 属性が `vector_size(N)`(N バイト)・`ext_vector_type(N)`・`neon_vector_type(N)`・`neon_polyvector_type(N)`(N 要素)の
  **ひとつだけ**で宣言子が 1 つ、派生(配列・ポインタ)のない typedef・オブジェクトは `("b", clang の綴り)`(`__attribute__((__vector_size__(4 * sizeof(float)))) float`、
  ext は `__attribute__((ext_vector_type(4))) int`)。Maker Q の組込みの暗黙宣言の型と同じ綴りなので `compatible` が照合する。**照合は要素の型と長さだけ**
  (clang の areCompatVectorTypes: GCC / ext / neon の種類は見ない: `v4 f(v4); e4 f(e4);` は受理、要素・長さ・符号が違えば `conflicting types`、`char` と
  `signed char` も別)。他の属性(`aligned` など無害なもの)は許す。
- `ext_vector_type` と `neon_vector_type` を `vector_size` と同じく ctype の層でも処理: `sizeof`・整列(要素数 3 は 16 バイト)。`ext_vector_type(0)` は
  `zero vector size`。**NEON の属性**(HandleNeonVectorTypeAttr): aarch64 でない目標(x86-64、この arm の目標は NEON なし)は属性の名前の位置で
  `'neon_vector_type' attribute is not supported on targets missing 'neon', 'mve', 'sve' or 'sme'; specify an appropriate -march= or -mcpu=`
  (`neon_polyvector_type` は `... missing 'neon' or 'mve'; ...`)。aarch64 は要素型(`signed char` `unsigned char` `short` … `long long` `float` `double` `__fp16` `__bf16`。
  poly は `unsigned char` `unsigned short` `unsigned long` `unsigned long long`。`char` `_Float16` `__int128` `long double` は
  `invalid vector element type`)と全体の幅 64 / 128 ビット(`Neon vector size must be 64 or 128 bits`)。
- **SVE の型**(aarch64): `__SV*_t` / `__clang_sv*` を型として持つ(`c_checks._canonical_words`)ので、組込みや関数の再宣言の `conflicting types`(別の SVE 型)を検出する。
  sizeless の規則: `non-local variable with sizeless type`(ファイル・`static`・`extern`・`_Thread_local` の変数、名前の位置)、`field has sizeless type`、
  `array has sizeless element type`(`[` の位置)、`sizeof(a)` の式(`invalid application of 'sizeof' to sizeless type`、被演算子の `(` の位置)。
  `static` の局所変数は先に `non-local variable`(SVE が使えない目標の `cannot be used in a target without sve` より)。
- 変種 `t2`(72: 組込みの再宣言・ベクトルの再宣言・代入・サイズ・NEON・SVE): 変更前 45 / 44 / 49 / 48 / 43 / 42 /72 → **変更後 71 / 71 / 71 / 71 / 72 / 72**。
  `t4`(SVE 40): 変更前 x86-64 31 / arm 31 / aarch64 17 → 31 / 31 / 29。
- **残り(直していない)**: sizeless な型の式の診断(`a && b`・`(long)a`・`a = b`(別の SVE 型)・`a.x`・`if (a)`・`a++`・`*p + 1`(sizeless へのポインタの算術)・
  `(__SVInt32_t){0}`・`a ? b : b`)は clang の診断でなく Orion は関数の最後の `SVE vector type ... cannot be used in a target without sve` を言う
  (`t4` の s13 s16 s17 s20 s21 s22 s26 s29 s31 s33 s39: aarch64 の 11 件)。`neon_vector_type` の引数の欠落(`takes one argument`)は見ない。
  要素が未知の型の ext / neon ベクトル、宣言子に属性が 2 つ以上ある宣言は完全な型を持たない(従来どおり型検査は黙る)。メッセージは typedef 名でなく
  ベクトルの綴りを出す(`'v4 *'` と `'__attribute__((__vector_size__(4 * sizeof(int)))) int *'`: 位置は同じ)。

**S3 `__float128` のない目標**(arm・aarch64)。`__float128 is not supported on this target` は **型指定子の位置**(宣言・キャスト・`sizeof`・
`_Generic`・`typeof`・メンバ・typedef)に出す: 以前から実装済みだったことを 38 変種(`t3` の b01〜b38: 宣言・関数の戻り値・引数・K&R・`_Complex`・
メンバ・キャスト・`1.0q` の接尾辞)で確認した。直したのは(1)戻り値の型指定子と引数の型指定子の**順序**(上の S1)、(2)`_Complex __float128` を x86-64 で受理、
arm・aarch64 は型指定子の位置のエラー、(3)`_Float128` のユーザコードでの扱い。`1.0q` は全目標で `__float128` 型の定数(型名が使えない目標でも)、
`typedef float T __attribute__((mode(TF)))` は arm で `unsupported machine mode 'TF'`、aarch64 で `long double`。
変更前 `t3` 27 / 30 / 25 / 28 / 25 / 28 /78 → **変更後 77 / 77 / 77 / 77 / 77 / 77**(残り `b38`: 位置は同じで `expected expression` を言わない)。

**S4 `__builtin_vectorelements`**(clang 18 のキーワード。構文 `__builtin_vectorelements(型名)` と `(式)`、結果は `size_t` の定数)。
文法に `BUILTIN_VECTORELEMENTS` を足した(型名の形が構文エラーだった。`(` が無くてもキーワード: `__builtin_vectorelements;` は `;` の位置の構文エラー)。
ベクトルでない被演算子は ` argument to __builtin_vectorelements must be of vector type`(先頭に空白がある: clang の診断どおり)を、型名では
キーワードの位置、式では `(` の位置に出す(コンマ式 `(1, 2)` も 1 つの式)。固定長のベクトルなら `size_t` の整数定数式(配列の長さ・`_Static_assert`・列挙子に使える)、
SVE の型は定数でない。結果は右辺値(`= 1` は `expression is not assignable`、`&` は `cannot take the address of an rvalue of type 'unsigned long'`)で、
`size_t` は arm では `unsigned int`。変種 `t5`(36、3 目標 × 2): 変更前 11 / 12 / 11 / 12 / 10 / 11 /36 → **変更後 33 / 33 / 33 / 33 / 33 / 33**。
残り: `e08`(引数なし)と `e25`(`(` なし)は位置が同じで構文エラーの言い方が違う、`e27`(`__attribute__((vector_size(8))) int` を型名にしたものの値)は定数にならない。

**位置と受理だけで比べた変更前後の一致数**(`cmp.py --pos`: clang が受理かどうか、最初のエラーの行・桁。順は x86-64 GNU / 厳密、arm GNU / 厳密、
aarch64 GNU / 厳密。メッセージの違い(`unexpected` と `expected expression` など)は数えない):

| 変種(件数) | 変更前 | 変更後 |
|---|---|---|
| t1 半精度の型(203) | 54 / 52 / 102 / 99 / 54 / 52 | 203 / 203 / 203 / 203 / 203 / 203 |
| t6 式の型と定数(136) | 8 / 4 / 11 / 7 / 8 / 4 | 136 全部 |
| t2 ベクトルの再宣言(72) | 46 / 45 / 51 / 50 / 43 / 42 | 72 全部 |
| t3 `__fp16` の引数・`__float128`(78) | 27 / 30 / 31 / 34 / 25 / 28 | 78 全部 |
| t4 SVE の sizeless(40) | 40 / 40 / 40 / 40 / 18 / 18 | 40 / 40 / 40 / 40 / 29 / 29(aarch64 の残り 11 は上のとおり) |
| t5 `__builtin_vectorelements`(36) | 11 / 12 / 11 / 12 / 10 / 11 | 35 / 35 / 35 / 35 / 35 / 35(残り `e27`) |
| t0b `__NSConstantString` の使い方(24) | 9 / 10 / 9 / 10 / 9 / 10 | 20 / 20 / 20 / 20 / 20 / 20(残りは同じ名前を利用者が再宣言・メンバ参照・タグ参照するもの) |
| t7 ベクトル型の式(35、範囲外の目安) | 20 / 19 / 20 / 19 / 20 / 19 | 23 / 23 / 23 / 23 / 23 / 23(ベクトルの式の診断 12 件は元から未実装: `-v`・`!v`・`v && v`・`(long)v`・`if (v)`・`v.x` など) |

**確認**: 変種の合計と変更前後の一致数は上のとおり(`C:/tmp/ms9/f_*.out` と `b_*.out`)。回帰: `check_c_cases`・`check_c_pedantic`・`check_c_target_builtins`・pytest の全件・
監査 159 件の結果は最終報告に書いた。

#### 12.22.8 担当 T の項目(ベクトル型の式の診断・SVE のサイズ無し型・宣言子ごとのベクトル属性・予約済み typedef 名・拡張の報告順・仮引数の暗黙の `int`)

正解役は clang 18.1.8(x86_64 / arm(`arm-linux-musleabi`)/ aarch64 の linux、`-std=c17 -nostdinc`。GNU モードは `-fgnu-keywords`、厳密モードは
`-pedantic-errors`)。**`GRAPH_SCHEMA_VERSION` は 19 のまま**(グラフの形式は変えていない)。テストは `tests/graph/test_c_audit9_t.py`(659 例 ×
該当する目標とモード)、`tests/conformance/c_pedantic/t9_*.c`(22 件)、`tests/conformance/c_cases/t9_*.c`(3 件)。変種は `C:/tmp/mt9/var*`、比べる道具は
`cmp2.py`(clang の結果をキャッシュし、Orion との受理・最初のエラーの位置を 6 つの設定 = 3 目標 × GNU / 厳密で比べる)。

**T1 ベクトル型の式**(`graph/c_vectors.py`: `VectorChecks`、`c_types.py` の各検査から呼ぶ)。ベクトルの完全な型は `("b", 名前)`(S2。`vector_name` が
clang の綴りを作る)で、`vinfo` が (種類 gcc / ext / neon / neonpoly, 要素, 個数) を読む。
- **二項演算**(`CheckVectorOperands`): 同じ型は通る。両方がベクトルなら**総バイト数(個数 × 要素の大きさ)が同じ**なら通る(要素が違っても。gcc / ext の
  どちらでも)。違えば gcc を含む組は `cannot convert between vector type … truncation`、ext 同士は `… vector values of different size`(位置は演算子)。
  ベクトルとスカラー: スカラーが整数 / 浮動小数のどちらでもなければ(ポインタ・構造体・複素数・void)`cannot convert between vector and non-scalar values`。
  **ext ベクトル**は要素が整数でスカラーが浮動小数のとき以外は splat できる(整数 ← 整数は大きさによらず、浮動 ← 何でも)。**gcc ベクトル**は
  `tryGCCVectorConvertAndSplat`: 整数要素 ← 整数スカラーは、定数なら値が要素の幅に収まるとき(正は符号なしの幅、負は符号付きの幅。`3000000000u` は int 要素に入り、
  `300` は char 要素に入らない)、定数でなければ `getIntegerTypeOrder(要素, スカラー) >= 0`(`char` と `unsigned char` は別、列挙型は基底型より上の符号付き
  として扱うと測定と合う、`_Bool` はいつも通る)。浮動要素 ← 浮動スカラーは順位(定数は厳密に表せるか: `0.1` は float 要素に入らず `0.5` は入る、
  `_Float16` は 65504 まで)、浮動要素 ← 整数スカラーは定数なら厳密に表せるか・定数でなければ整数の幅が仮数の桁以下(float 24、double 53、_Float16 11、
  long double は目標ごと)。整数要素 ← 浮動スカラーは**大きさが要素と同じときだけ**(`int` 要素に `float`、`long` 要素に `double`)。さらにスカラーの大きさがベクトル全体と
  同じなら通る(`long double` と 16 バイトの gcc ベクトル。ext では通らない)。定数は `+ - * /`・キャスト・浮動小数のリテラルまで畳む(`c_vectors.const_value`)。
- 演算子別: `%` `&` `|` `^` は両方の整数表現が要る(浮動小数は `invalid operands`)。`<<` `>>` は要素が整数であること(`used type … where integer is required`)、
  ベクトル同士は個数が同じこと、要素の大きさが違えば既定でエラーの警告(`vector operands do not have the same elements sizes`、`level="default"`)。
  比較は同じ検査の後、同じ大きさの符号付き整数ベクトルを返す。`&&` `||` は検査の後に gcc ベクトルなら `only supported in C++`、ext ならよい(gcc と ext
  で要素・個数が同じ組は ext に変換されるのでよい)。複合代入は右辺の結果を左辺へ代入する検査(スカラー左辺にベクトル結果は `assigning to 'int' from
  incompatible type`)。
- 単項: `-` `+` はよい、`~` は整数要素、`!` は ext だけ(gcc は `invalid argument type`)、`++` `--` と `*` は全部エラー。`&` は要素
  (`a[0]` `e.x`)で `address of vector element requested`、重複のある成分は右辺値。
- キャスト(`CheckVectorCast`): ベクトル ↔ ベクトルは総バイト数が同じ(`invalid conversion between vector type …`、位置はキャストの `(`)。ベクトル ← スカラーは ext なら
  算術型(splat)、gcc なら**整数でバイト数が同じ**、ポインタ・浮動小数・複素数は不可。スカラー ← ベクトルは ext なら不可、gcc なら整数でバイト数が同じ。
  構造体は従来どおり(`(struct S)v` は `(` に `used type`、`(v4)st` は被演算子に `operand of type`)。
- 代入・初期化・引数・戻り値(`CheckAssignmentConstraints`): ベクトル ← ベクトルは(要素・個数が同じなら)通る、ext 同士は同じ型だけ、それ以外は総バイト数が同じなら通る
  (`-flax-vector-conversions` の既定が all)。ext ← 算術スカラーは splat、gcc ← スカラー・ポインタ・構造体、スカラー ← ベクトルはエラー。
- 条件: `if` `while` `for` はスカラーが要る(ベクトルは `statement requires expression of scalar type`)、`switch` は整数。`?:` の条件が gcc ベクトルなら
  `used type … where arithmetic or pointer type is required`、ext で要素が浮動小数なら `where floating point type is not allowed`、ext の整数ベクトルなら通り、
  両腕に `CheckVectorOperands` をかけて(`?` の位置)、結果の個数が条件の個数と違えば `vector condition type … do not have the same number of elements`。
  腕の一方がベクトルなら結果は共通の型。
- 添字: `a[i]`(`i` は整数。右辺側のベクトル `0[a]` は `subscripted value is not an array, pointer, or vector`)、結果は要素の型(`const` ベクトルの要素は `const`、
  右辺値ベクトルの要素は右辺値)。**ext ベクトルの成分**(`CheckExtVectorComponent`): `x y z w` と `r g b a` は別の組(混ぜると `illegal vector component name`)、`s` + 16 進、
  `hi lo even odd`、範囲外は `vector component access exceeds type`(位置はすべて `.` / `->`)。成分が 1 つなら要素、それ以上なら ext ベクトル。同じ成分を 2 度書くと
  右辺値(`vector is not assignable (contains duplicate components)`、位置は代入演算子)。gcc ベクトルの `.x` は `member reference base type … is not a structure or union`。
- `__builtin_elementwise_*`(abs / bitreverse / ceil 他 / max min add_sat sub_sat pow copysign)と `__builtin_reduce_*`(max min / add mul and or xor)の引数
  (`c_vectors.check_vector_builtin`。位置は最初の引数、`copysign` の 2 つ目は 2 つ目の引数)。整数の引数は単項変換、2 つのスカラーは通常の算術変換、ベクトルが絡むと同じ型が要る。
- neon: AArch64 で `unsigned`(`unsigned int` と書かない)の要素を拒否していた(`c_layout.neon_checks`が語をそのまま比べていた)のを直した。

**測定(受理か拒否か + 最初のエラーの位置が clang と同じ変種の数)**: S の `t7`(35)は 23 → 35(6 設定とも)。新しい集まり `t8`(460 変種、`gen_vec.py`: 単項・二項・複合代入・
`?:`・キャスト・条件・初期化・添字・成分・呼び出し・`_Generic`・builtin)は **259 → 460**(6 設定とも)、`q1`(成分の名前 74)と `q2`(`?:` 330)と `q3`(キャスト 30 × 30 = 900)は x86 / a64 で
45 → 74、121 → 330、400 → 900(arm は元から)→ 全部一致、`q6`(elementwise / reduce 1465)は 275 → 1465、`q7`(neon 2658、arm と a64)は一致、`q4`(27 種の式 × 演算 6426)は
x86 GNU で 6426 のうち 6423 を一度測って残り 3(`const` ベクトルの要素への代入・右辺値ベクトルの要素)を直した、スカラー × ベクトルの表 `m1`(要素 16 型 × スカラー 18 型 × `+` `&` × 両順、
2304)と `m2`(定数 48 種、3072)は 2276 / 3062 → 2304 / 3072。clang の表と合わない値は上の規則に直した(例: `ext` に `long double` を足すのは gcc と違って通らない)。

**T2 SVE のサイズ無し型**(AArch64、`+sve` の無い既定): `checkTypeSupport` の「target without sve」は関数の終わりや宣言で出るので、式の診断が先に出る。SVE の型は
`("b", "__SVInt32_t")` の完全な型で、`c_vectors.sve_info` が (vec / bool / count / tuple, 要素) に分ける。演算子の規則(`CheckSizelessVectorOperands`): `&&` `||` と
count / tuple(`__SVCount_t`、`__clang_svint32x2_t`)の演算は `invalid operands`、bool は算術(`+ - * / %` と `<<` `>>`)が不可で `& | ^ ~ == …` と単項 `-` は可(符号なし 8 ビットの
ベクトルのように振る舞う)、単項 `!` `++` `--` `*` はエラー、ベクトル同士は同じ型だけ(`a + fl` は truncation の診断)、ベクトル × スカラーは gcc ベクトルの splat 規則(大きさがベクトル
全体と同じ例外は無い、`+ 1` `+ 1.5f` などは `gcc_splat_ok`)、gcc / ext ベクトルとの混用は `cannot combine GNU and SVE vectors`。キャストは SVE へは同じ型だけ(`used type`、`(` の位置)・SVE から
はスカラー・ポインタ・ベクトルへ不可(`operand of type`、被演算子の位置)、代入・初期化・引数は同じ型だけ、`?:` は条件が SVE なら `used type`、腕が違えば `incompatible operand types`、添字は
ベクトルだけ(bool は `subscript of svbool_t is not allowed`)、`sizeof` は S の規則、ポインタ演算・添字・複合代入は `arithmetic on a pointer to sizeless type` / `subscript of pointer to sizeless type`
(`+=` の不完全型ポインタも同様に今は診断する)、複合リテラル `(__SVInt32_t){0}` は最初の要素を型へ変換、ブロック内の `_Atomic` `_Alignas` `aligned` は
`cannot be applied to sizeless type`(`c_decls.check_sizeless_specifiers`。target-support の診断より先)。S の `t4`(40)は a64 で 29 → 40、新しい `q5`(157)は a64 GNU で 96 → 157、厳密で 94 → 155、
`q8`(70)は 39 → 70、`q9`(26)は 23 / 24 → 26。

**T3 `__NSConstantString`**: `__NSConstantString` `__int128_t` `__uint128_t` はクランが宣言済みの typedef 名なので、型指定子が来てよい所では型、それ以外(型指定子の後の宣言子・メンバー・仮引数・
タグ・変数の隠蔽)では普通の識別子になる。以前は常にキーワード(TYPE)で、`int __NSConstantString;` などが `cannot combine with previous 'int' declaration specifier` になっていた。
トークン段階は NAME のまま(`system_headers.SOFT_TYPEDEFS`)にして、構文解析器が `TYPEDEF_NAME` の置ける所だけ TYPE にする(`pipeline.py`)。ファイル作用域の再宣言は
`check_predeclared_typedef`(別の型の typedef は `typedef redefinition with different types`、それ以外は `redefinition … as different kind of symbol`、列挙子は `redefinition of`)。
`->` / `.` のメンバーは `isa flags str length` だけ(`no member named … in 'struct __NSConstantString_tag'`)。`typedef struct __NSConstantString_tag __NSConstantString;` は clang も拒否する(別の構造体)。
S の `t0b`(24)は 20 → 24、新しい `var_n`(32)は x86 で 16 → 31(arm は 21 → 31)。

**T4 属性のあるベクトルの宣言**: 宣言子ごとの属性(`int a __attribute__((vector_size(16))), b;` の `b` は int、`__attribute__((aligned(32), unused))` など複数の属性、
仮引数・メンバー・型名 `(__attribute__((vector_size(8))) int)` / `int __attribute__((vector_size(8)))`、`typeof` の中の属性は宣言のものでない)。`c_types.vector_attribute_scope` が宣言子の
属性(宣言指定子の前の属性 + 自分の宣言子から次の宣言子まで)を集め、`vector_of` がベクトルの型にする。型に影響する属性が無ければ従来の型(以前は None だった)。`ext_vector_type` `neon_vector_type`
`neon_polyvector_type` に引数が無いと `takes one argument`、関数宣言子の `vector_size` は `invalid vector element type`。評価器の `type_name_typed` も同じ属性を読み、
`sizeof(__attribute__((vector_size(8))) int)` と `__builtin_vectorelements(__attribute__((vector_size(8))) int)` が畳める。`var_i4`(31)は x86 GNU で 8 → 31(6 設定とも)、`var_i5`(12)は 2 → 12。

**T5 拡張の報告順**: `p ?: ({ … })` の省略された中辺は clang が `:` で(第 3 の被演算子を読む前に)報告するが、Orion は規則が還元される文の式の後だった。`gnu_colon` / `gnu_case_range`
の空の規則(`pipeline.py`)で `:` を読んだ直後に出す。`case 1 ... 2: return ({…});` の `...` も同じ。`var_i7`(22)は厳密で 5 → 22、`var_i5b`(n12 と v11)は 0 → 2。

**T6 仮引数の暗黙の `int` と `f(void) {…}`**: `f(*p)` `f(x[3])` `int h(f(void))` `typeof(*pa) t;`(厳密モードでは `typeof` は識別子)のように、仮引数が指定子無しの宣言子で始まると、clang は**宣言子の名前**で
`type specifier missing, defaults to 'int'` を出す(`pipeline.parameter_without_specifiers`)。`f(void) { … }` はキーワードを K&R の仮引数名とみなしていて `void` の位置に出していた
(`_KR_NOT_NAMES`)。`var_i6`(29)は厳密で 17 → 29(GNU は 20 → 29)。

**残り(直していない)**: ① `void f(void){ typedef long __NSConstantString; } __NSConstantString z;`(関数の本体の後ろの 1 語目を読むとき、関数のスコープがまだ構文解析器の積に残っていて、局所の typedef を宣言済みと
見てしまう。`var_n` の `n28`)。② 厳密モードの `struct { __SVInt32_t m;` に続く宣言子のない構造体(`field has sizeless type` が `declaration does not declare anything` より後に出る)。
③ `__SVInt32_t t = {0};` などのブロック内の波括弧の初期化は clang が受理するのでそのまま。④ SVE の `__builtin_shufflevector` / `__builtin_convertvector` の診断、`__builtin_elementwise_fma`、
bf16 の定数の厳密な丸め。⑤ メッセージ中の型名: clang は typedef 名を付けて `'v4' (vector of 4 'int' values)` と書くが、Orion は属性の綴りだけを書く(位置と受理は同じ)。

#### 12.22.9 担当 U の項目(組込み関数の呼び出しの型・ベクトルの式の型・`__builtin_bit_cast`・GNU の畳み込みで決まるビットフィールドの幅・ベクトルの初期化子・位置)

正解役は clang 18.1.8(x86_64 / arm(`arm-linux-gnueabihf`)/ aarch64 の linux、`-std=c17 -nostdinc`。GNU モードは `-fgnu-keywords`、
厳密モードは `-pedantic-errors`)。**`GRAPH_SCHEMA_VERSION` は 19 → 20**: 組込み関数の呼び出しの値の型が分かるようになり、受理していた入力のグラフが
変わるため(`__typeof__(__builtin_…(…))` が Unresolved でなくなる、ベクトルを制御式とする `_Generic` の選択が決まる、など)。テストは
`tests/graph/test_c_audit9_u.py`(376 例 × 3 目標 × 2 モード)、`tests/conformance/c_pedantic/a9u_*.c`(216 件)、
`tests/conformance/c_cases/a9u_*.c`(2 件)。変種と道具は `C:/tmp/mu9/`(`var/`、`run.py`: 受理か拒否か + 最初のエラーの位置、`gen_all.py`: 全組込み関数の探査)。

**F1 組込み関数の呼び出しの型**(担当 N の守り「この整数定数式の値は Orion には分からない」が clang の受理する入力で出ていた)。
- 原因: `sizeof` / `_Alignof` / `_Generic` の対象の型(`c_constant.type_of` と `c_types.expr_ft`)が、定数評価される組込み関数(Builtins.def の `E`)
  以外の呼び出しで分からなかった。規則: **呼び出しの型は、その組込み関数の暗黙の宣言の戻り値の型**(`builtin_declared_type`、担当 Q の型表。
  `_Float16`・ベクトル・SVE 型を含む)。型の検査を clang が手で行う組込み関数(`t`)は Sema の規則で決める(`c_types.builtin_call_ft`):
  分類(`__builtin_isnan` など)と `__builtin_classify_type` `__builtin_constant_p` `__builtin_dump_struct` は int、`__builtin_isfpclass` はベクトルの実引数なら
  `GetSignedVectorType`、`__builtin_*_overflow` と `__builtin_is_aligned` は `_Bool`、`__builtin_launder` `__builtin_align_up/down` `__builtin_annotation`
  `__builtin_nondeterministic_value` `__builtin_preserve_access_index` は実引数の型、`__builtin_addressof` はそのポインタ、`__builtin_complex` は複素数型、
  elementwise は実引数の通常の単項変換(2 つなら通常の算術変換)後の型、reduce はベクトルの要素型、`__builtin_shufflevector` は添字の数の要素のベクトル
  (数が同じなら第 1 引数の型)、`__builtin_nontemporal_load` と ARM の `ldrex` / `ldaex` は指す先の型、`strex` / `stlex` は int、AArch64 の MTE は
  `irg` `addg` `ldg` が第 1 引数の型・`gmi` が int・`subp` が long long・`stg` が void、`__builtin_LINE` / `__builtin_COLUMN` は unsigned int、
  `__builtin_FILE` / `__builtin_FILE_NAME` / `__builtin_FUNCTION` は `char *`、`__scoped_atomic_*` は対応する `__atomic_*` と同じ。
  `c_constant_builtins.result_type` は型検査が手作業の組込み関数の型文字列を使わない(`__builtin_complex` の `v.` で `sizeof` が 1 だった)。
- **ベクトルの式の型**: 単項 `+ - ~` はそのまま、ext ベクトルの `!` と比較は `GetSignedVectorType`(要素と同じ大きさの符号付き整数。試す順が ext ベクトルは
  char・short・int・__int128・long・long long、他は __int128・long long・long・int・short・char なので、**32 ビット ARM では float のベクトルの比較は long の
  ベクトル**)、スカラとの二項演算はベクトルの型、シフトは左辺、添字は要素型、ext ベクトルの成分(`xyzw` `rgba` `sN` `hi` `lo` `even` `odd`。1 成分は要素型、
  `hi` などは半分(切り上げ))。`_Generic` の制御式がベクトルでも選ぶ(gcc と ext のベクトルは形が同じなら適合)。
- 評価器の `type_of` は自分の ctype で分からない式を完全型から求める(`ct_of_ft`。ベクトルは大きさと要素の ctype)。ベクトルの演算は完全型を優先する。
  `_Alignof(e.x)` は型の整列。`__builtin_isfpclass` は実浮動小数点の要素のベクトルを受け付ける(他の分類は受け付けない。clang 18 で確認)。
- **`__builtin_bit_cast(T, e)`**(C でも clang のキーワード。以前は `unexpected 'int'`): 構文(`BuiltinExpression`)、型 `T`、大きさが違えば
  `__builtin_bit_cast source size does not equal destination size (S vs D)`(組込みの位置。実引数の配列は先頭へのポインタとして測る)、値は整数と
  binary16/32/64 の浮動小数点のバイト列の読み替え(ターゲットはリトルエンディアン)。整数定数式ではない(GNU の畳み込み)。畳めないときの注記は組込みの位置。
- 測定(`gen_all.py`): 目標ごとに clang の知る全組込み関数について、宣言の型から引数を作り(整数定数式が要る引数は 0・4・1・8 … と clang の範囲の注記から選び、
  NEON の型コードは 0〜63 を試す)、`enum { E = sizeof(CALL) }; _Static_assert(E == <clang の値>, "");` を GNU モードで比べた。clang が受理する探査
  (x86 2,758 / arm 1,808 / aarch64 1,811)での **守りの発火は 2,632 / 1,677 / 1,685 → 0 / 0 / 0**。全体の一致は下の表。
- 残り(この項の外。clang が拒否し Orion が受理): AMX のタイル引数の重複 `tile arguments must refer to different tiles`(8)、
  `__builtin___CFStringMakeConstantString` の引数、`__builtin_expect_with_probability` の確率、`__builtin_function_start` の引数、aarch64 の
  `__builtin_setjmp` / `__builtin_longjmp`。arm の NEON の bf16 ベクトルの引数 6 件(`__bf16 is not supported on this target`、arm の `__bf16` の扱い)と
  型の違う NEON の引数 2 件の位置。aarch64 の SVE 型の引数を持つ関数(`SVE vector type … cannot be used in a target without sve`)は clang の拒否、Orion も拒否。

**S3 キーワードの組込み関数を宣言する名前**: clang の字句解析でキーワードの組込み(`__builtin_va_arg` `__builtin_offsetof` `__builtin_types_compatible_p`
`__builtin_choose_expr` `__builtin_convertvector` `__builtin_bit_cast` `__builtin_vectorelements` `__builtin_LINE` `__builtin_FILE` `__builtin_FUNCTION`
`__builtin_COLUMN` `__builtin_FILE_NAME` `__builtin_available` `__builtin_omp_required_simd_align`)は名前として宣言できない。宣言子は
`expected identifier or '('`、引数は `invalid parameter name: 'X' is a keyword`(括弧の中の宣言子なら `expected ')'`)、メンバは
`expected member name or ';' after declaration specifiers`、列挙子は `expected identifier`(すべてその名前の位置)。`__builtin_source_location`
(C++)・`__builtin_FUNCSIG`(MS)・`__builtin_astype`(OpenCL)は C では未知の組込み(キーワードの表から外した)。

**B1 B2 ビットフィールドの幅**: 原因は「型の幅を超える」の検査が `check_member` で厳密な整数定数式の値だけを見ていたこと。規則: clang の `VerifyBitField` の
順に、幅の式の検査の後(`hold` / `release`)、整数定数式か(GNU の畳み込みの拡張の診断を含む)→ 負 → 名前付きの 0 → **GNU の畳み込みで得た値で**型の幅を超える。
`int a : (0, 33)`・`const int k = 33; … : k`・`(struct { int x; }){9}.x`・文の式・共用体・列挙型・`_Bool`・`long long : ({65;})` が誤って受理されていた(B1)。
厳密モードの `char a : (int)(float)9.0` は GNU の畳み込みの拡張(1:21)が先(B2)。
**B3**: 関数の中の `static int a[({ 2; })];` の「可変長配列を定数の配列に畳んだ」(と静的な記憶域の VLA の誤り)は宣言子全体についての診断で、宣言子を
読み終えてから出る(`fix_variably_modified` の対象を宣言子にした)ので、厳密モードでは境界の中の文の式の拡張(2:17)が先。

**QO ベクトルの初期化子・アドレス・位置**:
- 整数にしたアドレスを浮動小数点の型へ変換する演算(`(long)&g + 1.0f16`・`+ 1.0`)、アドレスを含むベクトル(`(v2si)(long long)&g`、`(v2ll){ (long long)&g, 0 }`)
  は定数でない(`constant_kind` / `converted_kind`)。
- 静的なベクトルの波括弧の中に定数でない要素があれば、**誤りの位置はそのベクトルの `{`**(clang はベクトルの InitListExpr をまとめて評価する。構造体や配列の
  中のベクトル、複合リテラルも同じ)。
- 評価器はベクトルを配列と同じ集成体として畳む(波括弧の省略を含む)。`((struct { v4si v; int k; }){ { 1, 2 }, 9 }).k` は clang と同じく GNU で畳める。
  ベクトルの要素は読まない(clang 18 の評価器: 添字の位置に注記)。共用体の有効でないメンバの読み出しは clang の注記(式の先頭)。
- 位置: clang の `getBeginLoc` は後置式(添字・メンバ・呼び出し・後置 `++`)では基の式の始まりで、基が括弧なら外側の `(`(`((v4si){…})[2]` は 4:12)。
  添字の `getExprLoc` も基が括弧ならその `(`。
- 残り(項目の外): ファイル有効範囲の複合リテラルの初期化子の定数性(`((struct { int a; }){ g }).a` を列挙子に書くと clang は `g` の
  `initializer element is not a compile-time constant` が先)、gcc ベクトルへの `.x`(`member reference base type … is not a structure or union`)。

**X lvalue を包む式の読み出しの位置**: `__extension__ x`・`_Generic(…, T: x)`・`__builtin_choose_expr(1, x, …)` は lvalue で、読み出し(lvalue から rvalue への
変換)はその式のもの。読めない注記はその式の始まりに移し、括弧の範囲は外側の文脈のもの(`if (…)` などの括弧と呼び出しの括弧は ParenExpr でない)。
`({ if (__extension__ (p)) ; 3; })` は 3:21、`enum { B = __extension__ (p) };` は 2:14。`__builtin_source_location()` は上の S3 のとおり未知の組込み。

**確認**: `check_c_cases`(215 件: match 170・clang-rejects 45)、`check_c_pedantic`(3,424 ファイル・差異 0)、`check_c_graph`(不一致 0)、
`check_c_target_builtins`(差異 0)、監査 159 件(158 一致、`df06_cond_def_forms.c` は統合版と同じ)、検査役の変種の全集合(L M N O P Q S CK Q6x Q6a Q6b、
3 目標)で統合版より悪くなったもの 0(N の `s14_bitfield.c` 厳密が良くなった)。pytest 5,240 passed・1 skipped。

**一致数**(変更前 `fc97cf5` → 変更後。GNU / 厳密、x86-64・arm・aarch64 は同じ数)

| 変種 | 変更前 | 変更後 |
|---|---|---|
| var/f1(217: 31 の式 × 7 つの文脈 — 列挙子・静的表明・配列の境界・case・ビットフィールド・`_Generic`・`_Alignof`) | 400 / 1,302(3 目標 × 2 モードの合計) | 1,302 / 1,302 |
| var/b・b3(58) | GNU 43・厳密 39 | 58・58 |
| var/qo(32) | GNU 8〜9・厳密 8〜9 | 30・30(残りは上の 2 件) |
| var/x + 検査役の e/h29 h30 k1 k2 k4(27) | GNU 5・厳密 16(x86) | 27・27 |
| var/s3(34)・var/bc(10、x86 GNU / 厳密) | — | 34・34 / 10・10(arm の `bc_3` は 32 ビットで配列が大きすぎるという別の誤り) |
| 検査役の nn(273、x86 GNU) | 143 | 273 |
| 全組込み関数の探査(x86 2,814 / arm 2,026 / aarch64 10,398) | 170 / 337 / 418 | 2,803 / 2,015 / 10,391 |

## 13. 寛容モード(構文エラーのあるファイル)(2026-12-08 追記)

エディタで開いているファイルは書きかけが普通なので、構文エラーが 1 つあるだけでファイル全体が失敗する(従来の `[FAIL] x.c:2:28: unexpected ';'`)のでは使えない。
**寛容モード**は、解析できない所だけを飛ばして残りを全部出し、飛ばした所を `Error` ノードと `graph.graph["errors"]` に残す。
`graph` / `list` / `analyze` とエンジンの既定。`--strict`(エンジンは `initialize` の `strict`)で従来どおり最初のエラーで失敗する。`parse` コマンドと
`analyze_c_unit` の既定(`tolerant=False`)・既存の検査ツールは厳密のまま。**エラーの無いファイルは厳密モードと完全に同じグラフ**になる(ノード・辺・属性とも。`errors` は `[]`)。

### 13.1 方式: 切り出して解析し直す(`languages/c/recovery.py`)

文法の生成規則と LALR の表は変えない。パーサ本体に `error` 規則を足すと、スコープ管理(typedef 名の分類)と字句の分類が壊れるため、前処理後のトークン列に対して次を行う。

1. 字句解析と `__attribute__` などの正規化(`system_headers.header_tokens`)を**ファイル全体で 1 度だけ**行い、トークン列を持つ。字句エラー(不正な文字、不正な数値、閉じていない `/*`)は
   記録して次へ進む(段 `lex`、粒度 `token`)。
2. 通常どおり解析する。トークンの供給側(`tokens_for_parse`)は、**最上位の宣言の先頭**ごとにパーサのスタックとファイルスコープ(typedef 名・プロトタイプの記録など。
   書き込みを記録する `JournaledDict` / `JournaledSet`)の**検査点**を取る。失敗したら、失敗位置を含む最上位の宣言の検査点から再開する(PLY の解析ループを同じ表で自前で回す)ので、
   **失敗位置より前の字句解析・前処理・解析はやり直さない**。成功したらそのまま(厳密モードと同じ木)。
3. 位置 E で失敗したときの直し方(上から順に、効いたところで止める):
   1. **未知の型名**: E の手前の識別子(最大 4 つ)を 1 つずつ typedef 名と仮定して、その宣言を解析し直す。E より先まで進めば採用し、以後そのファイルでは
      その名前を(局所の宣言に隠されない限り)typedef 名として分類する。`uint8_t x;`(ヘッダが見つからない)、`(foo_t *)q`、`foo_t *p = …;` が対象。型の宣言子
      (`int c` の `c`)・メンバ名は仮定しない。仮定した名前は最初の使用位置に `assumed_type: true` の Error(段 `parse`、粒度 `token`、メッセージ
      `assumed type name 'x'`)として残り、`graph.graph["assumed_types"]` にも入る。型が仮定で足りないとき(宣言の別の所が壊れているとき)は次へ進む。
   2. **関数の本体の中**: E を含む**最小の文**だけを空文 `;` に置き換えて解析し直す(粒度 `statement`)。文は同じ括弧の深さの `;` か、釣り合った `{…}` まで
      (`if … else …` と `do … while` は 1 つの文)。E が `if` / `else` / `for` / `while` / `switch` / `do` / ラベル / `case` の**本体の文**の中なら、その本体の文だけを置き換える
      (`for (…) 壊れた文;` の `for` は残る)。E が制御文の見出しの括弧の中なら見出し `if (…)` だけを置き換え、本体の文は普通の文として残る(`else` が残れば次の失敗で
      `else` だけを置き換える)。E が `else` の前に対応する `if` が無い迷子の `else` なら、その 1 語だけを置き換える。`if if (…)` のように制御キーワードの直後が `(` でない、
      または `int if (…)` / `x = while (…)` のように括弧の無い書きかけの語の並びの直後に文のキーワード(`if` `for` `while` `switch` `do` `return` `goto` `break` `continue`)が来るときは、
      その手前の語だけを置き換えてキーワード以降を残す。行頭の E で、直前の文が `;` で終わっていないときは、その直前の文だけを置き換える(`;` の欠落)。同じ関数でまた失敗したら、
      置き換え済みの文を含む範囲、さらに外側の複合文(粒度 `block`)へ広げ、最後は本体の中身全体を `;` 1 つにする(粒度 `body`。シグネチャは残るので、他の関数からの呼び出しは解決できる)。
      同じ関数で 12 回を超えたら本体全体へ飛ぶ。
   3. それ以外(関数の頭、構造体・変数の宣言、関数ではない宣言)は**宣言全体を取り除く**(粒度 `declaration`)。
   4. **括弧が釣り合わないとき**: 宣言の終わりを波括弧の深さで求められない(閉じ `}` の欠落、ファイルが途中で切れた)ときは、元のソースで**桁 1 から始まる**トークンのうち
      型・記憶域のキーワード、既知の typedef 名、または `識別子 [*] 識別子 ( ; = [ ,` で始まる行を次の最上位の宣言の始まりとみなし、そこまでを 1 つの壊れた範囲にする。関数なら
      シグネチャは残して本体を `{ ; }` で閉じる。ファイル末尾で切れているときは、切れる前の完結した宣言をすべて残す。最上位で宣言として始められないトークン(余分な `}`、関数の外に出た
      `return` …)は、次の宣言の始まりまでを取り除く。
4. 置き換え・取り除いたトークンは**元の位置(オフセット)を持ったまま**なので、残りのノードの位置・ID・属性は厳密モードと同じになる。置き換えの `;` はパーサの上では空の
   `ExpressionStatement` で、後処理で `error` の番号を付ける(範囲全体の位置を持たせる)。
5. **上限**: 解析し直しは 1 ファイル 1000 回、または最初の失敗までの所要時間(字句解析 + 解析)の 20 倍か 30 秒の長いほう。超えたら以後は粗く(関数は本体全体、他は宣言単位)取り除いて必ず終わる。

**前処理**(組込みの前処理系だけ。外部の `gcc` / `clang -E` は最初のエラーで止まるので、寛容モードでも失敗する): 見つからない `#include`、`#error`、壊れた指令、閉じていない `#if`・
コメント・文字列は、`Preprocessor(tolerant=True)` が診断として記録して続行し、段 `preprocess` の Error になる(位置はその行。粒度 `statement`)。見つからないヘッダの宣言は後の
未知の型の仮定で補われる。引数の数が合わない・閉じていない関数形式マクロの呼び出しは、名前と読み込んだ引数ごと**呼び出し全体を取り除く**(GNU cpp は名前を残すが、寛容モードでは
その呼び出しの行を空にしたのと同じにする。Error の範囲は呼び出しの始まりの行から)。

### 13.2 グラフ

| 場所 | 内容 |
|---|---|
| ノード `Error` | `file` `line` `col` `end_line` `end_col`(範囲)、`stage`(`preprocess` / `lex` / `parse`)、`granularity`(`statement` / `block` / `body` / `declaration` / `token`)、`message`(エラーの文)、`spelling`(元ソースの綴り。範囲の行)、`function`(関数の中なら名前)。`text` / `src_text` は他のノードと同じ |
| 文・ブロック・本体の Error | その関数の **cfg の中で元の文の位置に通過ノード**として入る(`entry → Error → …`)。AST では文として木に入る。ID は `path::関数@error#k`(**関数の番号 `#n` とは別の数え方**。Error を取り除くと、残りのノードの ID は厳密モードで同じ文を空文にしたときの ID と同じ) |
| 宣言・字句・前処理・型の仮定の Error | cfg には入らず、ファイルノードの AST の子(`decl`)。ID は `path::@error#k` |
| Func | エラーを含む関数に `partial: true`(エラーの無い関数にこの属性は無い) |
| `graph.graph["errors"]` | Error ごとの `{id, file, line, col, end_line, end_col, stage, granularity, message, spelling, function}`(位置の順)。プロジェクトの結合では和集合(`unit` つき) |
| `graph.graph["assumed_types"]` | 未知の型として仮定した名前 `{name, file, line, col}`(最初の使用位置。プロジェクトの結合では名前ごとに 1 件)。同じものが `assumed_type: true` の Error としても `errors` に入る |
| `GRAPH_SCHEMA_VERSION` | 寛容モードで 6 → 7、Error の ID の規則(`#n` から `@error#k`)と `location_fallbacks` を Error が増やさないこと・仮定した型名の位置の記録で 8(キャッシュは作り直し。寛容モードかどうかはキャッシュのキーに入る) |

フローチャート(json / mermaid / dot / svg の全部)では Error ノードが型 `error`(点線の枠・赤系)、ラベル `解析できない範囲（行 a–b）`、`detail` にエラーの文と段・粒度で出る。
`list --kind errors` は Error ごとの行(`name` = エラーの文、`stage` `granularity` `end_line` `end_col` `function` `spelling` の列)。`list --kind functions` には `partial` 列が付く。
`--kind all` に `errors` は含めない。

### 13.3 CLI とエンジン

- `graph` `list` `analyze` は既定で寛容モード: エラーがあれば標準エラーに `[WARN] file:line:col: message (stage, granularity[, in 関数])` と、仮定した型名の警告を出し、終了コードは 0。
  `--strict` で `[FAIL]` と終了コード 1(従来)。
- エンジン: `initialize` の `strict`(既定 false)。`document/symbols` の結果は従来の配列のまま、応答の外側に `errors`(Error の配列)を付ける。`document/errors`(`{file}` →
  `{errors, assumedTypes}`)、`graph/build` の図に `errors` と警告 1 件、`workspace/analyze` の結果にファイルごとの `errors`、`workspace/list` の結果に `errors` が付く。
  壊れたファイルでも他のメソッドは結果を返す。

### 13.4 検証(`tools/conformance/check_c_recovery.py`、基準は `tools/conformance/recovery_equiv.py`)

コーパスは `check_c_graph.py` と同じ(zlib・Lua・c-testsuite・Tri-View のサンプル。Clang が受理するもの)で、`.c` から組込みの前処理系で解析する。壊したファイルは作業フォルダ
(既定 `C:/tmp/orion-recovery2`、コーパスの複製)にだけ作る。1 件ごとに JSON 行を残し、再開できる(`--resume`)。1 プロセスで直列に動かす。

**同値性の基準(R2・R3・R5 の全件)**: 寛容モードが報告した Error の範囲を、同じ壊れたファイルの上で寛容モードが置き換えたとおりに書き換える
(行数と他のトークンの位置は変えない)。そのファイルを**厳密モード**で解析できなければ不合格。厳密モードのグラフが寛容モードのグラフと、下に挙げる除外を除いて
全ノード・全辺・全属性で同一でなければ不合格。これで「切り出した範囲の外は、残した部分だけから決まる正しいグラフである」ことを、壊した関数の中も含めて全件で確かめる。

| 範囲の種類 | 書き換え |
|---|---|
| 文・ブロック(`statement` / `block`) | 範囲の先頭の 1 文字を `;` にし、残りを空白にする |
| 本体(`body`) | 同じ。閉じていない本体は、範囲の最後の 1 文字を `}` にする(範囲が 1 文字で後ろが空白だけなら、その後ろに `}` を足す) |
| 宣言・字句(`declaration` / `lex`) | 範囲を空白にする |
| 前処理(`preprocess`) | その行を空行にする。展開できないマクロ呼び出しは、名前から閉じ括弧(閉じなければファイルの終わり)まで空白にする。閉じていない `#if` はファイルの後ろに `#endif` を足す |
| 仮定した型名(`assumed_type`) | その名前を `typedef int NAME;` と宣言した、`-include` で強制的に読むヘッダを足す(壊れたファイルの行は増えない) |
| マクロの展開の中(Error ノードの `from_macro` がある) | ファイルの文字では書けないので、前処理後の本文(同じ長さ)に同じ書き換えをして、それを厳密に解析する |

空白にするとき、改行と前処理の指令の行(`#if` `#define` …。切り出した範囲の中でも前処理系は処理している)は残す。

**除外(`recovery_equiv.IGNORED`。これだけ)**:

1. `Error` ノードと、その辺。cfg の `a → Error → b` は `a → b`(属性は a からの辺のもの。a からが単なる `flow` なら Error からの辺のもの。厳密モードでは空文 `;` にノードが無い)。
   Block の子としての Error の辺は取り除き、残りの子の `index` は取り除いた分だけ詰める。
2. Func の属性 `partial`。
3. `graph.graph` の `errors` と `assumed_types`。
4. 壊れたソースの文字を持つ `text` / `src_text` / `src_text_exact` と、式の綴りそのものである `name` / `callee_name`: Error の範囲の始まりを含むノードだけ(その文字は書き換え後と違うのが正しい)。
5. 閉じていない `#if` があるとき、ファイルノードの `inactive_regions`(書き換えたファイルの `#endif` の行の分だけ違う)。
6. 仮定した型名: 寛容モードの未解決の型ノード `?type:NAME` と、厳密モード側の強制ヘッダの `typedef` を同じ名前 `ASSUMED:NAME` に揃えて(ノードの属性は見ず、辺だけ比べる)、強制ヘッダのそれ以外のノード・辺・`files` の項目は除く。残った文が使わない仮定した名前(使いみちが切った範囲の中だけ)の節点は、辺が無いので除く。関数ポインタの IR(`fp_ir`)の引数の型の種別は、仮定した型名で寛容モード `?`・`typedef int` の厳密モード `I` になるので、型名の仮定があるときは `?` にそろえる。

Error の ID は関数の番号 `#n` を使わないので(§13.2)、ID の読み替えは要らない。

| 検査 | 内容 |
|---|---|
| R1 | Clang が受理する全ファイルで、寛容モードのグラフが厳密モードと全ノード・全辺・全属性で同一、`errors` 0 件 |
| R2 | 1 つの関数の本体に、括弧の釣り合いと行数を変えない壊し方(12 種)を 1 つ。例外 0、同値性、(a) エラーの範囲が壊した位置に届く(100%)、(b) 範囲が壊した位置を含む最小の文(元ファイルのグラフの Block / Sel / Loop / Label の子の文・宣言のうち、壊した位置を含む最小のもの)を超えた件数を数えて分類する、壊した関数の外に出た範囲 0 件、壊した関数の消失 0 件。壊した文以外の文の cfg が残る割合も出す |
| R3 | 括弧の崩れ: `}` `)` `{` `(` の削除、`}` `)` の挿入、任意のトークンでの切断。例外 0・時間内、同値性、Clang の回復(`-ast-dump=json`)が壊した位置より後に拾った関数(名前と行)を全部拾う |
| R4 | システムヘッダの `#include <…>` を消した zlib とサンプル。**同じヘッダの無いファイルを Clang に通した回復が拾う関数定義を全部拾う**(取りこぼし 0)。元ファイルとの関数一覧の比較は参考値。`R4b` は `<limits.h>` だけ残した版 |
| R5 | 正しいファイルを 1 トークンずつ増やした全ての途中状態: 例外 0・時間内・同値性 |

旧基準(寛容モードの結果を壊す前の元ファイルの結果と比べる)は参考値として出力に残す(`ref_outside_differences` と属性別の内訳、`ref_before_differences`、R4 の `ref_missing_functions`)。
比べる相手が誤っていた: 切り出した文の中身から決まる属性(`address_taken`、関数ポインタの候補 `indirect`、`Call.resolved`、組込み関数の最初の使用位置)は、切り出せば変わるのが正しい。
R4 の元ファイルとの差は、`<limits.h>` を消すと `UINT_MAX` が未定義になり `#if` の枝が変わる前処理の正しい動作である。

**測定結果(2026-12-09、種 20261208、組込みの前処理系、1 プロセスで直列。最終行の原文は `C:/tmp/orion-recovery2/final.out`)**

| 検査 | 規模 | 結果 |
|---|---|---|
| R1 | Clang が受理する 282 ファイル(ノード 258,222・辺 493,833) | 厳密モードと全ノード・全辺・全属性で同一、errors 0 件、例外 0 |
| R2 | 3,000 件(12 種の壊し方)。うち 517 件は壊しても厳密に解析できる(切り出さない)。切り出した 2,483 件のうち 8 件は型名の仮定あり | 同値性: 厳密に解析できない 0・書き戻せない 0・グラフの不一致 0(全件、壊した関数の中を含む)。(a) エラーの範囲が壊した位置に届かない 0、範囲が壊した関数の外に出た 0、壊した関数の消失 0、時間超過 0(最大 8.3 秒)。(b) 範囲が「壊した位置を含む最小の文」を超えたもの 47 件(下記)。壊した文以外の文の cfg が残る割合 33,580 / 33,811 = 99.32% |
| R3 | 2,000 件(`}` `)` `{` `(` の削除・`}` `)` の挿入・任意のトークンでの切断) | 同値性: 厳密に解析できない 0・書き戻せない 0・不一致 0。例外 0、時間超過 0(最大 7.5 秒)、Clang の回復が壊した位置より後に拾った関数 3,278 件のうち Orion が拾えなかった 0 件(Orion だけが拾えた 689 件) |
| R4 | zlib とサンプルの 28 ファイル、システムヘッダの `#include <…>` を全部消した版 | **同じヘッダの無いファイルを Clang の回復に通すと拾える関数定義 241 を全部拾う**(取りこぼし 0、仮定した型名 46・16 ファイル)。`R4b`(`<limits.h>` だけ残した版)は 244 / 244 |
| R5 | 25 ファイルの 10,230 状態(1 トークンずつ増やした全ての途中状態、9,898 状態はエラーあり) | 同値性: 厳密に解析できない 0・書き戻せない 0・不一致 0。例外 0、時間超過 0(最大 1.2 秒) |

同値性の検査のうち、Error の範囲がマクロの展開にかかるもの・字句エラー(前処理の後に見つかるので、ファイルの文字を空白にすると手前のマクロの展開が変わりうる)・Error の範囲にマクロ名がある
ものは前処理後の本文で書き換えた(R2 530 件、R3 49 件、R5 3,662 状態)。他はファイルの文字で書き換えた。文字が 1 つも残らない(厳密モードが空の翻訳単位を受け付けない)ものは、寛容モードのグラフにそのファイルの宣言が無いことで代えた
(R3 195 件、R5 72 状態)。

**旧基準の参考値**(寛容モードの結果を壊す前の元ファイルの結果と比べる。誤った基準なので合否には使わない)

- R2: 壊した関数の外の不一致 13 件(旧実装では 17 件)。属性別の件数: `indirect` 3、`reason` 2、`address_taken` 2、位置・マクロ関連(`col` `line` `end_line` `spelling_*` `macro_calls` `macro_stack` `from_macro` `src_text`)。切った文の中身(`&x`・関数ポインタの代入・組込み関数の最初の使用)から決まる値で、
  その文を空にしたファイルの厳密な結果と一致する(上の同値性)。
- R3: 壊した位置より前の宣言の不一致 42 件(旧実装と同数)。`Call.resolved` 17、`address_taken` 14、`indirect` 11、`reason` 2。
- R4: 元ファイルとの関数一覧の比較は 244 のうち 241(`crc32.c` の `byte_swap` `crc_word` `crc_word_big` が無い)。`<limits.h>` を消すと `UINT_MAX` が未定義になって `#if` の枝が変わり、前処理でこの 3 関数が消える(Clang も同じ前処理後の本文では拾わない)。`<limits.h>` を残した R4b は 244 / 244。

**R2(b) 範囲が最小の文を超えた 47 件の内訳**(`R2.jsonl` の `exceeded`): 粒度は文 43・本体 3・ブロック 1。超えた向きは手前 23・後ろ 15・両方 9。最小の文の種類は `if` 14・ブロック 9・呼び出し 6・`return` などの `Jump` 5・ループ 4・式 4・宣言 4・ラベル 1。
壊し方は `swap_tokens` 12・`insert_else` 8・`double_token` 8・`delete_token` 7・`delete_semicolon` 6・`identifier_to_keyword` 5・`insert_operator` 1。調べた代表例(R2:87・88・275・1677)では、文の終わりを決める `;` や `)` や `{` `}` の位置が壊れて、文の終わりが求まらず、
次の `;` まで(`if … else` の連なりや `else return (…) {` のような波括弧の前の文)を 1 つの文とみなすこと。壊れたのが `if` / `for` の見出しなら見出しだけ、本体の文なら本体の文だけを切る実装にしてあるが、
括弧が崩れた見出し(`for` の `;` の欠落・`if (…) {` の `)` の欠落)と、文の途中にキーワードが入って後続の文と区別がつかないものは、その文全体になる。範囲が壊した関数の外に出たものは 0 件。

**R2 で壊した文以外の文が残らなかった 231 文(78 件)**: 同じ原因で最小の文を超えた範囲に含まれた文(`if (…) A else B` の見出しが壊れて `B` も一緒に落ちるなど)。1 件で落ちた文は 1 文 51 件・2 文 14 件・3 文 9 件・4 文以上 4 件。壊し方は `swap_tokens` 17・`insert_else` 16・`double_token` 13・`identifier_to_keyword` 10・
`delete_token` 10・`delete_semicolon` 7・`insert_type` 4・`insert_operator` 1。

#### 12.22.10 担当 V の項目(警告を昇格する pragma の漏れ・`-Wgnu-folding-constant` の群・ライブラリ関数の再宣言・`-Wreturn-type` と文の式・`-Wpointer-sign` のベクトルと enum・ハードフロートの ARM)

正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
`GRAPH_SCHEMA_VERSION` はそのまま(19。到達性だけの辺 `alt_edges` を足したが、グラフの辺・属性は変わらない)。テストは `tests/graph/test_c_audit9_v.py`(27 件。clang の判定を埋め込んだ
実測の表 約 270 本 × GNU / 厳密)。変種は `C:/tmp/mv9/var`(`tgt.py` で 3 ターゲット × 2 モード、clang の判定付き)。

**診断 → 群の目録(P1)**。Orion が出す診断で clang が警告・拡張として出すものを数えた: 意味検査の `reject(pedantic=True)` 21 箇所と `type_reject` の
`default` / `ext` / `pedantic` 36 箇所(`c_checks` `c_decls` `c_types` `c_builder`)、構文の `require_gnu` 29 箇所(拡張の種類 24: `PARSER_FLAGS`)、`pedantic_error` /
`default_error` 5 箇所、`-Wstrict-prototypes` 1 箇所。メッセージの表 `DIAGNOSTICS` は 40 → **48**、群の表 `GROUPS` は 53 → **58**(異なる clang の群 57)。
実測は、clang の警告になる診断 97 通りを 1 つずつ `clang -pedantic`(出た群の名前)と `-Werror=pedantic|gnu|all|extra|conversion|most`(含む群)で測り、Orion の
診断の群と比べた(`C:/tmp/mv9/trigrun.py`): 82 通りが群も `-Wpedantic` / `-Wgnu` に含まれるかも一致、10 通りは昇格する pragma が無ければ Orion は出さない
(`-Wdivision-by-zero` `-Wshift-count-*` `-Wreturn-type` の終端などは §12.22.5。このセッションで足したのは下の P4・implicit-int・`missing-declarations`)、
5 通りは Orion の最初のメッセージが clang の 2 番目のもの(`struct { int; }` など)、clang の群が無い拡張(`plain '_Complex'`、VLA の初期化)。
**漏れていたもの**: `excess elements in … initializer` と `too many braces around scalar initializer`(群 `-Wexcess-initializers` `-Wmany-braces-around-scalar-init`。
どれにも入らない: `-Wpedantic` に入れていたのを直した)、`struct|union without named members`(`-Wgnu-empty-struct`)、`ISO C does not support '++'/'--' on
complex integer type`(`-Wpedantic` だけ。`-Wgnu-complex-integer` ではない)、`declaration does not declare anything`(`-Wmissing-declarations`。GNU モードの
`int;` も `error` で拒否、厳密モードは `ignored` で受理)、implicit int(`-Wimplicit-int`、DefaultError: ⊂ `-Wimplicit` ⊂ `-Wall` `-Wmost`。`ignored` ならそのまま `int` として読む
=厳密モードでも。`f(void) {…}` の `void` を K&R の未宣言の仮引数と読んでいた誤りも直した)。変種 `p1`(22 本。以前は 15 本が不一致 → 0)・`inv`(766: 97 通り × `error|ignored` ×
`-Wpedantic` `-Wgnu` `-Wall` と自分の群)・`ii`(21)。**検出しない警告**の一覧は §12.22.5 のまま(`-Wunused-*` `-Wdeprecated-non-prototype` `-Wmain`(`static main`)
`-Wpointer-to-int-cast` など。昇格すると clang がエラーにするが Orion は受理する)。

**P2 `-Wgnu-folding-constant` は `-Wpedantic` に入る**。ただし診断ごとに違う: `expression is not an integer constant expression; folding it to a constant is a
GNU extension`(ビットフィールドの幅・enum の値・`_Static_assert`・`case`)は `-Wpedantic` と `-Wgnu` の両方に入り、`variable length array folded to constant
array as an extension` は `-Wgnu` だけ(clang で両方を測った)。表の鍵は後者を `gnu-folding-constant:vla`(`:` の前が pragma で指す名前)とした。§12.22.5 の「含まない」を直した。
群の表の確認: 上の 97 通り × 群 7 つ(`pedantic gnu all extra conversion most everything`)と、`-Wimplicit` の変種で、`-Wgnu-flexible-array-initializer`、`-Wgnu-offsetof-extensions`
などの含まれ方が clang と一致(含まれ方の食い違いは `gnu-folding-constant` の 1 つだけだった)。変種 `p2`(72 本 × 2 モード)と `p3` の同種(以前は 8 本が不一致): 全一致。

**P3 `ignored "-Wgnu-folding-constant"`(`-Wpedantic` `-Wgnu`)の下の `_Static_assert((long)&g, "")`: 再現しなかった**。clang は GNU でも厳密でも受理し(`ignored` の下で
畳み込みの経路が変わる様子は測れなかった)、Orion も受理する。式 6 種 × 群 3 つ(`-Wgnu-folding-constant` `-Wpedantic` `-Wgnu`)× 重大度 3 つ + 別の 15 本(`p3`)と、検査側の攻撃入力
`ck9f/att/cc/d4*`(pragma の 11 本)は、x86-64 / AArch64 / ARM の GNU・厳密で全部 clang と一致(`-Wpedantic` の差は P2 で直った)。**残る差**: `(char *)0 + 1` を定数式で評価
した所の `arithmetic on a null pointer treated as a cast from integer to pointer is a GNU extension [-Wgnu-null-pointer-arithmetic]`(`+` の位置。5 本)。Orion はこの警告を持たない
(担当 U の静的な初期化子の定数の領域)。

**P4 `-Wincompatible-library-redeclaration` と `-Wbuiltin-requires-header`**(どちらも clang では既定で警告。昇格する pragma があるときだけ Orion が出す: `type_reject(…, "warning")`)。
- ライブラリ関数(`printf` `strlen` `abs` `malloc` `exit` …。`clang_builtin_decls.LIBRARY_*`)を、型が builtin の型と**型として両立しない**まま宣言・定義すると、名前の位置で
  `incompatible redeclaration of library function 'X'`。`const` の有無(`char *strcpy(char *, char *)`)も `printf()`(原型無し)も両立しない。同じ名前の 2 つ目の宣言は前の宣言と比べるので出ない
  (最初の 1 つだけ)。`static` は別の関数、ブロックの中の宣言は出る。期待する型は `__builtin_<名前>` の型(`GENERIC_ARITY`)、無い 42 個とstdio の FILE の 7 個は
  Builtins.def の LIBBUILTIN の型文字列(`clang_builtins.LIBRARY_SIGNATURES`)。Orion が型を知らないものは出さない。
- `fprintf` `vfprintf` `fscanf` `vfscanf` `fopen` `fread` `fwrite`(と `__builtin_fprintf` など)は、`FILE` を宣言する前は builtin の型が作れず
  `declaration of built-in function 'X' requires inclusion of the header <stdio.h>`(`static` は別の関数で出ない)。`FILE` の後は他のライブラリ関数と同じ。`setjmp` 系は出ない(型の
  不一致を許す属性)。
- 群はどちらも自分だけ(`-Wall` `-Wpedantic` に入らない)。変種 `p4`(48 本 × 2 モード): 全一致(以前は 24 本が不一致)。

**P5 `-Wreturn-type` と分岐の中の文の式**。`p ? ({ return 1; 0; }) : 0;` `p && ({ return 1; 0; });` で終端に届くのに、文の式の文を無条件に実行するものとして流れを作っていた
(`_Flow.place`)。`?:` `&&` `||` の被演算子の中の文の式(畳み込みで通る道が決まらないもの: `cond_gnu`)に対し、**飛ばす道**(その文の式に入る流れから、次の文の式の入口か持ち主の文へ)を
`alt_edges` に別に記録し、関数の終端の到達性(`reachable(skips=True)`、`analysis_warnings`)だけがこれを使う。CFG の辺(`preds` `branches`)と def-use(担当 N の `dataflow`、
`check_c_dataflow` GNU 900 関数 0 差)は今までどおり文の式の文を持ち主の前に鎖にして置く(最初に辺そのものを分岐にしたら GNU の dataflow が 146 関数ずれたので戻した)。
入れ子・両腕とも戻る場合(`p ? ({ return 1; 0; }) : ({ return 2; 0; });` は clang も警告しない)・`a ?: ({…})` も同じ。変種 `p5`(27 本): 全一致(以前は 11 本が不一致 → 0)。
**残る差**: 本体が空の `do { } while (p ? ({ return 1; 0; }) : 0);`(条件の入口の流れが捕捉のしるし `mark` で、飛ばす道の辺の元に出来ない。clang は `2:59`、Orion は受理)。
副産物: `a ?: ({…})` の厳密モードで、`?:` の拡張を `:` を読んだ所で報告する(clang は `({` の拡張より先に報告する)。

**S1 `-Wincompatible-pointer-types` と `-Wpointer-sign`(ベクトル・enum)**。clang の checkPointerTypesForAssignment は、符号付き整数表現を持つ指し先(ベクトルを含む)を
`getCorrespondingUnsignedType` で符号なしにして比べる。符号だけ違うベクトル(`v4 *` と `v4u *`)は `-Wpointer-sign`、`ext_vector_type` の符号付きは符号なしの**素のベクトル**になる
(`ext_vector_type` の符号なしとは型が違う: 同じ ext 同士でも `-Wincompatible-pointer-types`、ext の符号付き → gcc の符号なしは `-Wpointer-sign`)。enum は符号なしの値だけなら符号付き表現を持たず
(`enum E *` → `int *` は `-Wincompatible-pointer-types`)、符号付きの値を持つ enum は下の整数型に直して比べる。素の `char` のベクトルは ARM / AArch64(符号なし)ではそのまま。
変種 `s1`(165 本 = 33 例 × 重大度 5 通り、x86-64 / ARM / AArch64): 全一致(以前は 60 / 48 / 48 本が不一致)。

**S2 `ORION_CLANG_TARGET=arm-linux-gnueabihf` なのに musleabi の ARM を使っていた**。ARM の `gnueabihf` と `musleabi` は別の CPU・別のマクロ(`arm-linux-gnueabihf` の既定の CPU は arm1176jzf-s =
ARMv6KZ + VFP2): `__ARM_PCS_VFP` `__SOFTFP__` `__ARM_ARCH` `__ARM_FEATURE_*` `__THUMB_INTERWORK__`、不可分操作のインライン幅(`__atomic_always_lock_free(4, 0)` `__GCC_ATOMIC_*_LOCK_FREE`)、
`__bf16`(ARMTargetInfo::hasBFloat16Type = FPU があり `-mfloat-abi=soft` でない)。ビルトイン(`__builtin_arm_*`)・`__fp16` `_Float16`・型の配置は変わらない(clang で 30 通りを測った)。
**決めたこと**: 設計(プロファイルが ABI を決める)は変えず、**浮動小数点 ABI の違う ARM のためにプロファイルを 1 つ足した**。`builtin:arm-hf`(`tools/conformance/make_arm_hf_target.py`:
`builtin:arm` の型と `clang --target=arm-linux-gnueabihf` の定義済みマクロ・標準ごとの差。ヘッダは `builtin:arm` のもの: musl のヘッダにハードフロートで違うものは無い)。
`ORION_CLANG_TARGET` の三つ組の環境が `hf` で終わるとき(`gnueabihf` `musleabihf` `eabihf`)は `builtin:arm-hf`、それ以外の ARM は `builtin:arm`(`targets.builtin_name_for` / `hard_float`)。
**名前で指定したプロファイルと三つ組の浮動小数点 ABI が違う**(`ORION_C_TARGET=builtin:arm` と `ORION_CLANG_TARGET=arm-linux-gnueabihf` など)は黙って食い違えず `TargetMismatch`。
`__bf16` は三つ組の ABI で決める(`arm_hard_float`。**2026-12-13 §12.22.13 で、使う設定の `__ARM_FP` で決めるよう変えた**)。再現性: `make_arm_hf_target.py --check` は `builtin:arm` のマクロを同じ手順で作り直して一致(identical)を確かめる。
**限界**(2026-12-13 §12.22.13 C1 で解消: 組込みのマクロでない三つ組は `TargetMismatch`): 既定の CPU 以外の三つ組(`armv7-linux-gnueabihf` の ARMv7-A + NEON、`thumbv7`)は、`hf` なら `builtin:arm-hf`(ARMv6KZ のマクロ)で、CPU の違うマクロ(`__ARM_ARCH 7`)は出ない。
`armv7-linux-gnueabi`(ソフトフロートの v7、`__bf16` は使える)は `builtin:arm`(`__bf16` は使えない扱い)。担当 U の全 builtin の調べ(`C:/tmp/mu9/all_final_arm.jsonl`)の、`arm-linux-gnueabihf` で `__bf16 is not supported on this target` と誤って拒否していた 6 本(`__builtin_neon_vduph_lane_bf16` など。`__bf16` のベクトル引数)は、`builtin:arm-hf` で拒否しなくなった(以前 6 → 0)。
その 6 本に残る差は別: `sizeof(__builtin_neon_vduph_lane_bf16(a0, 0))` の値を Orion が知らない(担当 U の組込みの結果の型)。ソフトフロート(`arm-linux-musleabi`)では clang が `4:62`(`sizeof(__bf16)` の `__bf16`)、Orion が `4:9`(typedef の `__bf16`)で位置が違う(6 本。担当 S の領域)。
変種 `s2`(20 本 × 3 三つ組 `arm-linux-gnueabihf` `arm-linux-musleabi` `arm-linux-musleabihf`): 全一致。

#### 12.22.11 担当 W の項目(全 builtin の調べの残り・静的な初期化子の読み・複合リテラル・警告を昇格する pragma の検出)

正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
`GRAPH_SCHEMA_VERSION` はそのまま(グラフの辺・属性は変えていない)。テストは `tests/graph/test_c_audit9_w.py`(変種 681 本を、clang の判定を埋め込んで
GNU / 厳密 × 3 ターゲット)、`tests/conformance/c_pedantic/w9w_*.c`(171 本)。変種は `C:/tmp/mw9/var`(`tgt.py` で比べる。名前がぶつからない形は `flat/`)。

**W1 複合リテラルと静的な初期化子**(`graph/c_decls.py` `constant_kind` / `constant_culprit`、`c_builder.e_CompoundLiteral`)。clang の
ActOnCompoundLiteral は、**関数の中でない所**(ファイルスコープ・enum の値・ビットフィールドの幅。`CurContext` が関数でない: 関数の中の enum も)の複合リテラルを
静的な記憶域として扱い、初期化子が定数でなければ `initializer element is not a compile-time constant` を、定数でない要素の位置(スカラの括弧は `{`)で出す。
`enum { A = ((struct { int a; }){ g }).a };` は 2:34(以前は enum の `expression is not an integer constant expression` の 2:13)。
関数の中の `static` の初期化子では、**自動記憶域の複合リテラル**を読む式を定数と見ない: 配列リテラルの要素・アドレス・復元(`(int[]){1}` `&(…).a` `*(int[2]){…}`)、
構造体リテラルの `.a`(リテラルの要素が一つでも定数でないとき。配列メンバの添字も)。失敗した式の clang の位置(`getExprLoc`: メンバ名・演算子・先頭)に出す。
併せて見つけた一般の漏れ: **静的な対象を読む `s.a` `h[1]` `*h` `*&g`**(const でない型)は定数でない(以前は受理)。
変種 `i1`・`i1b`・`i1c`・`i1d`(約 70 本): 全一致(以前 約 30 本が不一致)。**残る差**: `int a[((struct { int a; }){ g }).a];`(ファイルスコープの配列の長さ)は、clang が
複合リテラルのエラー(2:29)を先に出し、Orion は VLA の `variable length array declaration not allowed at file scope`(2:5)を先に出す(宣言子の診断の順。`i1b/b05` `i4/n04`)。

**W2 組込み関数の引数の検査**。担当 U の全 builtin の調べ(`C:/tmp/mu9/all_w0_*.jsonl`、`gen_all.py`)を Orion に通して、clang が拒否して Orion が受理した(または逆の)呼び出しを数えた:
x86-64 11 / ARM 5 / AArch64 7 = 23 件 → **x86-64 0 / ARM 0 / AArch64 0**(Orion が拒否して clang が受理する呼び出しは最初から 0)。
- AMX の `__builtin_ia32_tcmmimfp16ps(0, 0, 0)` など: `tile arguments must refer to different tiles` を出す検査はあったが、`False in values`(`0 == False`)で、引数が 0 のとき飛ばしていた。`is False` にした。
- `__builtin___CFStringMakeConstantString(x)`: 引数は、括弧とキャストを外して**普通の文字列リテラル**でなければならない(`CFString literal is not a string constant`、その引数の先頭)。`L""` `u""` `u8""` `0` `1 ? "a" : "b"` `*&"abc"` も拒否。
  `__builtin___NSStringMakeConstantString` は検査しない。
- `__builtin_expect_with_probability(x, y, p)`: `p` は定数式で `double` に畳める(整数の定数も可)こと(`probability argument to __builtin_expect_with_probability must be constant
  floating-point expression`)、`0.0 <= p <= 1.0`(NaN と inf は範囲外: `… is outside the range [0.0, 1.0]`)。位置は引数の先頭。
- `__builtin_function_start(f)`: 引数の個数を数え(`too few` は `)`、`too many` は余分な引数)、引数は**関数のアドレスの定数(オフセット 0)**でなければならない(`argument must be a function`、呼び出しの先頭)。
  `f` `&f` `(f)` `*f` `(void *)f` `1 ? f : f` は可、`fp`(関数ポインタの変数)・`f + 1`・`0`・配列・`gd` は拒否。
- `__builtin_setjmp` / `__builtin_longjmp`: AArch64 では `… is not supported for the current target`(呼び出しの先頭、個数・引数の型の検査の後)。x86-64 と ARM では `longjmp` の第 2 引数が定数
  `1` でなければならない(`argument to '__builtin_longjmp' must be a constant integer` / `… must be a constant 1`)。
- 副産物の直し: 組込み関数の原型による引数の変換の検査が、**既定の警告で止まる変換**(GNU モードで出さない `incompatible pointer types` など)の後に、以降の検査を飛ばしていた。実際にエラーを出したときだけ止める
  (`SemanticChecks.rejects_made`)。`L"abc"` を `const char *` に渡す呼び出しで CFString の検査が先に落ちていたのがこれ。
- 変種 `i3`(78 本 = 20 + 25 + 17 + 16 の呼び出し、× 3 ターゲット × 2 モード): 全一致。
- **ベクトルの仮引数にスカラ**(`__builtin_neon_vqrdmlah_s16(a0, a1, 3, a3)`、a0 a1 が 8 要素の `signed char` ベクトル): clang は `passing 'int' to parameter of incompatible type '__attribute__((__vector_size__(8 * sizeof(signed char)))) signed char' (vector of 8 'signed char' values)` をその引数の先頭で出す。Orion は型表がベクトルの仮引数を持たず(`builtin_signature_types(declared=False)`)検査しなかったので、`declared=True`(不透明なベクトル型)で仮引数がベクトルと分かるとき、算術型・ポインタ型の引数を拒否する(`check_scalar_to_vector`)。ベクトルの引数どうしの変換(寛容なベクトル変換)は担当 T のベクトルの規則に任せた。変種 `i3n`(6 本)と全 builtin の調べの 2 + 2 本: 一致(最終は 3 ターゲット全部 0 件)。

**W3 `arithmetic on a null pointer treated as a cast from integer to pointer is a GNU extension [-Wgnu-null-pointer-arithmetic]`**(`c_checks.check_pointer_arithmetic`、`null_pointer_cast`)。
clang の diagnoseArithmeticOnNullPointer は、`+` の片方が**`char` `signed char` `unsigned char`(cv 付きも)へのポインタの null ポインタ定数**(整数定数式 0 のポインタへのキャストの連なり。`(char *)0` `(char *)(void *)0`
`(char *)(1 - 1)` `(char *)Z`(enum)`(char *)(sizeof(int) - 4)` など。`(0, 0)` と変数は違う)でもう片方が整数のとき、`+` の位置で出す。`-`・添字・`+=`・`short *`・`struct { char } *`・`_Bool *` は出さない。
拡張なので GNU モードは出さず、厳密モードと、昇格する pragma(`-Wgnu-null-pointer-arithmetic`・その親の `null-pointer-arithmetic` `extra` `gnu` `pedantic`)のあるときだけ。`__extension__` で黙る。
sizeof の中や到達できない文でも出す。変種 `i4` `i4b`(60 本 × 3 ターゲット): 全一致(以前 厳密モードで 約 40 本が不一致)。残る差: `i4/n04`(W1 の配列の長さの診断の順)・`i4b/m20`(`((char *)0)++` の `expression is not assignable` の位置、既存の別の差)。

**W4 `-Wreturn-type` と `do { } while (cond)`**。`do { } while (p ? ({ return 1; 0; }) : 0);` で、本体が空だと条件の入口の流れが捕捉のしるし(負の元)で、飛ばす道の辺(`alt_edges`)が落ちていた。
捕捉のしるしからの飛ばす道は `alt_captured` に取っておき、do-while の入口の `preds` が決まった所で辺にする。`continue` の元からも条件の最初の文の式を飛ばして持ち主の節へ行く辺を足した。
変種 `i5`(24 本): 全一致(以前 8 本が不一致)。

**W5 厳密モードで `-Wgnu-complex-integer` を `ignored` にした `++` / `--`**(`c_types.complex_integer_operand`)。clang は `ISO C does not support '++'/'--' on complex integer type`(`-Wpedantic` だけ)を別に出す。
Orion は `_Complex int` を `int` と同じ型にしているので(複素整数型を持たない)、宣言の型の文字列(`_Complex int *p` など)から、`++` `--` の被演算子が複素整数かを読む(識別子・メンバ・添字・間接参照)。typedef 経由は読めない。
変種 `i6`(30 本): 28 本が一致(以前 14 本が不一致)。残る差: `i6/c28`(`_Complex int c[2]; c++;` の `cannot increment value of type '_Complex int[2]'`)、`i6/c31`(`typedef _Complex int CI; CI c; c++;`)。

**W6 警告を昇格する pragma で出すもの**(`#pragma clang|GCC diagnostic error "-W名"` があるときだけ検出する。`graph/c_analysis_warnings.py`、`c_diag_pragmas.py` の `DIAGNOSTICS` `GROUPS`)。
clang の規則を、変種(各 24〜74 本 × GNU / 厳密、x86-64 を全部、ARM / AArch64 を目標に依る群で)で測って合わせた。群の表(`-Werror=群` で測った): `unused-*`(`unused-variable` `unused-const-variable` `unused-function` `unused-label` は
`unused` `all` `most`)、`unused-parameter` は `extra` だけ、`pointer-to-int-cast` `int-to-pointer-cast` `vla` `missing-prototypes` `main` は自分だけ、`comment`(nested)は `all` `most`、`multi-line // comment` は更に `pedantic`、
`extra-semi` は `pedantic`、`gnu-null-pointer-arithmetic` は `null-pointer-arithmetic` `extra` `gnu` `pedantic`。
**出す時刻(clang の順)**: スコープの終わり(`ActOnPopScope`: 宣言の順に unused-variable、関数の最も外側の複文では unused-label と宣言の順に混ぜる)→ 関数の終わりで unused-parameter → missing-prototypes →
(既存)遅延する除算・シフトの警告 → `-Wreturn-type`。unused-function と静的変数の unused-variable は翻訳単位の終わり(それまでにエラーがなければ。clang も、エラーがあれば出さない)。構文を拡張した警告(`-Wextra-semi` `-Wcomment`)は字句・構文の段で。
- **`-Wpointer-to-int-cast`**(`cast to smaller integer type 'int' from 'char *'`)/ **`-Wint-to-pointer-cast`**(`cast to 'char *' from smaller integer type 'int'`): キャストの先頭。ポインタ → `_Bool` 以外の整数でポインタより狭いとき。
  整数 → ポインタで整数がポインタより狭く、`_Bool` でも enum でもなく、**定数式でない**とき。サイズは目標の `long`(ARM は 32 ビット)。変種 `w_pi`(59 本 × 3 ターゲット): 全一致。
- **`-Wvla`**(`variable length array used`): 配列宣言子の大きさが整数定数式でないとき、その式の先頭(`[*]` は `[`)。複数あれば**後ろの宣言子が先**(BuildArrayType は内側の型から)。宣言・パラメータ・typedef・`sizeof`・キャスト・複合リテラル。変種 `w_vla`(30 本): 全一致。
- **`-Wmissing-prototypes`**(`no previous prototype for function 'f'`): 定義の名前の位置。`static`(先の宣言が `static` でも)・`inline`(先の宣言が `inline` でも)・`main`・先に原型のある宣言(`void f();` は原型でない。型 `F f;` は原型)・clang が組込みとして宣言するライブラリ関数は出さない。
  **関数の本体の後**(`ActOnFinishFunctionBody`)に出す: 本体のエラー・unused-parameter の後、`-Wreturn-type` の前。変種 `w_mp`(74 本): 全一致。
- **`-Wmain`**(`'main' should not be declared static`): `static` の位置(`CheckMain` の順で、`inline` のエラーの前)。変種 `w_main`(30 本): 28 本。残る差: `static int main();`(厳密モードの `-Wstrict-prototypes` が先: `w_main/a02`)、`typedef int F(void); static F main;`(`a25`)。
- **`-Wextra-semi`**(`extra ';' outside of a function`): ファイルスコープの `;`(`;`・`int x;;`・関数の定義の後の `;`・`};`)。**厳密モードは今までも拒否していた**(`unexpected ';'`)が、pragma の `ignored` を見ず、`__extension__` でも拒否していた。GNU モードは `-Wextra-semi` `-Wpedantic` `-Wextra`
  の昇格で拒否。`;` だけの翻訳単位は空でない(clang は `EmptyDecl` を作るので `ISO C requires a translation unit…` を出さない)。変種 `w_semi`(30 本): 全一致。
- **`-Wcomment`**(`'/*' within block comment`、`multi-line // comment`): 厳密モードの字句の検査(`clang_lex.py`、clang の `SkipLineComment` / `SkipBlockComment` の写し)に、ブロックコメントの中の `/*`(`/*/` でない)を足した(位置は内側の `/`)。
  **`multi-line // comment` は厳密モードでは常にエラー**(今まで通り)、GNU モードと、`/*` の方は**昇格する pragma のあるファイルだけ**この検査を動かし、`#pragma` の状態で決める(`-Wcomment` `-Wall` `-Wmost`、前者は `-Wpedantic` も)。
  `#if 0` の中は出さない。変種 `w_cm`(41 本): 全一致。
- **`-Wunused-variable`**: ローカル変数が一度も識別子として使われない(`sizeof` `&` `=` `++` `typeof` の中でも使われたことになる)、`__attribute__((unused))` が宣言全体か自分の宣言子にない。位置は名前。
  `static` ローカル・`register`・`const`・`volatile`・`for (int i…)` の `i`(本体が使わなければ)も出す。`extern` のブロック宣言・typedef・enum は出さない。ファイルスコープの `static` の変数は翻訳単位の終わりで
  `unused variable`(`const` なら `-Wunused-const-variable`。群は同じ)。変種 `w_uv`(50 本): 全一致。
- **`-Wunused-label`**(`unused label 'L'`): どの goto・`&&L`・asm goto も名指さないラベル、`__attribute__((unused))` なし。位置はラベル(`__label__ L;` で宣言したものは宣言)。変種 `w_ul`(32 本): 全一致(厳密モードの `goto *&&L` の既存の位置の差が 1 本)。
- **`-Wunused-parameter`**(`unused parameter 'p'`): 名前のあるパラメータが使われず `__attribute__((unused))` なし。`(void)p` `sizeof(p)` `p = 1` は使用。変種 `w_ulp`(36 本): 全一致。
- **`-Wunused-function`**(`unused function 'f'`): `static` の関数(定義があればその名前の位置、宣言だけならその位置。`static inline` も)が一度も使われない。**使われたが評価されない式の中(`sizeof(f)`)や自分の本体だけ**のとき
  `function 'f' is not needed and will not be emitted`(`-Wunneeded-internal-declaration`、`-Wunused-function` に含まれる)。`__attribute__((unused))` / `((used))` で出さない。
  使われない関数から呼ばれる関数は出さない(clang も)。変種 `w_uf`(40 本): 全一致。

**検出しない(昇格しても Orion は何も出さない)警告**(§12.22.5 の一覧から、上で足したものを除く): `-Wunused-value`(式の結果が未使用)・`-Wunused-but-set-variable`・`-Wunused-comparison`・`-Wunused-local-typedef`・
`-Wuninitialized`(CFG の解析。既存の def-use は clang の `isUninit` と同じ規則でない)・`-Wsign-compare`(整数の範囲の解析)・`-Wformat*`(printf の書式の解析)・`-Wdeprecated-non-prototype`・`-Wconversion` の仲間(`-Wint-conversion` 以外)・
`-Wshadow` `-Wcast-*` `-Wswitch` `-Wparentheses` など。`-Wall` / `-Wextra` / `-Weverything` に昇格すると、clang はこれらでエラーになるが Orion は受理する。

#### 12.22.12 担当 X の項目(ベクトルの比較の型・属性の置き場所・ベクトルの初期化子の余分な要素と定数・`-Wvector-conversion` `-Wbitfield-constant-conversion`)

正解役は clang 18.1.8(x86_64-linux-gnu / arm-linux-musleabi / aarch64-linux-gnu、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
`GRAPH_SCHEMA_VERSION` はそのまま(グラフの辺・属性は変えていない)。テストは `tests/graph/test_c_audit9_x.py`(下の変種を clang の判定を埋め込んで GNU / 厳密 × 3 ターゲット。
3 ターゲットで判定が同じものは x86-64 だけ)、`tests/conformance/c_pedantic/w9x_*.c`(265 本)。変種は `C:/tmp/mx9/var/{a,c,c2,f,s,w,b}`。

**X1 ベクトルの比較・ext ベクトルの `! && ||` の結果の型**(`c_types.signed_vector_ft` だけにした)。統合のときに担当 T の `int_vector_of`(要素の幅から `signed char` / `long` を選ぶ)が
使われ、担当 U の `signed_vector_ft`(clang の GetSignedVectorType の写し)が使われずに残っていた。GetSignedVectorType: ext ベクトルは要素の大きさが同じ最初の型を
`char` `short` `int` `__int128` `long` `long long` の順に、それ以外(GNU・neon)は `__int128` `long long` `long` `int` `short` `char` の順に探す(**`char` は素の `char`**。
32 ビット ARM の 4 バイトの要素は `long`、x86-64 の 8 バイトの要素は `long long`)。ext の `_Bool` ベクトルは `_Bool` のベクトル。T の `int_vector_of` と U の使われない
`vector_operation_ft` は消し、比較・`!`・`&&` `||`・`__builtin_isfpclass` は全部 `signed_vector_ft` を使う。
検査役の結果型の表(`_Generic` と `_Static_assert`、14 要素型 × 14 演算 × gcc / ext): x86-64 339/392 → 392/392、ARM 311/364 → 364/364、AArch64 339/392 → 392/392。変種 `a`(23 本): 13〜14 → 22。
**残る差**: `_Bool __attribute__((ext_vector_type(8)))`(ext の bool ベクトル)を Orion は `invalid vector element type '_Bool'` で拒否する(`a/a12`、既存。bool ベクトルの型を持たない)。→ §12.22.17 で直した。

**X2 GNU 属性の置き場所**(`c_layout.declarator_attribute_split`、`nested_attribute_spans`。レイアウト(`typed_by_attributes`)・完全な型(`c_types.vector_attribute_scope`
`attributed_ft` `type_name_ft`)・属性の検査(`c_attributes`)が同じ分け方を使う)。clang の構文解析の通り:
- **指定子の属性**(最初の宣言子の前、指定子の間。struct / union / enum の本体・`typeof` / `_Atomic` / `_Alignas` の被演算子の中は除く)は DeclSpec の属性。型の属性(`vector_size`
  `ext_vector_type` `neon_vector_type`)は**指定子の型**に掛かり、各宣言子はそこから派生する: `__attribute__((vector_size(16))) long long *p, q, r[3];` は ベクトルへのポインタ・ベクトル・ベクトルの配列、
  関数の宣言では戻り値の型(関数の型への `invalid vector element type` は出さない)。
- **宣言子自身の属性**(2 番目以降の宣言子の前、ポインタの `*` の後、宣言子の後)は**宣言された型**に掛かる: `int *p __attribute__((vector_size(16)))` は `invalid vector element type 'int *'`
  (パラメータでも)、`long long a, __attribute__((vector_size(16))) b;` の `b` だけがベクトル。
- 宣言子の中でも、**パラメータの並び・配列の `[ ]`・初期化子・ビットフィールドの幅**の中の属性は、そこに書かれたパラメータ・型名のもの: `int n = sizeof(__attribute__((vector_size(16))) long long *);`
  の `n` は `int` のまま(以前は宣言全体の範囲から拾って `n` がベクトルになった)。関数の定義の属性からもパラメータの並びの中を除く。
- 型名(`sizeof` キャスト 複合リテラル `_Generic` `typeof`)も同じ: 抽象宣言子の前は指定子(要素の型)、ポインタの後・型名の後ろは宣言子(`sizeof(int * __attribute__((vector_size(16))))` は
  `invalid vector element type 'int *'`、属性の名前の位置)。
- `ext_vector_type` は **typedef にだけ**書ける(`'ext_vector_type' attribute only applies to typedefs`、変数・パラメータ・メンバ・ローカル変数。型名は可)。
- `mode` と `aligned` は宣言の属性で、置き場所によらず宣言全体に掛かる(`mode` はポインタの宣言なら `mode attribute only supported for integer and floating-point types`)。既存の通り。
検査役の 16 本(`vg`): GNU 4/16・厳密 3/16 → 16/16、変種 `c`(48 本)15 / 12 → 47、`c2`(35 本)21 / 20 → 34。担当 Q の `Q6x`: 2564/2592 → 2592/2592。
**残る差**: `int (__attribute__((vector_size(16))) e11)[2];`(括弧の宣言子の中の属性: clang は `invalid vector element type 'int[2]'`、Orion は受理。`c/c36`)。

**X3 ベクトルの初期化子の余分な要素**(`c_decls.constant_culprit`)。静的な `v4si v = { 1, 2, 3, 4, g };` の 5 番目は InitListChecker が見ない(配列・構造体と同じ)。ベクトルの
括弧の要素の定数の検査で、`excess` / `overridden` の要素を飛ばす(複合リテラルの括弧も)。変種 `f`(24 本): GNU 11 → 24(厳密モードは余分な要素がエラーなので最初から一致)。

**X4 ベクトルの式と静的な初期化子**(`c_decls.constant_kind`)。clang 18 の定数の評価器が持たない(`initializer element is not a compile-time constant`)もの:
`__builtin_shufflevector`・`__builtin_convertvector`・`__builtin_reduce_*`・`__builtin_elementwise_*`(スカラの引数でも)、**ext ベクトルの成分**(`.x` `.xyzw` `.s0123` `.hi` …。
恒等の並びでも。位置は式の先頭)、整数のベクトルを**要素に 0 のあるベクトル**で `/` `%` する式(足りない要素は 0、スカラは全要素へ、同じ大きさのベクトルのビットのキャスト(リトルエンディアン)、
要素ごとの演算を `vector_fold` で畳む。位置は演算子)。浮動小数点のベクトルの `/ 0`・シフトの幅の超過・評価されない枝・`sizeof` の中は定数のまま。
変種 `s`(59 本): 31 → 59。

**X5 `-Wvector-conversion` と `-Wbitfield-constant-conversion`**(昇格する pragma のあるファイルだけ。`c_diag_pragmas.GROUPS`: `vector-conversion` は `vector-conversions`、
`bitfield-constant-conversion` は `constant-conversion` `conversion`、`single-bit-bitfield-constant-conversion` は更に `bitfield-constant-conversion`。`-Wvector-conversion` は既定で無効、`-Wall` 等に入らない)。
- **`incompatible vector types returning|initializing|assigning to|passing …`**(`c_vectors.vector_conversion`): 代入・初期化・`return`・引数で、どちらも(ext / GNU の)ベクトルで、要素の型か数が
  違い、大きさが同じ(寛容な変換。整数と浮動小数点の間も)とき、値の先頭(代入は `=`)。ext どうしはエラー(既存)、要素が同じなら(ext と GNU でも)出さない。**集成体の括弧の要素は出さない**
  (InitListChecker は診断しない)が、ベクトルの括弧の最初の要素がベクトルのときはベクトル全体の複写初期化として出す(`v4si y = { x };`。大きさの違うベクトルはエラー)。
- **`implicit truncation from 'int' to bit-field changes value from 7 to -1`**(`c_types.check_bitfield_constant`、clang の AnalyzeBitFieldAssignment): ビットフィールドへの代入(`=` の位置。
  複合代入は出さない)と初期化子(値の先頭。指示子つきも)で、値が整数定数に畳め、値の型の幅(負の値か符号なしの値の単項 `-` `~` は有効ビット数)が幅より大きく、切り詰めた値が変わるとき。
  `_Bool` のビットフィールドは出さない。幅 1 に 1 を入れると `… to a one-bit wide bit-field changes value from 1 to -1`(`-Wsingle-bit-bitfield-constant-conversion`)。
変種 `w`(41 本): 17 → 41、`b`(38 本): 17 → 38。検査役の `vb`(32 本): 27 → 31。**残る差**: `vb/b24`(`-Wsign-conversion`、ベクトルへの符号の変わる変換。検出しない警告)。

#### 12.22.13 担当 Y の項目(遅延した未宣言の識別子と GNU の `?:`・case 範囲の順・K&R の識別子並び・ハードフロートの表・ARM の三つ組・pragma の残り)

正解役は clang 18.1.8(x86_64 / arm / aarch64 の linux と ARM の三つ組、`-std=c17 -nostdinc`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
テストは `tests/graph/test_c_audit9_y.py`(clang の判定を埋め込んだ実測の表 約 330 本 × 3 ターゲット × 2 モード、ARM の三つ組の表、ターゲットの選び方 6 件)と
`tests/conformance/c_pedantic/w9y_*.c`(310 本、x86-64 で両モード一致したもの)。変種は `C:/tmp/my9/var`(`rb` `rd` `re` `pl`、clang の判定付き)、検査側の攻撃入力は `C:/tmp/ck9g/att`(`ve` `ve2` `ve3` `vd` `vc2` `nn`)。
数字は「直す前(9c9bd22)→ 直した後」、位置(行:桁)の一致。

**R-B 未宣言の識別子(遅延した typo 訂正)と GNU の `?:` / case 範囲の順**。clang は式の中の未宣言の識別子を `TypoExpr`(Sema::CorrectTypoDelayed)にして、
**訂正する所**で初めて報告する。C で訂正する所を測った: 条件演算子は `Sema::ActOnConditionalOp` が 3 つの被演算子を全部読んでから(だから `u ?: 1` の
`omitting middle operand` は `:` で先に出る。`p + u ?: 1`・`!u ?: 1`・`u = 1 ?: 2`・`u.x ?: 1`・`u->x ?: 1`・`u++ ?: 1` も同じ。二項演算子・単項演算子・メンバ・
呼び出しの引数(`__builtin_expect(u, 1) ?: 1`)は訂正しない)、括弧の式・キャストの被演算子・添字(添字は**添字の式と土台**: `u[0] ?: 1` は `u` が先、
`v + p[0] ?: 1` は拡張が先)、`_Generic`(制御式は読んだ直後に、関連付けの式は `_Generic` の終わりに: `_Generic(u, int: 1) ?: 1` と `_Generic(p, int: u) ?: 1` は `u` が先)、
case の値(`Sema::ActOnCaseExpr`)、完全式の終わり。case 範囲の拡張(`use of GNU case range extension`)は `Parser::ParseCaseStatement` が **`...` を読んだ所**で出す:
1 つ目の値は訂正済み(`case u ... 2:` は `u` が先)、2 つ目はまだ読んでいない(`case 1 ... u:`・`case 1 ... ({ 2; }):`・`case 1 ... 2 ?: 3:` は `...` が先)。
実装: `?:` の `:` で拡張を報告するとき(tokens_for_parse)、その `:` を式の終わりと見なさない(`colon_of_conditional`。以前は `:` が式の終わりに見えて未宣言を先に出していた。
担当 T の `gnu_colon` 規則はこれと同じ順を文法で出していたが、`_Generic` の訂正が無いので f16 を誤っていた)。`_Generic` は空規則 `generic_control` で制御式の訂正、
還元で全体の訂正。添字は `postfix_base_start`(未宣言の識別子から `[` までが 1 つの後置式の続きなら土台)。case 範囲は空規則 `gnu_case_range` を `...` の直後に移し、
そこで 1 つ目の値の訂正と拡張の報告。変種 123 本(`ve` `ve2` `ve3` + `rb` 55 本): 厳密 81 → 123 / 123(3 ターゲットとも)、GNU は 123 のまま。担当 N の `n12_gnu_cond`(`C:/tmp/mn9/var/d9` 27 本)、担当 T の `var_i5b` `var_i7`: 全一致。

**R-D K&R の識別子並び**。clang の `isFunctionDeclaratorIdentifierList`: 最初の名前が**キーワードか型名**なら識別子並びではなく型の並び(`f(__int128_t) {` `f(__NSConstantString)` `f(__builtin_va_list)`
`f(__fp16)` `typedef int T; f(T)` は暗黙の int、1:1)。2 つ目以降(`ParseFunctionDeclaratorIdentifierList`)は識別子だけ: キーワードは `expected identifier`、型名は `unexpected type name 'T': expected identifier`。
**キーワードはモードで違う**: `typeof` と `asm` は GNU モード(`-fgnu-keywords`)だけのキーワードで、厳密な C17 では識別子(`f(a, typeof) int a; {` は厳密で `parameter 'typeof' was not declared`)。
C23 の `typeof_unqual` `alignof` `bool` は C17 では識別子。`_KR_NOT_NAMES` は C17 のキーワード + 予約綴り(`system_headers._KEYWORDS`)+ `_Float16` `__fp16` `__bf16` `__float128`、
GNU モードは `typeof` `asm` を足す(`kr_not_name`。予約済みの typedef 名 `__int128_t` などはプログラムが別の物として宣言していなければ型名)。
`__extension__` は引数の宣言を始められない: 型の並びでは `expected parameter declarator`、識別子並びの `,` の後は `expected identifier`(`check_extension_in_parameters`)、
K&R の宣言の並びはそこで終わる(`f(a, b) int a; __extension__ int b; {` は `b` が宣言されていない)。**`f(void) int a; {`**(型の並びの関数宣言子の後に宣言指定子): clang は宣言子を処理して
(暗黙の int、宣言子の先頭)から `expected ';' after top level declarator` を出す(以前は独自の文言で `int` の所)。`__fp16` の引数の誤り(関数型を作るとき)は暗黙の int(宣言指定子の変換)の後
(`f(__fp16 x) {` は 1:1。`source_map` の順の判定で `implicit_int` の誤りの前に出さない)。変種 117 本(`rd` 67 + `vd` 50): x86 GNU 91 → 117、厳密 87 → 117、ARM 97 / 93 → 117、AArch64 94 / 90 → 117。

**R-E `arm-linux-gnueabihf` の clang の表**。`cpp/clang_predefined.TABLES` に `arm-linux-gnueabihf` を足した(`gen_c_clang_predefined.py` の `TRIPLES`。全部作り直し: 他の三つ組の差は
`__has_builtin(fscanf|vfprintf|vfscanf)` が 1 になったことだけ = 生成器の候補が増えていた分)。これで `builtin:arm-hf` の厳密モードに `__clang__` `__clang_major__` `__FILE_NAME__` `__has_feature` などが入る。
`__is_target_environment` は解析の三つ組(`ORION_CLANG_TARGET`)の環境で答える(`arm-linux-musleabihf` は `gnueabihf` の表を使うが環境は `musleabihf`)。
変種 `re`(20 本 + 監査 px08)+ `vc2`(24 本)の厳密モード: `arm-linux-gnueabihf` 32 → 45 / 45、`arm-linux-musleabihf` 32 → 45、`arm-linux-gnueabihf-elf` 21 → 45、`armv6kz-linux-gnueabihf` 32 → 45、
`arm-linux-musleabi` 44 → 45。GNU モードの残り 13 本(`#ifndef __clang__` `__has_feature` `__FILE_NAME__` …)は設計どおり(GNU モードの前処理の正解役は GNU cpp: §3.1 の決定)。

**C1 ARM の三つ組と設定**。三つ組の**環境**の読み方を clang に合わせた(`clang_predefined_rules.triple_environment`、clang の `-dM -E` で測った): 4 つ目の成分が環境の名前ならそれ
(`arm-linux-gnueabihf-musl` は musl = ソフトフロート、`arm-linux-eabihf-gnu` も)、でなければ ARCH の後で最初に環境の名前で始まる成分(`arm-linux-gnueabihf-elf` は gnueabihf =
ハードフロート。以前は最後の成分 `elf` で見てソフト扱い)。**組込みの ARM が立つ三つ組**はマクロが同じものだけ(`__NO_MATH_ERRNO__` の glibc / musl の差を除き clang で一致を確かめた):
`builtin:arm` = `arm` `thumb` `armv4t` `thumbv4t` のソフトフロート(ARMv4T、FPU 無し)、`builtin:arm-hf` = `arm` `thumb` `armv6kz` `armv6zk` `thumbv6kz` のハードフロート(ARMv6KZ + VFPv2)。
**決めたこと**: v7 のプロファイルは作らず、それ以外の ARM の三つ組(`armv5te` `armv6` `armv7*` `armv7hl-redhat-linux-gnueabi` `armv8*` `armeb` …: `__ARM_ARCH` `__ARM_NEON` `__ARM_FP`
`__ARM_ARCH_PROFILE` などが違う)は、設定を名前で指定しない限り `TargetMismatch`(「組込みのどれのマクロでもない。`orion-parser target make` で作って指定する」)。名前で指定した組込みの ARM も、
三つ組がそのマクロでなければ `TargetMismatch`。利用者の設定は ABI(`__ARM_PCS_VFP`)と、三つ組が版を書くなら `__ARM_ARCH` が合えば使う(違えば `TargetMismatch`)。
**置き場所の設定**(名前の指定なし)の ARM は、三つ組と ABI・版が合うときだけ使い、合わなければ三つ組の組込み(以前は構成だけ見て、ソフトの設定のマクロ + 三つ組の `__bf16` の混ざった ABI。CLI も `builtin:arm` と表示)。
**`__bf16`** は clang の `ARMTargetInfo::hasBFloat16Type`(FPU があり `-mfloat-abi=soft` でない)= 測ると **`__ARM_FP` が定義される三つ組**(`armv6-linux-gnueabi` `armv7-linux-gnueabi`
`armv7hl-redhat-linux-gnueabi` は softfp で `__ARM_FP` あり → 使える。`arm-linux-gnueabi` `armv5*` `armv7m-none-eabi` は無し)。使う設定の `__ARM_FP` で決める(`targets.arm_fp_registers`)。
`--target "builtin:arm-hf "`(前後の空白)は `ORION_C_TARGET` と同じく除く(CLI と API で同じ)。変種: `armv7-linux-gnueabihf` / `armv7hl-redhat-linux-gnueabi` は以前 28 / 25(厳密、45 本中)が
一致していたのが、決定により全部 `TargetMismatch`(clang と比べない)。

**PL pragma の残り**。(1) 厳密モードの `#pragma clang diagnostic ignored "-Wgnu"`(`-Wgnu-complex-integer`)の後の `_Complex int c; c++;`: clang は `ISO C does not support '++'/'--' on complex integer type`
(`-Wpedantic` だけ。`-Wgnu-complex-integer` は宣言の `_Complex int` だけを黙らせる)を出す。§12.22.10 の記述どおりで、担当 W の合流後の Orion は既に一致(変種 11 本、3 ターゲット)。
(2) **アドレスの大小比較**: 違う物(関数 2 つ・変数 2 つ・文字列リテラル・null と関数)へのポインタの `<` `>` `<=` `>=` は clang の評価器が定まらない
(`note_constexpr_pointer_comparison_unspecified`)ので静的な初期化子の定数でない(GNU でも `initializer element is not a compile-time constant`。同じ物の中の比較 `&arr[3] > &arr[1]`
と `==` `!=` は定数)。`constant_kind` が評価器で畳めないとき False にする。位置(`(&a < &b)` は `(`、`h < k` は演算子)は既存の culprit の規則で一致。
(3) **void を返す組込みの呼び出しの `sizeof` / `__alignof`**(`sizeof(__builtin_trap())` など): 厳密モードで `invalid application of 'sizeof' to a void type`(`-Wpointer-arith`)。
グラフに型が無い組込みの呼び出しは宣言の型(`expr_ft`)で見る。変種 `pl`(71 本): x86 GNU 47 → 71、厳密 43 → 70、ARM / AArch64 GNU 47 → 71、厳密 42 → 70。検査側の `nn`(273 本 × 3): 全一致(以前 厳密 x86 8・ARM / AArch64 4 本)。
**残る差**: `void h(void), k(void); int x[(h < k) + 1];` の厳密モード — clang は大きさの式の `ordered comparison of function pointers`(1:33)を先に、Orion はファイル有効範囲の VLA(1:28)を先に出す
(大きさの式の型の診断を宣言子の処理より前に出す順の問題。3 ターゲット)。

**退行の確認**(2026-12-13): 検査側の `vr/`(57 組、43,536 判定): 退行 0、直ったもの 147。担当 T の比較(`var/t0b` … `var_q4`、26 組): 検査側の結果と同じ(`var_n` 31/32・`var_n2` 2/3・`var_q5` の AArch64 厳密 155/157 は以前から)。
担当 V・W の変種(1,938 本 × x86-64 / `arm-linux-gnueabihf` / AArch64): GNU 1926・厳密 1925、不一致の 16 本は 3 ターゲットとも同じで、直す前(9c9bd22)も不一致(検出しない警告など)。
監査の 159 例: 158 一致(`df06_cond_def_forms.c` は以前から)。`tgt.py` の `arm-linux-musleabi` / `arm-linux-gnueabihf` / `aarch64-linux-gnu`: 残りは GNU モードの `px02` `px08` `px23` `px24` だけ(GNU cpp が正解役: 設計どおり)。
`arm-linux-gnueabihf` の厳密モードの `px08`(`__FILE_NAME__`)は直った。`check_c_cases` 218 本(match 172、clang-rejects 46)、`check_c_pedantic` 3927 本 / 7854 回で差 0、`check_c_graph` 不一致 0、
`check_c_dataflow` GNU / 厳密とも差 0、`check_c_target_builtins` 差 0。全体の pytest: 5370 passed、61 skipped。

#### 12.22.14 担当 Z の項目(遅延した typo 訂正の残りの所・K&R の宣言の並びと関数の宣言子の順・暗黙の int と宣言子の Sema の順・定数式の中の ext ベクトルの成分)

正解役は clang 18.1.8(x86_64-linux-gnu / arm-linux-musleabi / aarch64-linux-gnu、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
`GRAPH_SCHEMA_VERSION` はそのまま。テストは `tests/graph/test_c_audit9_z.py`(clang の判定を埋め込んだ表。x86-64 は全部、ARM / AArch64 は判定の違うものと 4 本に 1 本)と
`tests/conformance/c_pedantic/w9z_*.c`。

**Z1 typo を訂正する所の残り**(2026-12-13 の `18577fe`、2026-12-23 に書き直し)。§12.22.13 R-B の続き。clang は式の中の未宣言の識別子(`TypoExpr`)を、訂正する所で報告する。
**遅れるのは同じ完全式の中だけ**: 完全式が終われば必ず報告されるので、前の宣言・前の宣言子・前の文の誤りを、後ろの誤りが追い越すことはない
(`const char *c = u;` の次の `_Static_assert(4 == 4 && v == 18, "");`、`int c = u, d[v];` は `u`)。完全式の終わりは、式文の `;`、`return` の式、初期化子(宣言子ごと)、`if` `while` `switch` の `( )`、`do … while ( )`、
`for` の 3 つの式、`goto *` の式、`case` の値の `:`(GNU の範囲の 1 つ目は `...`)。文の式 `({ … })` の中の文も同じなので、外の式より先になる(`u + ({ x = v; 1; })` は `v`)。
**同じ完全式の中**では、内側の構文がその終わりで自分の範囲だけを先に訂正する(`u + (int){v}`・`u + sizeof(int[v])`・`u + (v)` は `v`): `?:`・括弧・キャスト・添字のほかに
**括弧の初期化子の要素**(`Parser::ParseBraceInitializer` が 1 要素ごとに。指示子付きの要素は**値が先、指示子が後**: `{ [u] = v }` は `v`)、**範囲指示子の 2 つ目**(定数式として読む: `{ [u ... v] = w }` は `v`)、**配列の境界**、**`typeof` の被演算子**、
**ビットフィールドの幅**、**列挙子の値**、**`_Alignas` の被演算子**、**`_Static_assert` の条件**、添字の**土台**(本当の始まりから。`__builtin_shufflevector` `__builtin_convertvector` が土台のときも)。だから厳密モードでも `(int){u} ?: 1`・`sizeof(int[u]) ?: 1` は `u` が GNU の拡張より先。
呼び出しの引数・指示子・`offsetof` のメンバの中では式はまだ途中(`g(u, 1 ?: 2)`、`{ [u] = 1 ?: 2 }` は拡張が先)。**遅れない誤り**: 未宣言の関数の呼び出しと、文の先頭の識別子はその場で出る(`u + f(1)` は `f`、`u + ({ v; })` は `v`)。
(**訂正**: 遅れている間に、同じ完全式の中で先に読み終わった部分式の Sema の誤りは先に出る: `g(u, y.m)` は `y.m`。構文の誤りとの順、`,` の後に式が始まらないときの扱い、
`goto *` の拡張の位置とともに §12.22.16 の R2。)
未宣言の識別子を含む定数式は検査しない(依存式。`expression is not an integer constant expression` を重ねて出さない)。
実装は `pipeline.typos_corrected`(その構文の始まりから後の最初の未宣言の識別子を、訂正済みにする)、`undeclared`(前の完全式のものが残っていれば訂正済みにする)、`pending_in_progress`(識別子を含む式がまだ終わっていないか)、`error_at_once`、`c_checks.check_ice`(`names_unresolved`)。
あわせて: 範囲指示子・case 範囲の拡張は `...` を shift した所で報告(その後の字句の拡張 `0b10` より先)、古い指示子 `a : u` の拡張は値より先、`(_Alignas` は型名の始まりではない(`expected expression`)、`return <型>` は `expected expression`、
`__builtin_convertvector` のベクトルでない型は未宣言の被演算子より先、`__builtin_offsetof` の中で定義した型は `{` で報告、`__builtin_vectorelements` は括弧が無くてもキーワード。
実測(3 ターゲットとも同じ数): 変種 1,071 本(前の宣言の誤り 13 形 × 後ろの宣言 22 形、文・ブロック・構造体・文の式の中の 4 通り × 21 形、同じ宣言・前の文・条件・同じ式など 16 の位置 × 訂正する構文 30 形、手書き 221 本)、`8c6b61cb` → 後: GNU 711 → 1071、厳密 732 → 1071。
(`18577fe` は前の完全式のものを区別せず、後ろの誤りを先に出していた。`tests/graph/test_c_audit6_pp.py` の退行。)

**Z2 K&R の宣言の並び**(`f(a, b) int a; char *b; {`)。clang の `Parser::ParseFunctionDefinition` は、関数の宣言子を読み終えたら**先に** `ParseKNRParamDeclarations` で引数の宣言を読み、
宣言子ごとに `ActOnParamDeclarator` を行う。関数の宣言子の Sema(暗黙の int、戻り値の型、属性、再宣言)はその後の `ActOnStartOfFunctionDef`。だから報告の順は:
1. 引数の宣言を**書かれた順**に。1 つの宣言の中は: 指定子(`static` などの記憶域クラスは `invalid storage class specifier in function declarator`、その語の位置。`register` だけ可。報告した後は無いものとして続ける)→ 宣言子ごとに
   {宣言子の中の構文と式 → 属性の構文(`section(1)` `aligned(u)`)→ 型(暗黙の int、配列・関数の形、負の大きさ、`invalid vector element type`)→ 属性の Sema(`ext_vector_type` は typedef だけ、`_Alignas` は不可 …)→
   名前(並びに無ければ `parameter named 'x' is missing`、2 度目なら `redefinition of parameter 'x'`。どちらも名前の位置)}。宣言子の無い宣言(`int;` `struct s {…};`)は
   `declaration does not declare a parameter`(宣言の始まり、属性を含む)。
2. 並びの終わりで、宣言の無い引数(後ろから。§12.22.13 R-D)。
3. 本体の `{` が無ければ `expected function body after function declarator`(そのトークン)。**このとき関数の宣言子は処理されない**ので、暗黙の int も属性の誤りも出ない。
4. 関数の宣言子の Sema: 暗黙の int → 戻り値の型 → 引数の型(並びの順に `void`、`__fp16`)→ 属性(`f(a) __attribute__((ext_vector_type(4))) int a;` の属性は**関数の**もの)→ 再宣言・`main` の検査
   (K&R の定義の型は、この時点では引数のある型なので `nonnull(3)` の範囲や `main` の引数の型も検査される)。
- **`,` の後に属性は書けない**: `ParseDeclGroup` と違い、`ParseKNRParamDeclarations` は `,` の後ですぐ宣言子を読む。`int a, __attribute__((x)) b;` は `__attribute__` の所で `expected identifier or '('`(`*` の後や宣言子の後は書ける)。`__extension__` も同じ。
- 宣言子の後は `,` か `;` だけ(`=`・asm ラベル・`{` は `expected ';' at end of declaration`、前のトークンの終わり。`:` だけはその位置)。
- 宣言の始まりに `_Static_assert` と属性は書けるが(`isDeclarationSpecifier`)、続きが宣言子でなければ `expected identifier or '('`(`_Static_assert` はそれ自身の位置、`__attribute__((x)) {` は `{`)。`__extension__` と `[[…]]` は並びを終わらせる(2 と 3)。`f(a) [[x]]` は `an attribute list cannot appear here`(厳密モードは `[[` の拡張が先: `[[]] attributes are a C23 extension`)。
- 引数の宣言の中で定義した**タグと列挙子は本体からは見えない**(プロトタイプの有効範囲が閉じる)。プロトタイプの有効範囲では同じタグをもう一度定義できる(定義の引数の並び `void f(struct s {…} a, struct s {…} b) { }` も)。
- `=` や `;` が要る所で、定義でない宣言子に識別子の並びがあれば、それが先(`int (*f)(a) int a;`、`int f(a) = 3;`)。
実装: 構文の側は `declarations.py` の `p_old_head`(`knr_function` = まだ処理していない関数の名前の位置)・`knr_specifiers`・`knr_head`・`knr_declarator`、`pipeline.py` の `knr_token`・`knr_syntax_error`・`not_a_parameter_declaration`。
clang が続きを読む誤りは `pedantic` の印を付け(`knr_error`)、`source_map._semantic_error_before` が先に起きた Sema の誤りを探す。グラフの側は `c_decls.check_knr_declarations`(関数の宣言子より前に呼ぶ)と `check_knr_types`。
K&R の引数の属性は `declarator_attribute_split` で分け(最初の宣言の前の属性は関数のもの: `declaration_begin`)、ベクトルの引数の型も持つ。関数の定義の属性も `definition_attribute_split` で分ける(以前は型不明)。寛容な解析(§13)は変えていない。

**Z3 暗黙の int と宣言子の Sema**(回帰 B の規則)。`type specifier missing` は宣言子を読み終えて `GetTypeForDeclarator` が**最初に**行う `ConvertDeclSpecToType` で出る。宣言子の**中**で構文解析が処理したもの(引数の宣言、式の未宣言の名前、属性の引数)は先、
その宣言子**自身**の Sema(配列の大きさ・要素、戻り値の型、ベクトルと属性の Sema、再宣言、引数の不完全型)は後: `x[-1];`・`f(void)[3];`・`f(int a) __attribute__((ext_vector_type(4))) {` は 1:1、`f(int a[-1]);`・`x[u];` は中の誤り。
グラフの検査は「どの宣言子の Sema か」を名前の位置で記録し(`SemanticChecks.acting_on`)、構文の誤りは「まだ処理していない宣言子」(`unacted`)を持つ。両者が一致する誤りは順の判定で数えない。以前は、宣言子の終わりより前に立つ誤りを全部先としていた。
- 指定子だけのとき(`static f(a)` `const *p`)も同じ時点・**名前の位置**(以前は指定子の直後で、`*` や `(` の位置)。ファイル有効範囲・ブロック・K&R の引数。`const;` は `declaration does not declare anything`(GNU では警告)。
- `x __attribute__((y));` は `unknown type name 'x'`、`x __asm__("y");` は暗黙の int。どちらかは**次のトークンだけ**で決まる(§12.22.16 の R1。2026-12-23 に直した: 以前は宣言指定子か属性が続くときだけ見ていて、`static x 5;` `x->y;` を暗黙の int、`static x : 3;` を構文の誤りとしていた)。
- 宣言子の後に `;` が無い誤り(`static *x 5;`)は暗黙の int の後。
- `_Thread_local` と `register` `auto` `typedef` の組は 2 つ目の語の位置(`cannot combine with previous …`)。

**Z4 定数式の中の ext ベクトルの成分**(vf10 / vf11)。clang の `VisitExtVectorElementExpr` は土台を評価し、値がベクトルなら要素を取る。土台が**左辺値**(複合リテラル `((E){1,2,3,4}).x`、変数 `e.x`、`.lo.x`)なら評価の結果は左辺値で、
**注記なしに**失敗する(`__extension__`、`_Generic` の選ばれた枝、`__builtin_choose_expr` の選ばれた枝は中身と同じく左辺値)。`VerifyIntegerConstantExpression` は注記が 1 つだけの `subexpression not valid` のときだけその場所を使うので、ここでは**定数式全体の始まり**(外側の括弧を含む): `enum { X = 1 + ((E){1,2,3,4}).x };` は `1`、`((E){…}).x` は外の `(`。
`p->x` は `p` を読む注記があるので `p`。土台が**右辺値**(`((E){1,2,3,4} + 1).x`、`((E)5).y`)なら要素が取れて定数(GNU では畳み込み、厳密では `folding it to a constant is a GNU extension`、静的な初期化子でも定数)。`.xy[0]` の添字の注記は土台の始まり(`ExtVectorElementExpr` は独自の getExprLoc を持たない)。
右辺値の土台の値(どの式が定数か、要素の型と値)は §12.22.17 F2。
実装: `c_constant.Evaluator.vector_component`(注記 `unnoted`)、`c_vectors.vector_lvalue`(2026-12-23 より前の `vector_component_values` `c_decls.vector_fold` は `+ - * / % & | ^ << >>` と単項 `- ~ +` と整数の要素だけを見ていた。§12.22.17 で評価器に移した)。

**Z5 関数の再宣言と K&R の定義の型**(`Sema::MergeFunctionDecl`)。引数のある K&R の定義は、**格上げした引数の型のプロトタイプ**を持つ(`char` `short` `_Bool` `enum` → 格上げ、`float` → `double`。`_Atomic` の型は格上げしない)。
1. 型が適合すれば(C17 6.2.7。可変引数かどうか、個数、引数、戻り値)合併して受理。`int f(int); int f(a) char a;` はここ。
2. 適合しなくても、**プロトタイプが先・K&R の定義が後**で、個数が同じ、戻り値が適合、各引数が「格上げ後の型と適合」か「**宣言した型どうし**が、すべての段の `const` `volatile` `restrict` を無視して適合」なら受理(GNU C の拡張)。
   `f(const char *)` と `char *a`、`f(char **)` と `const char **a`、`f(int (*)(const char *))` と `int (*a)(char *)`、`f(char)` と `char a`、`f(float)` と `float a`。可変引数のプロトタイプ(`f(const char *, ...)`)の後もここで受理。
   格上げ後の型と適合しない引数があれば、厳密モードは**最初のその引数の名前**(K&R の宣言の中)で `promoted type … of K&R function parameter is not compatible with …`(`-Wknr-promoted-parameter`)。この比較は引数自身の修飾子も見る(`f(const int, const char *)` と `int a` は `a` が先)。
   無視しない修飾子: 配列の要素のもの(`const int (*)[3]` と `int (*)[3]` は誤り)。ただし配列の typedef に使う所で付けたもの(`const A *`)は無視する。
3. それ以外は `conflicting types for 'f'`(関数の名前): 指す型・符号・幅・`_Atomic` の違い、個数、戻り値の違い(戻り値は修飾子も見る)、**K&R の定義が先**で後のプロトタイプが格上げ後の型と違うとき(拡張は使えない)。
- 2 で合併した関数の型は**宣言した型**のプロトタイプ(可変引数は先のもの)。だから `int f(const char *); int f(a) char *a; {…} int f(const char *);` は 3 つ目が誤りで、`int f(char *);` なら受理。1 なら格上げ後の型のまま。`int f();` は先の宣言のプロトタイプを引き継ぐ(引き継いだプロトタイプでは配列の要素の修飾子も無視する。組込みのライブラリ関数のプロトタイプも引き継ぐ: §12.22.16 の R5)。
- **式の中の K&R 関数はプロトタイプの無い型**(`hasPrototype()` が偽。先にプロトタイプがあっても): `int (*p)(int, int) = f;` は受理、`int (*p)(char) = f;` は誤り。後でまたプロトタイプを宣言すれば戻る。直接の呼び出し(`f(…)` `(&f)(…)`)は引数の型だけを検査し、個数は警告どまり。
- 組込みのライブラリ関数(`strcmp` `printf` など)の K&R の定義は、組込みの宣言が「先のプロトタイプ」(適合しなければ警告で、定義だけの型になる)。
実装: `c_types.merge_function`(判定と合併した型と 2 の引数)、`declare_function_type`(`var_ft` = 式の型、`knr_merged` = 合併したプロトタイプ)、`parameter_use`(引数自身の修飾子)、`knr_promotions`、`check_call_types`。
引数の並びが開いている間の誤り(`f(int (*)())` の `-Wstrict-prototypes`)は、外の宣言子の Sema(`conflicting types`)より先(`pipeline.unacted_declarators`。Z3 と同じ規則)。

**Z6 関数の定義の戻り値の型**。`ActOnStartOfFunctionDef`: 定義の戻り値の型が void でなく不完全(未定義の struct / union / enum)なら、関数の名前で `incomplete result type 'struct q' in function definition`。再宣言の検査の後、引数の不完全型と本体の前。宣言だけなら誤りでない。
実装: `c_decls.check_definition_result`。

**実測**(2026-12-23、位置の一致、3 ターゲットとも同じ数): 検査側の `xk` GNU 18 → 25・厳密 19 → 25 / 25、`vf` 29 → 31 / 31、`ty` 36 / 36・`ty2` 30 / 30・`xa` 24 / 24(変わらず)、`pw` 27 / 28(変わらず)。
変種 1,045 本(`w9z_*.c` の素。合わないものはどちらの集合にも入れない): 直す前 → 後、x86-64 GNU 511 → 1025・厳密 542 → 1023、ARM 513 → 1025・544 → 1023、AArch64 514 → 1025・545 → 1023。

**Z5・Z6 の実測**(2026-12-23、3 ターゲットとも同じ数): 型の組 36 × 36(プロトタイプが先。後のものは一部)と手書き 346 本の計 2,613 本: 直す前 → 後、GNU 2451 → 2608、厳密 2433 → 2605。
clang が受理して Orion が拒否するもの: GNU 110 → 0、厳密 10 → 0。Z2〜Z4 の変種 1,045 本は 1,027 / 1,027 になった。

**残る差**(§12.22.16 で直したものは除いた):
- K&R の並び: 宣言の間の `#pragma pack` など(clang ではそこで並びが終わる。K&R に限らず、宣言の途中の pragma のトークンを見ていない)。
- 再宣言: プロトタイプの中で初めて現れた `struct q *` `enum e *`(その有効範囲だけの型。Orion は型不明として受理)、`packed` の enum の格上げ、厳密モードの `function cannot return qualified void type`、`_Atomic struct q` の戻り値の位置、
  不完全な型を返す関数の呼び出し、固定の引数の K&R 関数の中の `va_start`。
- K&R と関係なく元からある差: `weak` と `static`、`vector_size("x")` `vector_size(4.0)`、`_Atomic` のベクトル、引数の `mode` の大きさ、属性の引数の複合リテラル、属性の括弧の誤りの位置、
  引数と同じ名前の列挙子、ベクトルへの文字列の代入、昇格した `-Wsign-conversion`(`pw22`)。

#### 12.22.15 担当 Zb の項目(三つ組と組込みターゲットの対応・`--target` のヘルプ)

正解役は clang 18.1.8 の `clang --target=<三つ組> -std=<版> -dM -E -x c /dev/null`。テストは `tests/graph/test_c_audit9_zb.py`(期待値はその場で clang に聞く)。

**直したこと**。以前は、ARM は構成の名前と浮動小数点 ABI だけ、x86-64 / AArch64 は構成だけを見て組込みを選び、OS を見なかった。`arm-none-eabi`(13 個)
`arm-linux-androideabi`(2)`arm-windows-gnu`(90)`aarch64-none-elf`(15)`aarch64-apple-darwin`(120)`x86_64-w64-mingw32`(113)などが、マクロの違う組込みで解析されていた(括弧は `-std=c17` で違うマクロの数)。
知らない構成(`riscv64-linux-gnu` 54、`i686-linux-gnu` 95)も `builtin:x86_64` になっていた。

**規則**: 組込みが三つ組の代わりに立つのは、clang がその三つ組で定義するマクロが、組込みの `clang_target` のものと**全部の版(c89 … gnu2x の 11 通り)で同じ**で、基本の型の大きさと整列(`type_layout`)も同じときだけ。
例外は `__NO_MATH_ERRNO__`(musl の三つ組で定義、glibc の三つ組で未定義)で、違ってもよい代わりに、**解析では clang の値に合わせる**(次の「差分」)。
判定は `tools/conformance/gen_c_builtin_triples.py` が clang に聞いて決め、結果の表 `languages/c/builtin_triples.py` を実行時に引く(実行時に clang は要らない)。`--check` は作り直して比べる(4 コアで 3〜5 分)。

- **三つ組の読み方**: clang のドライバと同じ正規化(`clang_predefined_rules.normalize_triple` = `llvm::Triple::normalize`。生成器が `-print-target-triple` と比べる)をして、「構成・OS・環境」の形(`triple_shape`)で引く。版の数字
  (`linux5.10` `gnueabihf5`)と成分の順は形に影響しない。大文字小文字は clang と同じく区別する(`ARM-linux-gnueabihf` は clang も拒否)。`arm-suse-linux-gnueabi` は `gnueabihf` と読む(LLVM の SUSE の規則。以前は `builtin:arm` で 40 個違った)。
- **ベンダー**は形に入れない。影響するのは `mti` + Linux + 環境なし(MIPS のツールチェーンになる。x86-64 では clang が落ちる)だけで、表の `VENDORS` にある。
- **差分**: 表の行は、組込みから変えるマクロを clang の値(定義しない、または本体)で持つ。`x86_64-linux-gnu` `aarch64-linux-gnu` `arm-linux-gnueabi` は `__NO_MATH_ERRNO__` を消し、`arm-linux-musleabihf`(組込みは `gnueabihf`)は `1` で足す。
  `targets.target_profile` が、組込みが `ORION_CLANG_TARGET` の三つ組に立つとき(暗黙でも、名前で指定しても)プロファイルの写しに当てる。GNU モードと厳密モードの両方に効く(厳密モードの表 `clang_predefined` も組込みの `clang_target` のものなので、同じ差分が要る)。
  差分は全部の版で同じ(違えば表に入れない)。変えてよい名前の上限は生成器の `CHANGEABLE`(今は `__NO_MATH_ERRNO__` だけ)で、値は clang の出力。ほかの名前が違う三つ組は `TargetMismatch`。
  生成器は、差分を当てた後に前処理系が実際に定義するマクロを、表の 320 形 × 11 版 × 2 モードで clang と比べ、差があれば止まる(実測 0)。GNU モードでは、組込みがわざと変えているもの(Clang 専用の名前、`__GNUC__` の 3 つ、`__VERSION__`: §3.1)を除く。
- **記録とキャッシュ**: 差分を当てたときは `preprocessor` に `target_macros`(`["-U__NO_MATH_ERRNO__"]` など)が入る。グラフのキャッシュの鍵には、以前からの `ORION_CLANG_TARGET` に加えてこれも入る。
- 生成器が聞いていない形は表に無く、`TargetMismatch` になる(聞く構成名は LLVM 18 が知る名前。clang は `armv2foo` のような名前も汎用の ARMv4T として受けるが、組込みは立たない)。

**組込みが立つ形**(どれも OS は `linux`):

| 組込み | 構成 | 環境: そのまま | 環境: `__NO_MATH_ERRNO__` を合わせる |
|---|---|---|---|
| `builtin:x86_64` | `x86_64` `amd64` | `musl` `musleabi` `musleabihf` | なし、`gnu`、`gnueabi` など(`gnux32` `muslx32` `android` `ohos` は立たない) |
| `builtin:aarch64` | `aarch64` `arm64` | `musl` `musleabi` `musleabihf` `muslx32` | なし、`gnu`、`gnu_ilp32` など(`android` `ohos` は立たない) |
| `builtin:arm` | `arm` `thumb` `armv4t` `thumbv4t` | `musl` `musleabi` `muslx32` | なし、`gnu` `gnueabi` `eabi` など |
| `builtin:arm-hf` | `arm` `thumb` と、`armv6kz` `armv6z` `armv6zk` とその `thumb` | `gnueabihf` `eabihf` | `musleabihf` |

(「など」は LLVM が知っていて Linux では意味のない環境の名前。全部は表の `ROWS`。)

**構成名だけの三つ組も例外にしない**(2026-12-24、ユーザの決定により例外を廃止)。`arm` `aarch64` `x86_64` は clang のマクロがどの組込みとも違う(一番近い組込みと `-std=c17` で 13・13・15 個、gnu の版で 15・15・17 個: `__linux__` `__WINT_TYPE__` など)ので、
設定を指定しなければ、ほかの三つ組と同じく `TargetMismatch`(文言は組込みごとの三つ組と、`orion-parser target make` で作った設定を名前で指定する方法を示す)。以前は既存のテストが使うため、組込みをそのまま使っていた(生成器の `KEPT`。表と実行時の分岐ごと消した)。
テストは `tests/graph/test_c_audit9_zf.py`。

**名前で指定した設定**(`--target` / `ORION_C_TARGET`)の扱いは以前と同じ: 構成が三つ組と違えば `TargetMismatch`。ARM は、組込みなら三つ組に組込みが立たないとき、また版か浮動小数点 ABI が違うときも `TargetMismatch`
(表が直ったので `arm-none-eabi` に `builtin:arm` を指定するとエラーになる。以前は通った)。x86-64 / AArch64 は構成だけを見る(`aarch64-none-elf` に `builtin:aarch64` を名前で指定すれば使う)。
Orion が知らない構成の三つ組(`riscv64-linux-gnu` など)に組込みを名前で指定するのも `TargetMismatch`(§12.22.18。以前は通った)。
構成名だけの三つ組も同じ規則に従う: `arm` には組込みが立たないので `builtin:arm` `builtin:arm-hf` を名前で指定しても `TargetMismatch`(以前は `builtin:arm` が通った)。`aarch64` `x86_64` は構成だけを見るので、同じ構成の組込みを名前で指定すれば使う(マクロは組込みのもの)。
`orion-parser target make` で作った設定は、マクロを三つ組と比べない(GCC のマクロは clang のものと同じにならない)。そのため置き場所に x86-64 Linux の設定があると、`x86_64-apple-darwin` でもそれを使う(以前と同じ)。**別の構成の三つ組でも使う**: §12.22.18 の「残る差」。

**`--target` のヘルプ**は同梱の組込みの一覧から作る(`targets.target_help`。`builtin:arm-hf` が抜けていた)。

**厳密モードの `__has_*` の表の欠け**(2026-12-23)。`gen_c_clang_predefined.py` が候補を clang の実行ファイルの文字列から集めていて、表を作った Windows 版の実行ファイルに単独の文字列として無い名前が抜けていた。
公式の `clang+llvm-18.1.8-x86_64-pc-windows-msvc` の `clang.exe` で確かめた: 属性・組込み・キーワードで足りなかった 212 個のうち 204 個がこの実行ファイルの文字列に無く、201 個は別の文字列の末尾
(`acosf` ← `__builtin_acosf`、`lockable` ← `scoped_lockable`、`__alignof__` ← `u11__alignof__`)、3 個(`cudart_builtin` `device_builtin` `nv_weak`)はどの文字列の末尾でもない。残り 8 個は、生成器が `__is_` で始まる名前を聞いていなかった
(`__has_builtin(__is_target_os)` など 6 個と、キーワード `__is_destructible` `__is_nothrow_destructible`)。`-W` の 11 個は Linux 版の文字列からも出ない: 警告の名前の表は長さの 1 バイトを名前の前に置くので、それが `+` `.` `5` などの文字のとき隣の名前とつながり、`-` の無い `effc++` `format=2` は候補の条件で落ちていた。定義のファイルから足した。
候補の集め方(§12.19 R9)を直して作り直した。前からある名前の値の変化は 0。Windows 版の実行ファイルの文字列を候補に使っても、できる表は同じ(値を答えるのは Linux 版の clang)。

| 種類 | 変更前 → 変更後(x86-64 の gnu と musl / ARM の 2 つ / AArch64) |
|---|---|
| `__has_builtin` | 1240 → 1446 / 4906 → 5112 / 1685 → 1891 |
| `__has_attribute` | 644 → 652 / 644 → 652 / 638 → 646 |
| `__has_c_attribute` | 952 / 944 / 940(変化なし) |
| `__has_feature`(`__has_extension` も) | 116(変化なし) |
| `__has_constexpr_builtin` | 161 → 164 |
| `__is_identifier` が 0(キーワード) | 122 → 126 |
| `__has_declspec_attribute` | 0(変化なし) |
| `__has_warning` | 987 → 998(その後 1006: §12.22.18) |
| `__is_target_arch` | 2 → 3 / gnueabihf 36 → 45・musleabi 34 → 43 / 3(その後、ARM の版は規則にした: §12.22.18) |

乱数で選んだ名前(種類ごとに 824〜1,625 個、表にある名前と無い名前)の値と綴りを、13 種類のマクロ × `x86_64-linux-gnu` `aarch64-linux-gnu` `arm-linux-musleabi` で clang `-std=c17 -pedantic-errors` と比べて差 0。
GNU モードはこの表を使わない(値は GCC 11 のもの: §3.1)。
**残る差**: 表は `-std=c17` の答えだけなので、ほかの版の厳密モードでは次が clang と違う(x86-64 で、実行ファイルの文字列だけにある候補を除いて数えた)。`__has_feature`: c89 / c94 / c99 / gnu89 / gnu99 で 14 個(`c_alignas` `c_atomic` `c_static_assert` …が clang では 0)。
`__is_identifier`: c89 `inline` `restrict`、c2x `bool` `true` `nullptr` `typeof` など 10 個、gnu の版で `asm` `typeof` など。`__has_builtin`: gnu の版で `alloca` `bzero` `index` など 24 個、`__has_constexpr_builtin`: gnu の版で `bcmp`。
(`__is_target_arch` の ARM の知らない版名は §12.22.18 で直した。)

**統合(Z と Zb)**: `GRAPH_SCHEMA_VERSION` は 20 → 21。判定(Z)と厳密モードの `__has_*` の表・
三つ組ごとの定義済みマクロ(Zb)が変わったので、それ以前に作ったキャッシュを使わせない。

#### 12.22.16 担当 Zc の項目(暗黙の int と知らない型名・宣言子の Sema の順・typo を訂正する前に処理されるもの・K&R の誤りの順・引き継いだプロトタイプ)

Checker 4 の指摘(段階 2 の退行と、§12.22.14 で実装済みとした規則の漏れ)への対応。正解役と組は §12.22.14 と同じ。**位置だけでなく文言も比べる**(以前の比較は位置だけで、同じ位置の別の誤りを 2 度見逃した)。
テストは `tests/graph/test_c_audit9_zc.py`(clang の位置と文言を埋め込んだ表)と `tests/conformance/c_pedantic/w9zc_*.c`。

**R1 暗黙の int か、知らない型名か**(`Parser::ParseImplicitInt`)。宣言指定子を読んでいて、型指定子がまだ無く、型名でない識別子 `x` が来たら、**次のトークンだけ**で決める:
- 次が `[` `(` `)` `;` `,` `=` `{` `:` か asm(GNU モードの `asm` を含む)なら `x` は宣言する名前(暗黙の int)。それ以外(識別子、数、`->`、`]`、宣言指定子、GNU の属性、ファイルの終わり …)なら **`unknown type name 'x'` をその場で**(後ろの何よりも先に)出す。`[[` は `[`。
  ただし **`x` より前に読んだ指定子どうしの衝突が先**(`static extern x y;` は `extern` で `cannot combine with previous 'static'`、厳密モードの `static static x y;` は 2 つ目の `static`)。例外は `_Thread_local` と `register` `auto` `typedef` の組で、指定子を全部読んでから調べるので `x` が先(2026-12-24 に直した。以前は指定子の衝突より `x` を先に出していた: §12.22.20)。
- 同じ名前のタグが見えていれば文言は `must use 'struct' tag to refer to type 'k'`(文の先頭の識別子も同じ)。
- 型名だけの所(`_Generic` の関連、`_Atomic( )`、`_Alignas( )`、`__builtin_offsetof` などの引数、enum の基底型)に暗黙の int は無い: 識別子は必ず知らない型名、`const` だけなら `expected a type`。`sizeof(const x)` は `x` で `expected ')'`。
- 引数の並びの `f(x, y)` は識別子の並び、`f(x y)` `f(x[3])` `f(int a, x)` `f(*x)` は指定子の無い引数。文の先頭の `x y;` は式(`use of undeclared identifier`)。
- GNU の属性で始まるブロックの要素は宣言(`__attribute__((unused)) x = 1;`)。続きが式なら `expected identifier or '('`(宣言済みの識別子も)、文なら `'unused' attribute cannot be applied to a statement`(文を読み終えてから)。制御文の本体と `case` `default` の後も同じ(§12.22.17 D2)。名前のラベルの直後の属性はラベルのもの。
- `(__extension__ int)1` は `int` で `expected expression`、`_Generic(1, __extension__ int: 1)` は `expected a type`。

**R2 typo を訂正する前に出るもの**(§12.22.14 Z1 の続き)。
- 未宣言の識別子が訂正される所(その構文の終わり)までに Sema が処理し終えた、**その識別子を含まない**部分式の誤りは先: `g(u, y.m)`、`y + u, y.m`。含むものは依存式で検査しない。例外は型を見ない検査(`__builtin_choose_expr(y, u, 1)` の条件、`__builtin_offsetof` の添字の型)。
- 条件(`if` `while` `switch` …)の型の検査は `)` で、本体より先(`switch (1.5) { case u: ; }`)。
- **構文の誤りとの順**: 足りないトークンに気付いた構文が、先に自分の中の typo を訂正するかどうかで決まる。括弧・添字・呼び出しの引数・条件・初期化子・`case` は訂正が先(`y = (x z);` は `x`)、
  式文の `;`、`?:` の `:`、`(T)(…)` の `)`、指示子と `offsetof` の `]`、専用の構文を持つ組込みの `,` は**足りないトークンが先**(`y = x z;` は `expected ';'`)。被演算子が無い誤り(`(x + )`)は常に先。
- `,` の後が式の始まりでない(宣言指定子、`{` `}` `if` `for` …)とき、clang はコンマ演算子を読まない(`isNotExpressionStart`): `(x, int)` の誤りは `,` の所。`(T)(x, int)` だけは式の並びとして読む。
- `goto *u;` の拡張は `*` を読んだ所(`u` より先)。`goto *e;` の `e` は `const void *` に変換できなければ誤り。
- 式の後の GNU の属性は構文の誤り(`y + 1 __attribute__((unused));`。以前は字句の段階で捨てて受理していた)。ビットフィールドの幅の後だけ書ける。

**R3 宣言子の Sema の順**(`Sema::ActOnDeclarator`)。1 つの宣言子を読み終えると: 暗黙の int → 指定子の `restrict` → 宣言子の型(外側の部分から。関数の部分では戻り値の型、`void` の引数、識別子の並び `a parameter list without types …`)→ `-Wstrict-prototypes` →
`_Noreturn` → 記憶域クラス → `inline` → `_Thread_local` → 属性(`_Alignas` は関数・typedef・`register` の変数に付けられない。値の検査 `requested alignment …` もここ)→ 再宣言(別の種類の記号、同じ有効範囲の再定義)→ 初期化子。
配列の大きさの**検査**(負、整数でない)は型の一部なので、属性・再宣言より先(`int x; int x[-1];` は大きさ、`int x; _Alignas(3) char x;` は整列)。大きさの**式**、引数の宣言、属性の引数の中の誤りは宣言子を読む間に出るので、上のどれよりも先。
(2026-12-24 に実装を合わせた: §12.22.20。以前は再宣言を大きさより先に、`_Alignas` の値を初期化子の後に調べていた。)
引数は 記憶域クラス・`inline` → 型 → 名前の重なり → 属性。メンバはビットフィールドの幅を読んでから。
- 次のトークンが宣言子の続きでも `;` でもない誤り(`static x : 3;` `int x(a) y;` `x __asm__("l") y;`)では、**宣言子の Sema が先、`;` の誤りが後**。ただしファイル有効範囲の関数の宣言子の後が本体でも `;` `,` `=` 指定子でもなければ
  `expected function body after function declarator` だけで、宣言子は処理されない。ブロックの中の `int x(a) {` は `function definition is not allowed here` が先。
- `typedef` の付いた関数定義は、K&R の宣言や Sema より先に `function definition declared 'typedef'`(宣言子の次のトークン)。`f(void) _Noreturn` は `'_Noreturn' keyword must precede function declarator`。
- 名前だけの宣言の無い宣言: `restrict` `inline` `_Noreturn` は両モードで誤り、`typedef` は厳密モードで `typedef requires a name`。`[[x]] int;` は `an attribute list cannot appear here`。
- メンバの宣言と型名の記憶域クラス・関数指定子は指定子を読み終えた所で(宣言子の中の誤りより先)。`struct s { int a }` の最後の `;` は無くてもよい(拡張。厳密モードだけ誤り)。

**R4 K&R の引数の宣言の誤り**(Z2 の漏れ)。並びの途中の誤り(未宣言の識別子、名前の重なり、名前違い、本体が無い …)より前の宣言の Sema の誤りは、その宣言が読み終わっていれば必ず先。関数の宣言子自身の Sema(R3 の全部)は `{` の後。
引数の宣言の中の関数の引数の名前も重なりを見る(`int f(a) int (*a)(int x, int x); {`。すべての関数の宣言子で同じ)。`f(a, b);` `f(a, b) __asm__("g") int a;` は定義ではない(識別子の並びの誤り)。

**R5 引き継いだプロトタイプ**(Z5 の漏れ。`Sema::MergeFunctionDecl`)。プロトタイプの後の `int f();`(同じ有効範囲)は先のプロトタイプの**正規の型**を引き継ぐ。正規の配列の型は要素の修飾子を自分に持つので、K&R の定義との「宣言した型どうし」の比較で
**先の型の側の**配列の要素の修飾子も無視される: `int f(const int (*)[2]); int f(); int f(a) int (*a)[2]; {…}` は受理、修飾子が K&R の側にだけあれば誤り。比較は段ごとで、そのまま適合する部分はそれ以上見ない。
- 組込みのライブラリ関数も同じ: `int strcmp();` は組込みのプロトタイプを引き継ぎ、後の食い違う宣言・定義は `conflicting types`、呼び出しは引数の個数も検査する(`int strcmp();` 無しの K&R の定義は警告どまり)。戻り値が違うか可変引数なら引き継がない。ブロックの中の `int abs();` はそのブロックの中だけ。
- `__typeof__(f) f;`(K&R の定義の後)は `int ()` として合併する: `char` などの引数があれば `conflicting types`。
- 呼び出しの引数の `void`: `passing 'void' to parameter of incompatible type …`、プロトタイプの無い所では `argument type 'void' is incomplete`。

**R6 ほか**: ファイルの終わりの誤りの位置は最後の改行の所(以前は次の行の 1 桁目)。`__builtin_offsetof` のメンバの検査(無いメンバ、構造体でない、配列でない、添字の型)。プロトタイプの中の後の引数の境界は前の引数の型を知る(`int f(char a, int b[sizeof(a)]);` の誤拒否を修正)。
属性の引数の `=`・`?:`・文の式。厳密モードの暗黙の int の文言は clang と同じ(以前は `unexpected 'x'`)。

**実装**: `pipeline.py` の `unknown_type_name`・`parameter_without_specifiers` と `implicit_specifiers`(指定子が無いことを表す、文字の無いトークン)・`typos_at_error`・`comma_ends_expression`・`after_attributes`・`report_prototypes`・`after_label_error`、
`declarations.py` の `specifiers_place`(指定子の立つ所)・`act_on_declarator`(構文の側で見つける Sema の誤り。先の誤りを探す解析の中では記録だけして読み進む = `collected_checks`)・`knr_definition_head`。
誤りは次の印を持ち、`source_map._semantic_error_before` が順を決める: `unacted`(まだ処理していない宣言子の名前。`("later", 名前)` は属性以後の段)・`begins`(その宣言の始まり)・`typo_end`(typo を訂正した所)・`acts_first`(誤りの前までが完成している)・`acted_from`・`knr`(そこまでの宣言に空の本体を付けて調べる)。
グラフの側は `SemanticChecks.acting_on` の値が同じ形で対応する。

**実測**(2026-12-23、`e5d02031` → 後、位置の一致。3 ターゲットとも後の数は同じ。「同じ位置で別の文言」は意図した言い換え(構文の誤り `unexpected 'x'`、拡張 `GNU extension (…) outside GNU mode` など)を同じとみなした数。x86-64):

| 組 | 本数 | GNU 位置 | 厳密 位置 | 別の文言 GNU | 別の文言 厳密 |
|---|---|---|---|---|---|
| kd(K&R の並び) | 1096 | 1007 → 1096 | 1010 → 1094 | 30 → 0 | 98 → 0 |
| kr(再宣言) | 1375 | 1374 → 1375 | 1374 → 1375 | 0 → 0 | 0 → 0 |
| kc(呼び出し・ライブラリ名) | 936 | 916 → 931 | 923 → 932 | 3 → 3 | 5 → 3 |
| ii(暗黙の int・知らない型名) | 2215 | 1809 → 2142 | 1854 → 2152 | 526 → 5 | 725 → 7 |
| tp(typo の順) | 2515 | 2282 → 2409 | 2196 → 2343 | 22 → 22 | 76 → 17 |

この 5 組で、以前一致していて合わなくなったものは 0 本。自分で作った変種(宣言子 1,472・式と構文の誤り 1,377・再宣言 867): 計 3,716 本で GNU 2812 → 3652、厳密 3001 → 3650、誤拒否 13 → 0。以前一致していて合わなくなったものは 1 本(`_Alignas(__builtin_offsetof(struct k, z)) int a = __builtin_offsetof(struct k, z);`。`_Alignas` の式を初期化子の後に調べている)。

**残る差**:
- 不完全な型の検査: `(enum x)1`、`_Generic` の関連、`_Alignas(struct x)`、`va_arg`、`_Atomic(struct x)`(仮の定義の誤りになる)。
- 属性の引数の式は型を検査しない(`aligned(y.m)`)、`_Generic` と複合リテラルを読まない。asm の被演算子の誤りの順。
- 指示子の中の代入 `[x = 1]`、`enum e` で終わるファイルの拡張、asm ラベルの括弧の誤りの位置、プロトタイプの中で初めて現れたタグの型(§12.22.14 の残る差のとおり)。
- 拡張のうち `__extension__` で黙らないもの(ExtWarn)の区別は `declaration does not declare anything` だけ。

#### 12.22.17 担当 Zd の項目(空ポインタ定数とポインタの比較・制御文の本体の宣言・寛容な解析の終わり・ベクトルの定数式・小さい差)

正解役は clang 18.1.8(3 ターゲット、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。テストは `tests/graph/test_c_audit9_zd.py`
(clang の**文言**も埋め込んだ表)と `tests/conformance/c_pedantic/w9zd_*.c`。以下の「エラー」は、断らない限り厳密モードだけ(clang の Extension / ExtWarn。GNU モードでは警告)。

**D1 空ポインタ定数とポインタの組**。空ポインタ定数は `Expr::isNullPointerConstant` のとおり: 値が 0 の整数定数式(`0` `0L` `'\0'` `1-1` 値 0 の列挙子)、または**それを 1 回だけ** `void *` へキャストしたもの。
ポインタ自身の修飾はよい(`(void * const)0`)が、指す `void` の修飾は不可(`(const void *)0`)。`(void *)(void *)0`・`(void *)(int *)0`・`__extension__ (void *)0`・`(0, (void *)0)`・`1 ? (void *)0 : (void *)0` は**違う**。`_Generic` の選ばれた枝と `__builtin_choose_expr` の選ばれた枝は通して見る。
| 組 | 判定 |
|---|---|
| `f == v`・`f != v`(関数ポインタと `void *`) | どちらかが空ポインタ定数なら可。違えば `equality comparison between function pointer and void pointer`(Extension) |
| `f < v`・`p < v`(`<` `>` `<=` `>=` と `void *`。空ポインタ定数でも、オブジェクトへのポインタでも) | `comparison of distinct pointer types`。両方が `void *` なら可 |
| 関数ポインタどうしの `<` など | `ordered comparison of function pointers`(型が違ってもこれが先)。`==` は型が適合しなければ `comparison of distinct pointer types` |
| ポインタと整数 | `==`: 空ポインタ定数なら可、違えば `comparison between pointer and integer`。`<` など: 0 なら `ordered comparison between pointer and zero … is an extension`、違えば `ordered comparison between pointer and integer` |
| `c ? f : v` | どちらかの枝が空ポインタ定数なら他方の型。違えば `pointer type mismatch`(式の型は `void *`)。オブジェクトへのポインタと `void *` は可 |
| 代入・初期化・引数・`return` | 右辺が空ポインタ定数なら可。違えば `… converts between void pointer and function pointer`(以前から) |

以前は比較と `?:` が空ポインタ定数を見ておらず、`f == (void *)0`(`f == NULL`)を厳密モードで拒否していた(minizip と Lua の計 9 本)。
あわせて: 型の分かる仮引数へ `void` の式を渡すと `passing 'void' to parameter of incompatible type …`、`...` や `()` の関数へは `argument type 'void' is incomplete`(両モード)。
実装: `c_types.null_constant` `comparison_types` `check_conditional_types` `conditional_ft` `check_conversion`。

**D2 制御文の本体の宣言**。clang 18 の `ParseStatement` は `if` `else` `while` `do` `for` `switch` の本体とラベルの後に宣言を**両モードとも診断なしで**受理する(変数、`typedef`、`_Static_assert`、タグ、関数の宣言。C17 の文法には無い)。
- **有効範囲**: 選択文・繰り返し文はそれ自身がブロックで、その本体も(複文でなくても)ブロック(C17 6.8.4p3、6.8.5p5)。`if (1) int x; x;` は未宣言、`int x; if (1) int x;` は可、`do int x; while (x);` の `x` は未宣言。
  条件の中のタグ・列挙子はその文の終わりまで(`if (sizeof(struct s { int a; })) ; struct s y;` は不完全型)、本体の式の中のものは本体の終わりまで。可変長配列の有効範囲もそこで終わるので、`goto L; for (int a[n]; 0;) ; L: ;` は可。
- **ラベルの後の宣言**(`L:` `case 1:` `default:` `case 1 ... 2:`)は C23 の拡張(`-Wc23-extensions`): GNU モードは可、厳密モードは `label followed by a declaration is a C23 extension`(`DiagnoseLabelFollowedByDecl`)。
  宣言を読んで**処理した後**に出るので、宣言の中の誤り(再定義、負の大きさ、未宣言の名前)が先。位置は宣言の最初の指定子。`L: __attribute__((unused)) int x;` の属性は `L` のもの(位置は `int`)、`case 1:` `default:` の後の属性は宣言のもの(位置は `__attribute__`)。
  `L: M: int x;` は `M` の分だけ。宣言は外側のブロックに属する(`L: int x; x = 1;` は可)。
- 本体やラベルの後の `__extension__` は式の始まりで、宣言には続けられない(`if (1) __extension__ int x;` は `int` で `expected expression`。`for (__extension__ int x;;)` も)。`__label__` も書けない。本体の関数定義は `function definition is not allowed here`。暗黙の `int` はブロックの宣言と同じ(名前の位置)。
- `case` がスイッチの外にある誤りは `:` を読んだ所(本体の誤りより先)、`default` は本体の後。`L: { L: ; }` の `redefinition of label` は外側の `L`(ラベルは文の後で処理される)。
- **グラフ**: 有効範囲を表す節点は作らない(clang の AST にも無い)。宣言の Var / Type / Ope は制御文の子(役 `then` `else` `body`)になり、cfg・dfg はブロックの中の宣言と同じ。関数・タグの再宣言の `decl_place` も同じ。
  文の式を定数として評価するときも、本体の有効範囲で名前を引く。静的な初期化子の中の `({ 文…; 値; })` は、評価できれば定数(以前は 2 文以上なら必ず誤りとしていた)。
実装: `pipeline.p_controlled` `p_gnu_labeled_declaration` `label_before_declaration` `after_statement`、`c_builder.controlled` `statement_scope` `item_edge`、`c_constant._controlled`。宣言をしない本体には有効範囲を作らない(数千段の `else if` で遅くならないように)。

**D3 寛容な解析が終わらない**。`int a[sizeof((int[4]){ [1 ... 2] = 1 })];`(厳密)、`_Alignas((int){({ 1; })}) int a;`(両モード)など、最初の誤りより前の Sema の誤りを探す寛容な解析(§13)が終わらず、メモリを使い続けた。
原因は `recovery._extent` が、宣言の `[ ]` `( )` の中の複合リテラルの `{`(直前が `)`)を**関数の本体**と見なしたこと: 中身を空文 `;` に置き換え、`{ ; }` がまた誤りになり、同じ所を置き換え続けた(上限を超えた後の「本体全体」の置き換えも同じ)。
- 括弧・角括弧の中の `{` は、対応する `}` の後でその括弧が閉じるなら本体ではない(閉じないなら `)` の書き忘れとして、以前どおり本体)。
- **進み方の保証**(`TolerantParse._progress`): 1 回のやり直しは、ソースのトークンを 1 つ以上取り除くか、型と仮定する名前を 1 つ増やす。どちらもしないやり直しが 3 回を超えて続いたら、その宣言の残りを丸ごと取り除く(トークン列が必ず短くなる)。どちらも有限なので、どんな入力でも終わる。

**F2 定数式の中のベクトルの値**(§12.22.14 Z4 の「土台が右辺値なら定数」の中身。`VectorExprEvaluator`)。評価器(`c_constant.Evaluator`)がベクトルの値を要素(整数・浮動小数点)の並びとして計算する:
- 複合リテラルを値として読んだもの(足りない要素は 0)、const の変数、スカラーのキャスト(ext ベクトルは各要素へ変換、GNU ベクトルはビットのまま)、ベクトルどうしのキャスト(ビットのまま。`F4` と `I4` も)、`__builtin_bit_cast`、`.xy` など複数の成分、
  構造体のメンバを演算に使ったもの(`((struct { I4 v; }){{1}}).v + 1`)、`?:`(スカラーの条件)、コンマ、`__extension__`、`_Generic`、`__builtin_choose_expr`、文の式。左辺値のまま成分を取ると定数でない(Z4)。
- 二項演算は要素ごとに、**要素の型のまま**(格上げしない。符号つきのあふれは折り返す)。片方がスカラーなら要素の型へ変換してから。`/ %` の 0 は定数でない(浮動小数点の `/ 0` は無限大)。`<< >>` の数は、負なら逆向き、幅以上なら幅 - 1(`(I4)1 << 33` は `INT_MIN`)。
- **比較の結果は -1 / 0**(要素と同じ幅の符号つき整数)、`!` も -1 / 0(要素の型。`unsigned` なら最大値)。**`&&` `||` は 1 / 0**(18.1.8 では符号を反転しない。両辺とも評価する)。
- 定数にならない: ベクトルの条件の `?:`、要素の添字 `v[0]`、`__builtin_convertvector`、`__builtin_shufflevector`、`__builtin_elementwise_*` `__builtin_reduce_*`(以前から)。
あわせて、型名の中で定義した名前の無い構造体の型を式の型として持つ(`((struct { I4 v; }){{1}}).v.x` の誤受理、`_Alignof(_Atomic struct { char a[8]; })` の誤拒否)。`((void)0, 3)` の左辺は副作用ではない。

**小さい差**:
- `for` の最初の節の宣言子の無い宣言: `for (int;;)` `for (typedef signed;;)` は GNU モードで可(警告)、厳密モードは `declaration does not declare anything` / `typedef requires a name`(`typedef` があればタグを宣言していても)。タグがあれば両モードとも `non-variable declaration in 'for' loop`(タグ名、無ければキーワードの位置)。
- 宣言子の無い `inline;` `_Noreturn struct s {…};` は `'inline' can only appear on functions`(両モード)。
- 型指定子の無い宣言子(`static x`)は、宣言子を読み終えた所で `type specifier missing`(後の asm ラベルのレジスタ名、`:` や余分な語より先。本体・ラベルの後・`for` の最初の節でも、ブロックの宣言と同じ)。名前のすぐ後が `( [ ) ; , = { :` でも asm でもなければ `unknown type name 'x'`(`ParseImplicitInt`)。
  ファイル有効範囲の関数の宣言子だけは `expected function body after function declarator` が先。`inline struct k x y;` は `;` の誤りより `'inline' can only appear on functions` が先。
  (実装は §12.22.16 の R1・R3 のもの。`declarator_without_type` は asm ラベルのレジスタ名の検査だけが使う。)
- `mode` は宣言の属性なので、型名の中では何もしない(`sizeof(int __attribute__((mode(DI))))` は 4)。
- `_Bool` の `ext_vector_type`: 可(`vector_size` は不可)。1 要素 1 ビットで、大きさは 2 のべきのバイト数に切り上げ。使えるのは比較・`& | ^ ~ !`・添字・代入。`+ - * / % << >> && ||` と、スカラーの条件の `?:` は `invalid operands to binary expression`、成分は `illegal vector component name`(名前の位置)。
- `register` 変数の asm ラベルは、ターゲットのレジスタ名(破壊リストと同じ表。`memory` `cc` は不可): `unknown register name 'foo' in asm`(文字列の位置)。空文字列は `cannot use an empty string literal in 'asm'`。
  ファイル有効範囲の `register long x __asm__("rsp");` は可(GNU C のグローバルレジスタ変数)。x86-64 では `esp` `ebp` `rsp` `rbp` 以外は `register 'rax' unsuitable for global register variables on this target`。
- asm の制約の文字はターゲットごとの表(`c_asm_constraints.py`。`tools/conformance/gen_c_asm_constraints.py` が clang から作る)で見る: 知らない文字は `invalid input / output constraint`、メモリだけの制約(ARM の `Q` `Uv` など)に右辺値は `invalid lvalue in asm input for constraint`、
  即値だけの制約の範囲外は `value '64' out of range for constraint 'I'`。
- 結合のある宣言どうしの種類の違いは、別の有効範囲でも `redefinition of 'x' as different kind of symbol`(`void f(void) { int x(void); } int x;`)。
- `-Wformat-pedantic`(`-Wpedantic` に含まれ、`-Wformat` には含まれない): `printf` の仲間の `%p` に `void *` 以外のポインタを渡すと `format specifies type 'void *' but the argument has type …`(引数の位置)。
  対象になる宣言(標準と型の違う自前の `printf` は対象外)・書式の文字列のたどり方・書式の解釈は §12.22.21(2026-12-24 に書き直した)。

**残る差**: `_BitInt(N)`(clang は C17 でも拡張として受理。字句・指定子・整数型のすべてに幅が要るので、この変更には入れていない)、列挙型の `ext_vector_type`、`scanf` の `%p`、大きさの合わないグローバルレジスタ変数、
同じ名前の `register` 変数の再定義や不完全な型と、知らないレジスタ名の順(`register struct q x __asm__("foo");`。clang はレジスタ名が先)、出力がメモリだけのときに番号で結んだ右辺値の入力(`"=m"(x) : "0"(1)`)、引数の `mode` の大きさ。

#### 12.22.18 担当 Ze の項目(構成を聞く所を 1 つに・`__has_warning`・`__is_target_arch`・知らない構成の三つ組)

正解役は clang 18.1.8。テストは `tests/graph/test_c_audit9_ze.py`(期待値はその場で clang に聞く)。

**構成は 1 か所で決める**(`targets.target_arch()`)。答えは `x86_64` `arm` `aarch64` のどれかで、`ORION_CLANG_TARGET` があればその三つ組の構成、無ければ選ばれた設定の構成。
三つ組の構成は、文字列の先頭でなく、clang のドライバと同じ正規化をした後の第 1 成分から読む(`triple_arch`。`linux-arm64-gnu` は AArch64)。環境変数や三つ組の文字列を直に見て決めていた 10 か所を、全部これに替えた:
`_Atomic` の格上げの幅(`c_decls.max_atomic_promote`)、幅 0 のビットフィールドの整列(`c_constant`)、組込み関数の表(`c_decls.builtin_target`、`pipeline` の 2 つ)、
引数の無い `aligned`(`c_layout`)、`long double` の桁(`c_vectors`)、レジスタ名(`c_types`)、あらかじめ宣言された型名(`system_headers` の 2 つ)。ほかの所で文字列を見ると `test_nothing_else_reads_the_triple` が落ちる。直った違い:

- `arm64-…` は `startswith("arm")` で 32 ビット ARM と読まれ、16 バイトの `_Atomic` 構造体の整列が 16 でなく元のままだった。
- 成分の順が違う三つ組(`linux-arm64-gnu` `linux-arm-gnueabihf`。clang は正規化して受け、組込みも正しく選ばれる)は、構成だけが x86-64 と読まれていた。
- `ORION_C_TARGET=builtin:arm` / `builtin:arm-hf` / `builtin:aarch64` だけを指定すると、`_Atomic` と幅 0 のビットフィールドの整列だけが x86-64 のものだった。

あらかじめ宣言された型名(`__int128_t`、SVE の型)と組込み関数の名前の表は、構文解析器を読み込んだときに 1 度だけ決まる(以前から)。1 つのプロセスの中で構成を変えて解析するとこの 2 つは変わらない。CLI の `--target` は読み込みの前に環境変数に入る。

**知らない構成の三つ組と、名前で指定した組込み**。`triple_arch` が答えを持たない三つ組(`riscv64-linux-gnu` `i686-linux-gnu`、clang も拒否する綴り)に組込みを名前で(`--target`、`ORION_C_TARGET`、同梱のフォルダのパス)指定すると `TargetMismatch`。
マクロが三つ組のものでないという §12.22.15 の理由は、ARM と同じ。x86-64 / AArch64 の三つ組の OS を見ないことは変えていない。

**`__has_warning`**(厳密モード)。候補の `-W` の名前を小文字で始まる名前だけに絞っていたので、`#warnings` `#pragma-messages` `CL4` `CFString-literal` `IndependentClass-attribute` `NSObject-attribute` `arc-performSelector-leaks`
`deprecated-objc-pointer-introspection-performSelector` の 8 個が抜けていた。定義ファイルからは、空白の無い文字列リテラルを全部候補にする(`DiagGroup<"…">` は必ず入る。名前の形では選ばない)。表は 998 → 1006 個で、値はどれも clang の答え。前からある名前の値の変化は 0。
被演算子は clang の読み方(`EvaluateFeatureLikeBuiltinMacro` と `FinishLexStringLiteral`)に合わせた: 普通の文字列リテラルを続けて書いてよく(`"-W" "all"`)、つないだ値を見る。エスケープは読む(`"-W\x61ll"`)。マクロは展開しない。`-W` で始まらないか 3 文字より短ければ
「__has_warning expected option name」(-pedantic-errors ではエラー)。かっこ、引数の数、文字列でないものの文言と位置も clang のもの。
clang は GNU モードでも `"-W" "all"` を受けるが、Orion の GNU モードは GCC 11 のとおり `__has_warning` を定義しない(§3.1 で決めたこと。変えていない)。

**`__is_target_arch`**(厳密モード)。llvm::Triple は ARM の版(`arm` `aarch64` `arm64` `arm64e` `aarch64_32` `arm64_32` の後ろ)に、1 文字か `v` + 数字で始まる名前なら何でも受け、知らない版は「版の指定なし」と読む(`armv32` は ARM の、`arm64v8` は AArch64 の三つ組で 1)。
規則は `clang_predefined_rules.arm_version`(`eb` = ビッグエンディアンの扱いも)。**三つ組の版でない版**(1 を返さないもの。37〜42 個)は有限なので、表 `target.other_versions` に clang の答えで持つ。生成器は 1 文字と、`v` + 数字 + 0〜2 文字の全部(14,000 個)を聞いて規則と比べる
(3 文字は 506,530 個全部を 1 度聞き、LLVM の知る版は `v5tej` だけ。候補の名前に出る版は `arm` と `aarch64` の両方で聞く)。
**`__is_target_vendor`** は三つ組のベンダーの綴りとの比較(`x86_64-pc-linux-gnu` で `pc` が 1、書かなければ `unknown`)。以前は設定の `clang_target` のもの(いつも `unknown`)だった。

**残る差**(ユーザの判断を待つもの。変えていない): 置き場所にある利用者の設定(と、パスで指定したもの)は、三つ組の OS と libc だけでなく**構成も**、Orion が知らない構成のときは見ない。Checker 4 の測定: 置き場所に x86-64 GNU の設定があると `riscv64-linux-gnu` と `i686-linux-gnu` は
エラーにならず、x86-64 GNU の設定で黙って解析される(`__x86_64__` が定義され、`long` は 8 バイト。i686 の clang では 4)。

`GRAPH_SCHEMA_VERSION` は 21 → 22(同じ三つ組の配置と定数の値が変わったので、前のキャッシュを使わせない)。

#### 12.22.19 統合(Zc・Zd・Ze)

`GRAPH_SCHEMA_VERSION` は 22 → 23(判定・本体の宣言のグラフ・定数の値が変わったので、それ以前に作ったキャッシュを使わせない)。3 人の規則(§12.22.16〜18)は全部成り立つ。重なっていた所は次のとおりにした:

- **型指定子の無い宣言子**: 判定(暗黙の int か知らない型名か)と順は Zc の R1・R3 の 1 組だけ。制御文の本体・ラベルの後・`for` の最初の節は Zd の文法で宣言になり、Zc の `specifiers_place` が "block" と答える。だから `if (1) static x y;` は `unknown type name 'x'`、`if (1) static x : 3;` は暗黙の int。
  文法が宣言を受けなかった間の回避策(本体の `__attribute__((unused)) x` をその場で報告する)は消した。
- **asm ラベル**: ラベルの文字列の接頭辞 → 暗黙の int → 宣言子の型・記憶域クラス・`inline`・属性(ラベルの後に書いたものも)→ レジスタ名 → ラベルの後の余分な語(`register inline int x __asm__("foo") y;` は `inline`、`register int x __asm__("foo") __attribute__((aligned(3)));` は `aligned`)。
  レジスタ名の誤りはラベルの次のトークンを読んだ所で出す(`register_variable` が覚え、`report_register` が出す)。
- **`for` の最初の節**の `non-variable declaration` / `declaration of non-local variable` は `Sema::ActOnForStmt` のもので、**文全体を読み終えてから**(`for (struct s;;) u;` は `u`、`for (static int x[-1];;)` は大きさ、`for (struct s;;) int x[-1];` は本体が先)。
- **ラベルの後の宣言の拡張**は ExtWarn なので `__extension__` では黙らない(`__extension__ ({ L: int x; })`。`extension_warning`)。
- **先の誤りを探す解析の補い方**(`completion`)に `while (0)` を足した: `do int x[-1] 5; while (1);` は切った所から `do` を閉じて調べる。
- 条件の中の未宣言の識別子は、本体の宣言子の誤りより先(`while (u) int x(a) __asm__("l") y;`、厳密モードの `case u: int x[-1];`)。
- **プロトタイプの引数の境界**: 前の引数の型を尋ねる前に覚えた「型不明」を使い回さない(`int f(int a[3][4], int b[sizeof(a[0]) - 15]);` の誤拒否。Zc の「大きすぎる配列」の検査と重なって現れた)。
- **宣言子の無い宣言**: `typedef requires a name` も `declaration does not declare anything` も宣言の**最初の指定子**の位置(`DS.getBeginLoc()`。`int typedef;` は 1:1)で、指定子の中の誤り(`typedef struct s { int x[-1]; };`)より後。文言は clang のもの。
  (2026-12-24 に訂正: 以前はここに「`typedef` の位置」と書き、実装もそうしていた。§12.22.20。)ラベルの後の宣言の拡張の文言も clang のもの(`label followed by a declaration is a C23 extension`)。
- **asm の制約**の「版の無い 32 ビット ARM か」は、三つ組の文字列でなく `targets.arm_without_version`(正規化した三つ組)で決める。

テストは `tests/graph/test_c_audit9_zi.py`(439 例 × 3 ターゲット。clang の位置と文言)。

**実測**(2026-12-23、位置の一致。GNU / 厳密。3 ターゲットのうち x86-64。ほかの 2 つの数が違うのは tg と、ARM の 0492e31a・Zd の kd・kc だけ):

| 組 | 本数 | 0492e31a | Zc | Zd | 統合 |
|---|---|---|---|---|---|
| kd | 1096 | 1007 / 1010 | 1096 / 1094 | 1007 / 1010 | 1096 / 1094 |
| kr | 1375 | 1374 / 1374 | 1375 / 1375 | 1374 / 1374 | 1375 / 1375 |
| kc | 936 | 916 / 923 | 931 / 932 | 926 / 930 | 931 / 932 |
| ii | 2215 | 1809 / 1854 | 2142 / 2152 | 1960 / 1994 | 2201 / 2208 |
| tp | 2515 | 2282 / 2196 | 2409 / 2343 | 2287 / 2214 | 2412 / 2357 |
| ve | 1240 | 1049 / 1048 | 1058 / 1057 | 1127 / 1118 | 1136 / 1127 |
| tg | 1208 | 1060 / 1065 | 1060 / 1065 | 1189 / 1194 | 1189 / 1194 |

Zc・Zd・Ze のどれかの最終版で位置が一致していて、統合で合わなくなったものは、3 ターゲット × 2 モードとも 0 本。Zc の宣言子の変種を制御文の本体・ラベルの後に入れたもの(1,500 本ずつ 3 組)で、ブロックの宣言としては合い、本体としては合わないものも 0 本。

**残る差**(統合の後に分かったもの。どれも本体や `for` に限らず、ブロックの宣言でも同じ。2026-12-24 に §12.22.20 で直したものは除いた): `__typeof__(1 = 2) q = <構文は正しい誤った初期化子>;`(`typeof` が先)、`for` の条件の `__builtin_choose_expr(y, u, 1)`(`requires a constant expression` が先)、`for` の最初の節の関数の宣言 `for (int x();;)`(`non-variable declaration` を出さない)、
厳密モードの `int a[vf()][({ int t = y; t; })];`(文の式の拡張が、前の境界の型の誤りより先。Zd 単独では合っていた。§12.22.16 の境界の検査の時点による)。

#### 12.22.20 担当 Zg の項目(宣言の誤りの順・`[[ ]]` の後の宣言・足りないトークンと外側の構文の検査・宣言や関数の終わりの誤り)

Checker 5 の指摘(`62290dfb` の退行と、§12.22.16・§12.22.19 で実装済みとした規則の漏れ)への対応。正解役と組は §12.22.14 と同じ。テストは `tests/graph/test_c_audit9_zg.py`(clang の位置と文言)と `tests/conformance/c_pedantic/w9zg_*.c`。`GRAPH_SCHEMA_VERSION` は 24。

**G1 `[[ ]]` の後の宣言**
- 宣言の始まりの `[[ ]]` が誤りになるのは、**名前を 1 つも宣言しないとき**だけ(`[[]] T;` `[[]] const T;` `[[]] _Atomic(int);`)。型指定子が来た後の typedef 名は宣言する名前なので、`typedef int T; [[]] typedef int T;`・`[[]] int T;`(隠す・再定義)は宣言(以前は GNU モードで誤拒否)。
- 名前の無い宣言の誤りは指定子を読み終えた所で出る(`[[]] struct s { int x[-1]; };` は大きさが先)。ファイル有効範囲で `struct` `union` `enum` があれば、そのキーワードの直後で `misplaced attributes; expected attributes here`(属性が空の `[[]]` でも)、それ以外と、ブロック・メンバ・`for` では `[[` で `an attribute list cannot appear here`。
- `__extension__ [[]]`: ファイル有効範囲では `[[ ]]` は指定子の途中のもの(次が `int` `static` `const` `_Alignas` などなら `an attribute list cannot appear here`、typedef 名・タグ・`typeof` なら型の属性)。ブロックでは `__extension__` の後に書けて、続きは宣言でも式でもよい(厳密モードの C23 の拡張は `__extension__` で黙らない)。
- typedef の再宣言は修飾子も同じでなければ `typedef redefinition with different types`(`typedef int T; typedef const int T;`。以前は見逃し)。

**G2 1 つの宣言子の誤りの順**(§12.22.16 の R3 の中身)。
1. 宣言子を**読む間**に出るもの(書かれた順。2026-12-25 までは、指定子の衝突を前の属性の引数より先に出していた。型の属性の段は §12.22.23 K4): 指定子の衝突、最初の宣言子より前の属性の引数、配列の大きさの式の中の誤り(`int a[y.m];`)、引数の宣言の Sema、宣言子の後の属性の引数(`section(1)` `aligned(u)`)、asm ラベルの文字列の誤り(空文字列は `register` でなくても誤り)。
2. 型: 暗黙の int・`_Atomic( )`・`restrict` → 外側の部分から、配列の要素・関数の戻り値・`void` の引数・`[*]`・`[static n]`・大きさの型と値。
3. 記憶域クラス・関数指定子 → 属性(`_Alignas` の値も)→ 可変長配列の置き場所 → 再宣言。変数の `void` もここ(初期化子より先。`extern` は除く)。
4. 初期化子を読んだ後: `illegal initializer`・`extern` の初期化・不完全型の変数(typo の訂正より先: `int x(void) = u;` は `illegal initializer`)→ typo → 変換・定数の検査。
- メンバは 2 → `ActOnField`(型、名前の重なり)→ 属性。**関数のメンバ**(`field 'x' declared as a function`)と柔軟配列は `ActOnFields`、つまり `}` を読んだ後。
- 配列の大きさ・引数の後の構文の誤り(`int x[u] 5;` `void (x 5` `int x[2 3]`)では、**宣言子が閉じていなければ** 2 以後は行われない。閉じていれば `;` の誤りより先。ブロックの中の関数定義と `typedef` の付いた定義は 2 以後より先。
- 未宣言の識別子が訂正された時点で、それを引数の並びに含む関数の宣言子や K&R の定義はまだ処理されていない(`int f(); int *f(a) char a[u]; {}` は `u`)。訂正の範囲は後ろの GNU の属性を含まない(`int x[u] __attribute__((aligned(u)));` は 1 つ目の `u`)。
- **後ろの誤りをきっかけに見つかった未宣言の識別子**の位置は、その式の終わりまで(`int b = u; int c[-1]; int g();` の厳密モードは `u`)。以前は、きっかけになった宣言の終わりまでの Sema の誤りを先にしていた。

**G3 足りないトークンと外側の構文の検査**(§12.22.16 の R2 の続き)。式を囲む構文の検査(条件の型、初期化・`return` の変換、配列の大きさ・`case`・列挙子・ビットフィールドの値、`goto *`)は、式を囲む `( )` を全部読んだ後: `switch ((2.5 w)) ;`・`int k = (p 1);` は `expected ')'`。`if` `while` `switch` 自身の `( )` は別で、条件の検査はその `)` より先(`if (sv 1) ;` は `sv` の型)。`__builtin_choose_expr` の条件の検査は 3 つの引数を読んだ後。

**G4 宣言・文・関数の終わりの誤り**
- `typedef requires a name` と `declaration does not declare anything` は宣言の最初の指定子の位置で、指定子の中の誤りより後。型は作られないので、名前の無い `__int128;` は ARM でも誤りでない。
- 未定義のラベル(`use of undeclared label`)は関数の本体を読み終えてから。`break` `continue` の置き場所、ラベルの重なりは、それより前の文の誤りより後。名前のラベルの後の宣言の前の GNU 属性はラベルのものなので、`label followed by a declaration …` より後。
- `;` の前の余分な `)` `]` は `extraneous ')' before ';'`(その括弧の位置)。宣言・式文・`_Static_assert`・K&R の引数の宣言だけ(`return` `break` `goto` `do … while ( )`、メンバの宣言は `;` が無い誤りのまま)。
- `struct` `union` の後に名前も `{` も無ければ、キーワードの位置で `declaration of anonymous struct must be a definition`。
- `(` の無い・閉じない `__attribute__` `__asm__` は、その語まで読んだ所で(前のトークンの誤りが先)。属性は語の直後、asm は次のトークンの位置。属性や asm を書けない所(式の始まり、括弧の宣言子の中、識別子の並び)ではその語の位置。
- `(...)` だけの引数の並びは宣言子の型の誤り(`ISO C requires a named parameter before '...'`。以前は構文の誤り)。閉じない `[[` は、厳密モードでは `[[` の拡張、GNU モードでは属性の並びの途中(`expected ','` / `expected ']'`)。
- 未完成の列挙型の変数は未完成の構造体と同じ(ブロックでは `variable has incomplete type`、ファイル有効範囲では仮の定義の誤り)。
- `void` の実引数は、仮引数の型がプロトタイプの中で初めて現れたタグでも誤り(`void g(struct z *); g((void)0)`)。

**実装**: 構文の側は `declarations.py` の `chunk_error`・`report_prototypes`(宣言子の部分の誤りを、宣言子を処理する所まで残す)・`attributes_without_name`・`no_name_extension`・`function_end_error`、`pipeline.py` の `inside_declarator`・`before_declarator`・`extraneous_bracket`・`placed_error`、`system_headers.py` の `_broken_group`。
グラフの側は `c_builder.declarator_held`(型の誤りと後の段の誤りを 2 つの組に残し、`bounds` が大きさの式を作った後に `release_declarator` で出す)・`func_held`(定義は引数を作った後)・`specs(hold_type=…)`・`plain_alignments`、`c_checks.about(…, written=True)`(式を囲む構文の検査)・`written_extent`、`c_decls.reject_before_typos`・`check_void_variable`。
`collected_semantic` の印に `("specifiers", 名前)`(指定された型。宣言子の部分より先)、`CParseError` に `later`(この範囲の Sema の誤りは後)が加わった。

**実測**(2026-12-24、`62290dfb` → 後、位置の一致。GNU / 厳密):

| 組(Checker 5) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| im | 1300 | 1189 → 1244 / 1219 → 1256 | 1160 → 1241 / 1198 → 1253 | 1189 → 1244 / 1219 → 1256 |
| od | 2000 | 1743 → 1926 / 1755 → 1931 | 1745 → 1926 / 1760 → 1933 | 1743 → 1926 / 1755 → 1931 |
| ty | 2000 | 1806 → 1843 / 1969 → 1969 | 1806 → 1843 / 1969 → 1969 | 1806 → 1843 / 1969 → 1969 |
| tys | 1977 | 1788 → 1825 / 1801 → 1832 | 1788 → 1825 / 1801 → 1832 | 1788 → 1825 / 1801 → 1832 |
| kn | 1500 | 1488 → 1498 / 1491 → 1498 | 1488 → 1498 / 1491 → 1498 | 1488 → 1498 / 1491 → 1498 |
| ct | 1500 | 1427 → 1500 / 1475 → 1500 | 1427 → 1500 / 1475 → 1500 | 1427 → 1500 / 1475 → 1500 |
| ctb | 1500 | 1422 → 1500 / 1474 → 1500 | 1422 → 1500 / 1474 → 1500 | 1422 → 1500 / 1474 → 1500 |
| sc | 1300 | 1287 → 1297 / 1290 → 1298 | 1287 → 1297 / 1290 → 1298 | 1287 → 1297 / 1290 → 1298 |
| pt | 2400 | 2389 → 2389 / 2388 → 2388 | 2389 → 2389 / 2388 → 2388 | 2389 → 2389 / 2388 → 2388 |
| vk | 1300 | 1294 → 1294 / 1277 → 1277 | 1292 → 1292 / 1277 → 1277 | 1294 → 1294 / 1277 → 1277 |
| as | 1600 | 1365 → 1511 / 1362 → 1508 | 1361 → 1506 / 1358 → 1503 | 1365 → 1510 / 1362 → 1507 |
| vg | 900 | 897 → 897 / 898 → 898 | 897 → 897 / 898 → 898 | 897 → 897 / 898 → 898 |
| sh | 1507 | 1366 → 1495 / 1497 → 1499 | 1366 → 1495 / 1497 → 1499 | 1366 → 1495 / 1497 → 1499 |
| pg | 798 | 797 → 797 / 765 → 784 | 797 → 797 / 765 → 784 | 797 → 797 / 765 → 784 |

| 組(Checker 4。3 ターゲットとも同じ) | 本数 | GNU | 厳密 |
|---|---|---|---|
| kd | 1096 | 1096 → 1096 | 1094 → 1095 |
| kr | 1375 | 1375 → 1375 | 1375 → 1375 |
| kc | 936 | 931 → 931 | 932 → 932 |
| ii | 2215 | 2201 → 2204 | 2208 → 2209 |
| tp | 2515 | 2412 → 2434 | 2357 → 2375 |
| ve | 1240 | 1136 → 1155 | 1127 → 1146 |
| tg(x86-64 / ARM / AArch64) | 1208 | 1189 / 1191 / 1193(同じ) | 1194 / 1197 / 1199(同じ) |

21 組・3 ターゲット × 2 モードで、`62290dfb` で一致していて合わなくなったもの 0、位置が同じまま文言が clang と違うようになったもの 0、新しい誤拒否 0(**この 0 はここに挙げた組の中だけの値**。Checker 6 が作った新しい 15 組では、統合後の版 `eb8f8583` に `62290dfb` からの退行が x86-64 で 253 判定、うち誤拒否 152 があった: §12.22.23)。本体・ラベルの後でだけ外れる宣言(ct と ctb の対)は 8 → 0 組。
自作の変種(この節の規則の周辺 6,000 本: 指定子 34 × 宣言子 33 × 属性 19 × 初期化子 24 × 終わり方 16 と、文 43 形): x86-64 GNU 3999 → 5715、厳密 4404 → 5753、合わなくなったもの 0。ARM / AArch64 は 4 本に 1 本で 0。Checker 5 の生成器を別の種で流した 12 組 17,300 本(x86-64)でも 0。
乱数で壊した入力(Checker 5 の seed 1・2、5,500 本 × 2 モード)の退行 43 判定のうち 42 が一致した(残り 1 は下の閉じない文字列。もとの不一致 1,660 判定のうち 438 が一致)。seed 1・2 と新しい seed 31(1,500 本)の 14,000 判定で、`62290dfb` で一致していて合わなくなったものは 0。

**残る差**(x86-64。件数は Checker 5 の im・od・kn の 4,800 本 × 2 モードのうちの判定数。多い形だけ):
- 関数の型の誤りより `'mode' attribute only applies to …` を先に出す(`int x(void)[2] __attribute__((mode(QQ)));`)。(`vector_size` と変数・メンバの `mode` の順は §12.22.22 の J5 で直した。件数は直す前の計 約 40 のうち。)
- `_Float16`(型名と見ない: `_Float16 [] = …` `long _Float16`、計 約 20)、宣言子の無い指定子の組の誤り(`long __int128 ...;` `auto unsigned _Float16 ==1;` は構文の誤りが先になる、計 約 15)。
- `enum` の後の構文の誤り: `enum x [u];` は `u`、厳密モードの `enum s ? 1 : 2;` は前方参照の拡張(計 12)。`signed x ==1;` は `invalid '=='`(6)。
- `enum e { E0 }; signed E0 : 3;` のように、列挙子の再宣言が構文の誤りより先の形、宣言の途中の `#pragma pack`、型名の中の記憶域クラスの後の構文の誤り(`(const static long x[2]) 1`)。
- 関数・typedef の `= { [-1] = 1 }`(捨てる初期化子の指示子は検査しない)、型名の後の `[[ ]]`(`volatile struct x [[]];`)。
- 閉じない `[[` の後の `;`(`int x[[;`)、`a[[0]`(`only allows consecutive left square brackets …`)、`int *[[ x;`。閉じない文字列と定数式の順(`enum { X = (int){3} " };` の厳密モード)。
- 仮引数の宣言子を読み終えた直後の構文の誤り(`int f(int (*g)(void a) 5);` は `void` の引数が先)、厳密モードの `int x[0] 5;` `int x[-1][0];`(長さ 0 の配列の拡張との順)、`__extension__ [[deprecated]];`。
- `typeof` の被演算子の代入の誤りと初期化子の順、`for` の条件の `__builtin_choose_expr(y, u, 1)`(§12.22.19 の残る差のとおり)。

#### 12.22.21 担当 Zh の項目(書式の `%p`・asm の被演算子の順・`aligned` の引数・文字列の初期化子・`__extension__` の範囲・`ms_struct`)

Checker 5 の報告(`docs/handoff/2026-12-24-checker5-report.md`)の §4〜§6 のうち、書式・asm・属性の値の項目。正解役は clang 18.1.8(3 ターゲット、`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`)。
テストは `tests/graph/test_c_audit9_zh.py`(clang の文言も埋め込んだ表)と `tests/conformance/c_pedantic/w9zh_*.c`。グラフのスキーマは 25。

**`-Wformat-pedantic`(`c_analysis_warnings.py`)**
- `#pragma GCC|clang diagnostic` の組: `-Wformat-pedantic` は `-Wpedantic` と `-Weverything` に含まれる。`-Wformat` `-Wformat=2` `-Wall` `-Wextra` には含まれない。判定に使う位置は引数の位置(呼び出しの途中の `#pragma` も効く)。`error "-Wpedantic"` の後は GNU モードでもエラー。
- 対象になる関数:
  - `printf` `fprintf` `sprintf` `snprintf` `scanf` `fscanf` `sscanf` は、**最初の宣言の型が組込みの型と両立するとき**だけ(`Sema::AddKnownFunctionAttributes`)。`void printf(const char *, ...);`、`int const` の戻り値、`char *` の引数、`long snprintf(…)`、`FILE` が宣言されていない `fprintf` は対象外。`static` のものも対象外。後から別の宣言をしても変わらない。
  - `__builtin_` の付く版と `__builtin___*_chk`。`asprintf` は名前だけで対象(型も `static` も見ない)。
  - `format(kind, m, n)` の付いた関数。kind は `printf` `printf0` `freebsd_kprintf` `os_log` `os_trace` `scanf`(前後の `__` は無視)。`gnu_printf` `syslog` `kprintf` は clang が属性ごと捨てるので対象外。`n` が 0 なら調べない。`m` `n` は整数定数式として評価する。再宣言の属性は足し合わせる。
  - 関数へのポインタの変数・引数・メンバに付いた `format`(`p("%p", q)`、`s->log("%p", q)`、`(&f)(…)`)。`(*p)(…)` と、typedef に付いたものは調べない。
- 書式の文字列(`checkFormatStringExpr`): かっこ・キャスト・`__extension__`・`_Generic`・`__builtin_choose_expr` の中、`?:` の両側(条件が定数なら選ばれる側だけ。左が文字列でなければ右は見ない)、整数定数の足し引き、`&"…"[n]`(かっこの付かない添字だけ)、要素が `const` の配列と `const char *const` の変数の初期化子、`format_arg` の付いた関数の引数。コンマ式・複合リテラル・メンバ・`char *const` は文字列とみなさない。
- 書式の解釈(clang の `ParsePrintfSpecifier` / `ParseScanfSpecifier`): 知らない変換は引数を使わない(`"%y %p", p` の `%p` は `p`)。`%1$` の番号・`*` の幅と精度・`%{…}` の注記・`I64` `w` などの長さを読む。終わっていない指定子、足りない引数、番号の有無の混在、`int` でない `*` の引数で、そこから先は調べない。
- `scanf` の `%p` は `void **` 以外の「ポインタへのポインタ」で同じエラー(`'void **'`)。`char *` への `%p` も対象(clang 18 は文字型を例外にしない)。

**asm の検査の順(`c_types.py` の `check_asm`)**
- パーサは普通の文字列リテラルかどうかだけを調べ、残りはグラフの段で、文の `)` を読んだ所の検査として clang の `ActOnGCCAsmStmt` の順に行う: 出力を 1 つずつ(制約 → 式)、入力を 1 つずつ(制約 → 式)、破壊リスト、テンプレート、選択肢の数と結ばれた組(出力 → 入力の順)、名前の重複(名前の順に並べて最初の重なり)。最初の誤りで終わる。
  被演算子の式そのものの誤りは、その前に式の順で出る。寛容な解析と、グラフを作らない構文解析は、これまでどおりパーサが型の要らない検査をする。
- 追加した検査: レジスタを許す制約に `void` の入力(`invalid type 'void' in asm input for constraint 'r'`)、不完全型の被演算子(`dereference of pointer to incomplete type …`)、結ばれた組の型(`unsupported inline asm: input with type … matching output with type …`)。型 `void` の式は左辺値でない(`"m"(*vp)`)。
- テンプレートの `%{` `%}` は文字。番号は 32 ビットで折り返す。
- `asm goto` で `:` があってラベルの節が無いと `expected ':'`(`)` の位置。制約の検査より先、被演算子の式の誤りより後)。`goto` の無い 4 つ目の `:` は、その位置で `expected ')'`。

**属性の引数の式(`c_attributes.py`)**
- `aligned` `vector_size` `ext_vector_type` などの引数を、整数定数式として評価して配置に使う(列挙子、`sizeof` / `_Alignof` の型名、キャスト、`?:`、`_Generic`、`__builtin_offsetof` …)。型名と `_Generic` などは、その部分の文字列を C の構文解析器に渡して読む(typedef 名は前に宣言する)。
- 引数の型名の誤り: 不完全型の `sizeof`、負と 0 の境界、`void` と関数型の `sizeof`(拡張)、`_Generic` の不一致、`offsetof` のメンバ。引数の後の余分な語は、前のトークンの終わりで `expected ')'`。宣言されていない名前は、その後の `expected ')'` より先。属性の間のコンマが無いときは、前の属性の終わりで `expected ')'`。
- 引数の式の型の誤り(`vf() + 1`、`*vf()`、`ks.z`、`~g` …)は、普通の式と同じ検査を式の内側から順に行う。宣言されていない関数の呼び出しはその場で、ほかの宣言されていない名前(綴りの訂正が遅れるもの)は引数を読み終えた所で報告する。拡張(`?:` の省略など)と `expected expression` は綴りの誤りより先。
- 2 のべき乗の検査は `APSInt::isPowerOf2`: 型の最小の負の数も通る(`aligned(1 << 33)` は `1 << 31` に畳まれ、受理)。配置に使う値はビット数を `unsigned` で持つので、2^29 バイト以上は 0(指定なし)になる。
- 列挙型の `aligned` はその型の整列を置き換える。`_Alignas` が弱すぎるかの検査は、同じ宣言の `aligned` と合わせた最大で行う。

**初期化子と `__extension__`**
- `__extension__` `_Generic` `__builtin_choose_expr` の中の文字列リテラルは、配列をそのまま初期化する(`IsStringInit`)。グラフには書かれたままの式を残す。配列を複合リテラルで初期化するのは拡張(`initialization of an array of type … from a compound literal …`)、要素の型・長さの違うものは `cannot initialize array of type …`。
- `__extension__` で始まる宣言・関数定義・メンバは、その終わりまでの clang の Extension を黙らせる(関数の本体の中も)。ExtWarn は黙らせない: `_Alignof` の式、末尾のラベル、文言の無い `_Static_assert`、古い指示子、`=` の無い指示子、型の無い `_Complex`、可変長配列を定数に畳むもの、可変長の型のメンバが末尾に無いもの、`main` の宣言。関数定義の後の `;` も対象外。
- `_Float16` `__fp16` `__bf16` `__float128` は、システムヘッダの外では宣言される名前にならない(`typedef _Float16;` は名前の無い typedef)。
- `void *` の間接参照(ExtWarn)は、`sizeof` `_Alignof` `__typeof__` と `_Generic` の制御式の中では報告しない。

**`ms_struct`**(属性と `#pragma ms_struct on|off|reset`): `ItaniumRecordLayoutBuilder` の `IsMsStruct` の規則。ビットフィールドは型の大きさの記憶単位に入れ、大きさの違う型・入らない幅・0 幅で単位を替える。0 幅はビットフィールドの後でだけ効く。組込み型のメンバは大きさに整列する。共用体では記憶単位の全部を取る。名前の無いものも整列に効く。

**深さ**: `a + b + …` の左の連なりは、定数の評価の深さに数えない(600 項のベクトルの和)。

**実測**(2026-12-24、`62290dfb` → 後。位置の一致、GNU / 厳密。書いていない組は同じ)

| 組 | 本数 | x86-64 | ARM(musl) | AArch64 |
|---|---|---|---|---|
| as | 1600 | 1365 → 1441 / 1362 → 1438 | 1361 → 1437 / 1358 → 1434 | 1365 → 1438 / 1362 → 1435 |
| ty | 2000 | 1806 → 1846 / 1969 → 1969 | 同じ | 同じ |
| tys | 1977 | 1788 → 1824 / 1801 → 1834 | 同じ | 同じ |
| pg | 798 | 797 → 798 / 765 → 773 | 同じ | 同じ |
| im | 1300 | 1189 → 1191 / 1219 → 1221 | 1160 → 1162 / 1198 → 1200 | 1189 → 1191 / 1219 → 1221 |
| tp | 2515 | 2412 → 2434 / 2357 → 2377 | 同じ | 同じ |
| ve | 1240 | 1136 → 1165 / 1127 → 1156 | 同じ | 同じ |
| ii | 2215 | 2201 → 2201 / 2208 → 2209 | 同じ | 同じ |
| 型の配置(`lay.py`、GNU。厳密も同じ) | 606〜611 | 598 → 608 / 608 本 | 602 → 611 / 611 本(gnueabihf も) | 597 → 606 / 606 本 |

21 組・3 ターゲット × 2 モードで、一致していて合わなくなったもの 0、文言が clang と違うようになったもの 0、新しい誤拒否 0(**この 0 はここに挙げた組の中だけの値**。Checker 6 が作った新しい 15 組では、統合後の版 `eb8f8583` に `62290dfb` からの退行が x86-64 で 253 判定、うち誤拒否 152 があった: §12.22.23)。

**残る差**
- 破壊リストと被演算子のレジスタの衝突(`"=a"(i) : : "rax"`。`asm-specifier for input or output variable conflicts with asm clobber list`)、x86-64 の `x` `y` `t` `k` の大きさの検査(`invalid output size for constraint '=x'`)は受理してしまう(以前から。手書きの例で 8 形と 5 形)。
- 被演算子の式の誤りと、ワイド文字列の制約・破壊リストの順(`L"r"(u)`、`"r"(i.m) : L"r"`)。`goto` の無い 4 つ目の `:` の後がラベルでないとき(`: : : : 5`)。
- 属性の引数の中でタグを定義する型名(`aligned(sizeof(struct q { int a; }))`、`aligned(sizeof(enum { A }))`)は拒否する(以前から。誤拒否 2 形)。
- `#pragma GCC diagnostic error "-Wformat"`(`-Wall` `-Wmost` も)で上げられる書式の警告は、長さの無い `%d %i %u %o %x %X` にポインタを渡したものだけを報告する。余分な引数、足りない引数、`%ld` `%s` の型の違い、`%lp`、知らない変換は報告しない。
- `struct s { __extension__ _Static_assert(…); };`(clang は型指定子が無いとして拒否)は受理する。`const char *const s = s;` を受理する(clang は定数でないとして拒否。書式に使うと clang が異常終了する)。

#### 12.22.22 統合(Zg・Zh)

`GRAPH_SCHEMA_VERSION` は 26(24 = Zg、25 = Zh)。2 人の規則(§12.22.20・§12.22.21)は両方とも成り立つ。競合は次のとおりにした。

- **誤りを残す仕組み**(`c_checks.reject` / `hold` / `release`): Zg は宣言子の誤りを組に残して大きさの式の後で出し、Zh は属性の引数の誤りに「始まりが無い」印(`attribute_errors`)を付けて順を保つ。両方を残し、残した誤り(`hold` の返す組、6 つ組)にその印も持たせて、出すときに戻す。
  これが無いと、Zg の時点まで待った属性の引数の誤りが、普通の式の誤りとして並べ直される。
- **`_Alignas` の検査**(`check_alignas`): 時点は Zg(属性と同じ段)、値は Zh(同じ宣言の `aligned` も整数定数式として評価し、合わせた最大で弱すぎるかを見る)。Zg の `attribute_alignment`(数値の直書きだけ)は要らなくなったので消した。
- **`__extension__` の範囲**(`extension_marks`): Zh の (積み重ねの高さ, 位置) の組に、Zg の「`__extension__` の後の `[[ ]]`」のトークンの並べ方を合わせた。
- **定義の無いラベルと `asm goto`**: Zg の「ラベルは関数の本体を読み終えてから」で clang と同じ順になるので、Zh がラベルの報告の前に asm の検査を流していた回避策(`deferred_asm`)は消した。

2 人の規則が重なる所のために足した規則(clang 18.1.8 で確かめたもの):

- **J1 `_Alignas` と属性の順**。`_Alignas` の値の誤り(2 のべき乗でない・定数でない)は、ほかの属性と同じ列に**書かれた順**で並ぶ(`_Alignas(3) int a __attribute__((aligned(3)));` は `_Alignas`、`__attribute__((aligned(3))) _Alignas(3) int a;` は `aligned`)。弱すぎる整列(`less than minimum alignment`)だけは全部の属性の後。
  不完全な型(`_Alignas(1) int x[] = { 1 };` `_Alignas(1) extern int x[];`)では調べない。可変長配列は要素の整列で調べる(初期化子があるときは、定数の配列に畳む拡張の後)。
- **J2 指定子と宣言子の中の式の誤り**(`operand_errors`): `_Alignas( )` の式の中の誤り(`_Alignas(y.z)` `_Alignas(sizeof(struct q))` `_Alignas(sizeof(void))` `__builtin_choose_expr` の条件)は指定子を読む所で出る。その前に書いた属性の引数が先。仮引数(K&R の宣言も)では、大きさの式の誤り → 後の属性の引数。
  評価しない被演算子(`sizeof(*vp)` `_Generic(*vp, …)` `__typeof__(*vp)`)の中の `void *` の間接参照と `&*vp` は、属性の引数の中でも誤りでない。`__extension__` で始まる宣言は、その属性の引数の中の拡張も黙らせる。
- **J3 属性の引数の中の、字句解析が拒否する数値**(`aligned(08)`): その引数の中の別の誤り・その属性が付く宣言子の Sema の誤りより先(`int a[-1] __attribute__((aligned(08)));` は `08`)。
- **J4 メンバ・仮引数・K&R の宣言の属性**: 名前の後に書いた属性の誤りは、その宣言子の型の誤り(`void` の引数、関数の配列)より後。まだ処理していない宣言子(`x : u, y[-1];` の `y`)の指定子の属性の誤りは、先の宣言子の誤りの後。
  K&R の定義では、識別子の並びの後の属性の引数 → 引数の宣言(記憶域クラス → 暗黙の int → 型 → `parameter named 'x' is missing` → 属性)。本体が続かない頭(`int f(a) __attribute__((aligned(3))) __extension__ int a;`)の属性は調べない。`struct` の `}` の後の属性の引数は `ActOnFields`(関数のメンバ・柔軟配列)より先で、そこではその構造体はまだ不完全(`struct z { … } __attribute__((aligned(sizeof(struct z))));`)。`expected ';' after struct` は本体の中の誤りより後。
- **J5 `vector_size` と `mode`**(`made_type_errors`): 指定子の `vector_size` の誤りは指定された型のもの(宣言子の部分より先)、宣言子の後の `vector_size` は配列の大きさの後、`mode` は宣言の属性の列に書かれた順。どれも再宣言と初期化子より先(以前は初期化子の後)。
  名前のラベルの後の GNU 属性はラベルのもの(`L: __attribute__((vector_size(16))) int x;` の `x` は `int`。`case 1:` `default:` の後は宣言のもの)。配列の大きさが整数でない誤りは、どの検査が先に型を尋ねても配列のもの。
- **J6 `__extension__` の終わり**: 宣言の最後の `;`(関数定義は `}`)を読んだら、次のトークンはもう範囲の外(`__extension__ typedef int T; [[]] int x;` の `[[ ]]` は厳密モードの誤り)。`declaration does not declare anything` は ExtWarn なので `__extension__` では黙らない。
  名前の無い宣言の誤りの位置は、ブロックの外では前の属性の始まり(`__attribute__((unused)) T;`)。`typedef requires a name` だけは、`__extension__` の後のときに限る。
  ブロック・メンバ・引数の始まりの GNU 属性の後の `[[ ]]` は、型の指定子の途中のもの(次が `int` `const` などなら `an attribute list cannot appear here`)。
- **J7 閉じない `__attribute__` / `__asm__`**: 位置は `)` が要る所(`__attribute__((aligned(8)) x;` は 2 つ目の `)` の後)。それまでに読んだ属性の引数の誤りは先、宣言子の Sema は後。閉じ括弧の間に空白のある `__attribute__((aligned(4) ))` は正しい(Zh の版だけの誤拒否で、乱数の入力で見つけた)。文の `__asm__` は構文解析器がそのまま読んで、止まった所で報告する。`__attribute__(unused)` は `expected '(' after '('`(以前は受理)。
- **J8 書式**: `%p` の検査は呼び出しを読み終えた所(`printf("%p", (p 1))` は `expected ')'`)で、未宣言の名前を含む呼び出しと、配列の大きさの中の呼び出しでは調べない。
- そのほか、合わせている間に見つけた以前からの違い: `_Generic` の不完全な型・関数型の関連(`_Generic(*vp, void: 8)`)を誤りにする。可変長配列の初期化の誤りは、`{ }` で囲まないときは名前の位置(`char s[n] = "ab";`)、`= {}` は受理(GNU モードの誤拒否)。
  前の仮引数が隠す名前を使う仮引数の大きさ(`char *n; int f(int n, int a[n * 2]);`)の誤拒否。

テストは `tests/graph/test_c_audit9_zj.py`(clang の位置と文言、3 ターゲット × 2 モード)と `tests/conformance/c_pedantic/w9zj_*.c`。

**実測**(2026-12-25、固定した木 `45f63c6d`。位置の一致、GNU / 厳密。x86-64 と ARM は `62290dfb` → Zg → Zh → 統合、AArch64 は `62290dfb` → 統合)

| 組(Checker 5) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| im | 1300 | 1189 → 1244 → 1191 → 1248 / 1219 → 1256 → 1221 → 1259 | 1160 → 1241 → 1162 → 1245 / 1198 → 1253 → 1200 → 1256 | 1189 → 1248 / 1219 → 1259 |
| od | 2000 | 1743 → 1926 → 1743 → 1955 / 1755 → 1931 → 1755 → 1956 | 1745 → 1926 → 1745 → 1955 / 1760 → 1933 → 1760 → 1957 | 1743 → 1955 / 1755 → 1956 |
| ty | 2000 | 1806 → 1843 → 1846 → 1886 / 1969 → 1969 → 1969 → 1969 | 1806 → 1843 → 1846 → 1886 / 1969 → 1969 → 1969 → 1969 | 1806 → 1886 / 1969 → 1969 |
| tys | 1977 | 1788 → 1825 → 1824 → 1864 / 1801 → 1832 → 1834 → 1868 | 1788 → 1825 → 1824 → 1864 / 1801 → 1832 → 1834 → 1868 | 1788 → 1864 / 1801 → 1868 |
| kn | 1500 | 1488 → 1498 → 1488 → 1498 / 1491 → 1498 → 1491 → 1498 | 1488 → 1498 → 1488 → 1498 / 1491 → 1498 → 1491 → 1498 | 1488 → 1498 / 1491 → 1498 |
| ct | 1500 | 1427 → 1500 → 1427 → 1500 / 1475 → 1500 → 1475 → 1500 | 1427 → 1500 → 1427 → 1500 / 1475 → 1500 → 1475 → 1500 | 1427 → 1500 / 1475 → 1500 |
| ctb | 1500 | 1422 → 1500 → 1422 → 1500 / 1474 → 1500 → 1474 → 1500 | – → 1500 → 1422 → 1500 / – → 1500 → 1474 → 1500 | 1500 / 1500 |
| sc | 1300 | 1287 → 1297 → 1287 → 1297 / 1290 → 1298 → 1290 → 1298 | 1287 → 1297 → 1287 → 1297 / 1290 → 1298 → 1290 → 1298 | 1287 → 1297 / 1290 → 1298 |
| pt | 2400 | 2389 → 2389 → 2389 → 2389 / 2388 → 2388 → 2388 → 2388 | 2389 → 2389 → 2389 → 2389 / 2388 → 2388 → 2388 → 2388 | 2389 → 2389 / 2388 → 2388 |
| vk | 1300 | 1294 → 1294 → 1294 → 1294 / 1277 → 1277 → 1277 → 1277 | 1292 → 1292 → 1292 → 1292 / 1277 → 1277 → 1277 → 1277 | 1294 → 1294 / 1277 → 1277 |
| as | 1600 | 1365 → 1511 → 1441 → 1587 / 1362 → 1508 → 1438 → 1584 | 1361 → 1506 → 1437 → 1582 / 1358 → 1503 → 1434 → 1579 | 1365 → 1583 / 1362 → 1580 |
| vg | 900 | 897 → 897 → 897 → 897 / 898 → 898 → 898 → 898 | 897 → 897 → 897 → 897 / 898 → 898 → 898 → 898 | 897 → 897 / 898 → 898 |
| sh | 1507 | 1366 → 1495 → 1366 → 1495 / 1497 → 1499 → 1497 → 1499 | 1366 → 1495 → 1366 → 1495 / 1497 → 1499 → 1497 → 1499 | 1366 → 1495 / 1497 → 1499 |
| pg | 798 | 797 → 797 → 798 → 798 / 765 → 784 → 773 → 792 | 797 → 797 → 798 → 798 / 765 → 784 → 773 → 792 | 797 → 798 / 765 → 792 |

| 組(Checker 4) | 本数 | x86-64(ほかの 2 つも同じ。違うのは tg だけ) |
|---|---|---|
| kd | 1096 | 1096 → 1096 → 1096 → 1096 / 1094 → 1095 → 1094 → 1095 |
| kr | 1375 | 1375 → 1375 → 1375 → 1375 / 1375 → 1375 → 1375 → 1375 |
| kc | 936 | 931 → 931 → 931 → 931 / 932 → 932 → 932 → 932 |
| ii | 2215 | 2201 → 2204 → 2201 → 2208 / 2208 → 2209 → 2209 → 2212 |
| tp | 2515 | 2412 → 2434 → 2434 → 2458 / 2357 → 2375 → 2377 → 2397 |
| ve | 1240 | 1136 → 1155 → 1165 → 1184 / 1127 → 1146 → 1156 → 1175 |
| tg | 1208 | 1189 → 1189 → 1189 → 1189 / 1194 → 1194 → 1194 → 1194 |

tg の統合は ARM 1191 / 1197、AArch64 1193 / 1199(`62290dfb`・Zg・Zh と同じ)。型の配置(`lay.py`)は 4 つの三つ組とも全部一致(608・611・611・606 本、両モード)。

| 自作の変種(x86-64) | 本数 | 62290dfb → Zg → Zh → 統合 |
|---|---|---|
| Zg の変種(13 組) | 24800 | 21647 → 24062 → 21770 → 24398 / 22425 → 24241 → 22506 → 24500 |
| Zh の変種(最終の 3 組と、途中の 9 組) | 14781 | 7997 → 8073 → 12827 → 13076 / 7832 → 7904 → 12888 → 13087 |
| 統合のための変種(宣言子の形 × 属性・asm・書式・`__extension__`、5 組) | 24000 | 18641 → 19798 → 20520 → 22885 / 18299 → 19413 → 20307 → 22679 |

**下に挙げる組の中では**、`62290dfb`・Zg・Zh のどれかで位置が一致していて統合後に合わなくなったもの 0、位置が同じまま文言が clang と違うようになったもの 0、新しい誤拒否 0、時間切れ 0。新しい入力では成り立たない(Checker 6 の 15 組、x86-64 で退行 253 判定・うち誤拒否 152: §12.22.23)。組は(Checker 4 の 7 組 63,510 判定、Checker 5 の 14 組 129,492 判定、最小例、型の配置、上の自作の変種。Zg の変種は x86-64 の全部と ARM・AArch64 の 7,600 本。
AArch64 の Zg・Zh との比較は、統合後に位置か文言が clang と違うものだけを両方の版で流して確かめた)。乱数で壊した入力(seed 1・2・31、14,000 判定)は Zg 12,422 → 統合 12,885、退行 0、寛容な解析の内部エラーは 100 → 92(新しく増えた入力 0)。
Zh の版は、閉じ括弧の間に空白のある属性の誤拒否のために、この入力では `62290dfb` より一致が少なかった(11,167。統合で直した)。
`check_c_cases` 172 / 46、`check_c_pedantic` 9,300 本・18,600 回で差 0、`check_c_target_builtins` 差 0、Checker 3 の攻撃は前と同じ、再測定 62,607 → 62,633(退行 0)、コーパス 297 本 × 3 ターゲットで位置の一致 297 / 297・誤拒否 0。

**残る差**(x86-64。件数は「統合のための変種」5 組 48,000 判定の不一致 2,436 のうち、多い形。Zg・Zh の一覧のものは除く。どれも `62290dfb` でも合わない):
- 名前の無い宣言・宣言子の途中の構文の誤りのとき、その前の属性・`_Alignas` の引数の誤り(`int __attribute__((aligned(u))) { }`、`struct z { _Alignas(sv.z) typedef int x; };`、`struct z { __attribute__((cleanup(u))) auto int x; };`。構文の側の誤りが先になる。計 約 350)。
- ビットフィールドの幅の未宣言の名前と、型・整数でない型の誤り(`struct z { _Float16 x : u; };` は `u` が先。計 約 60)。
- `x(void)[2]` や `x[2](void)` の後の `vector_size` `mode`(宣言子の誤りが先。計 約 85)。`vector_size` と記憶域クラス・不完全な要素の型。
- 不完全型のポインタの間接参照の位置(`(void)(*qp)` `n = *qp`。計 約 60)、`unsigned float` の後の構文の誤り。
- K&R の宣言の不完全な型の大きさ・識別子の並びと `parameter named 'x' is missing` の順(計 約 40)、仮引数の `static` などと構文の誤り(`static T f(typedef int x : u);`)。
- `_Alignas((8) int x;` のように `_Alignas` `( )` の閉じ括弧が無いとき(46)。
- 厳密モードの長さ 0 の配列・`?:` の省略と、属性の引数の未宣言の名前の順(計 約 30)。
- `_Alignas(__builtin_clz()) int a[-1];`(組込みの引数の数は、宣言子を処理した後)、`_Alignas(struct { int x[-1]; }) int a[-2];`、`aligned(sizeof bb.m)`(ビットフィールド)、`_Alignas(1) extern int x[]; int x[3];`(`_Alignas` が定義に無い誤りを報告しない)。
- GNU 属性と `[[ ]]` の後の式・`return`・ラベル(`__attribute__((unused)) [[]] k = 1;`。clang は宣言として読む)。
- 以前からの誤拒否(この変種と手書きで見つけたもの): `*qp;` を値として使わない文の式(`__extension__ ({ *qp; });`)、厳密モードの `int x __attribute__((vector_size(16))) = { 1, 2 };`(`excess elements`。ファイル有効範囲だけでなく、ブロックの中でも起きる)。

#### 12.22.23 担当 Zk の項目(属性の引数の式を通常の式と同じに・型属性の段・型名の属性・仮引数の後の構文の誤り)

Checker 6 の報告(`docs/handoff/2026-12-25-checker6-report.md`)の差し戻し。正解役は clang 18.1.8(`-std=c17`。GNU モードは `-fgnu-keywords`、厳密モードは `-pedantic-errors`、x86-64・ARM・AArch64)。`GRAPH_SCHEMA_VERSION` は 26 のまま(判定だけの変更)。

- **K1 属性の引数の中の拡張**: 通常の式と同じ抑止を受ける。引数の型名・`_Generic` などを C の構文解析器で読むとき、その位置の `#pragma GCC|clang diagnostic` と `__extension__` を元のファイルの答えで判定する(`parse_with_positions(override=…)`。以前は警告の群を切っても誤り)。
  定義済みの列挙型(まだ定義の途中のものも)の名前は前方参照ではない(`enum e { A = 8 }; int x __attribute__((aligned(sizeof(enum e))));`。2026-12-27 までは、同じ名前の typedef があると — `typedef enum e { … } e;` — 前方参照として拒否していた: §12.22.24 L3)。同じ名前の構造体があれば、タグの種類の不一致(`use of 's' with tag type …`)で、前方参照の拡張ではない(普通の宣言 `struct s { int m; }; enum s *x;` でも)。
  グラフの側の文言の群: `zero size arrays` は `-Wzero-length-array`、2 進数は `-Wgnu-binary-literal`、`'_Alignof' applied to an expression` は `-Wgnu-alignof-expression`(`-Wgnu` に入り `-Wpedantic` には入らない)、`?:` の省略と文の式もそれぞれの群。
  配列を複合リテラルで初期化する拡張は `-Wgnu-compound-literal-initializer`(`-Wgnu` `-Wpedantic`)の Extension で、`__extension__` でも黙る。
- **K2 整列**: `_Alignof` は配列の要素の型を見る(`_Alignof(int[])`、`__alignof__(g)`、柔軟配列。`_Alignof(struct q[])` は誤り)。関数型の整列は 3 ターゲットとも 4(`sizeof` は 1)。`_Alignas(型)` の型の誤りは、その型の位置で `_Alignof` と同じ(`_Alignas(struct q)`、厳密モードの `_Alignas(int(void))` `_Alignas(void)`)。
- **K3 `__typeof__` の式**: 指定子を読む所で調べる(`operand_errors`、評価しない被演算子として)。初期化子の並び・後ろの宣言子より先。型が決まらない `__typeof__` の変数の `{ … }` で落ちない(以前は `TypeError`)。
- **K4 1 つの宣言の中の順**(§12.22.20 G2 の表に足す。属性は「型の属性」と「宣言の属性」に分かれる):
  1. 指定子を**書かれた順に読む**: 属性の引数の式(`aligned(u)` `section(1)`)、`_Alignas( )` と `__typeof__( )` の式、タグの本体・タグの種類の不一致、指定子の衝突。だから `__attribute__((aligned(u))) static extern int x;` は `u`、`_Alignas(y.m) static extern int x;` は `y.m`、`static extern __attribute__((aligned(u))) int x;` は `extern`(以前は衝突が先)。
  2. 指定された型: 指定子の中の `vector_size` `ext_vector_type` の誤り(**引数の数の誤りも**)、`_Atomic( )` の型。`regparm` の誤り(数・範囲・定数でない)は**宣言子の後に書いても**ここ(`int x[-1] __attribute__((regparm(9)));`)。ただし名前に一番近いのが引数の並び(関数)のときは、その関数の型を作った後。
  3. 宣言子の部分(配列の大きさ・要素の型、関数の戻り値、`void` の引数)。`mode` や誤った `vector_size` が付いていても、書かれた型で調べる(`int x[2][] __attribute__((vector_size(3)));`)。
  4. 宣言子の後の `vector_size` など(数の誤りも。`_Alignas(3) int x __attribute__((vector_size()));` は数が先)。
  5. 宣言の属性の列(`aligned` の値・`mode`・`_Alignas` の値。書かれた順)→ 弱すぎる整列 → 再宣言 → 初期化子。
  変数・typedef・メンバ・仮引数・K&R の宣言で同じ。名前のラベルの後の `regparm` はラベルのもので、調べない。
- **K5 型名の属性**: 型名(`sizeof` `_Alignof` `__typeof__` `_Atomic` `_Alignas` キャスト)の中の属性は、その型名のもの(以前は外側の宣言の属性として扱うことがあった)。順は K4 と同じ。`mode` `aligned` の値は調べない。
  配列か引数の並びで終わる型名の後に属性は書けず、属性の始まりで `expected ')'`(`)` で終わる**指定子** `__typeof__( )` `_Atomic( )` の後には書ける。2026-12-27 までの実装はこれも拒否していた: §12.22.24 L1)。このとき `sizeof` `_Alignof` `__typeof__` とキャストでは型名の型の誤りは出ない(型は `)` の後で作る)。`_Atomic( )` `_Alignas( )` `_Generic` の関連・`__builtin_va_arg` では型を先に作るので、型の誤りが先。`__builtin_va_arg(u, int __attribute__((vector_size(3))))` は型の側が先。
- **K6 仮引数・K&R の宣言**: 読み終えた仮引数は、後ろの構文の誤り(`= 1` `: 2` `{ }` `5`)より先に処理する(`int f(int x(int, void) = 1);` は `void`)。読みかけの仮引数(`int f(int x[2 3])`)は処理しない。仮引数の先頭の属性の引数 → 大きさの式 → 後の属性の引数。
  括弧で終わる宣言子の後の属性の後に `[` `(` は書けない(`int f(int (*x) __attribute__((unused)) [2]);` は `expected ')'`、ファイル有効範囲の関数は `expected function body after function declarator`。以前は受理するか、宣言子の続きとして読んだ)。
  K&R の頭の属性の後の `_Noreturn` は構文の誤りで、関数の属性の検査より先。K&R の宣言の `_Atomic( )` は本体が無くても調べる。
- **K7 メンバ**: 幅の式の誤り → 宣言子の型 → `ActOnField`(型・ビットフィールドの型・幅の値)→ 属性。**属性はビットフィールドの幅の後にだけ書ける**(`struct { int x __attribute__((aligned(4))) : 2; }` は `:` の位置で `expected ';' at end of declaration list`。以前は受理)。メンバに asm ラベルは無い(`int x[-1] __asm__;` は大きさが先)。
  メンバの宣言子の仮引数の既定値(`struct { int (*f)(int x = 5); }`)は、clang がクラスの終わりまで取っておき、C では調べないので、受理する(以前は誤拒否)。
- **K8 閉じない `[[`**: 属性の並びが許されない所(宣言子の `,` の後、宣言子や式の `(` の後、添字)で、閉じる `]]` が無ければ、最初の `[` で `C++11 only allows consecutive left square brackets when introducing an attribute`。`[[fallthrough]] T;` のように名前を宣言しないときは、属性の種類でなく名前の無い宣言の誤り(G1)。その後の `__declspec` の誤りより先。
- **K9 位置**: 属性の引数の余分な語(`expected ')'`、前のトークンの終わり)は、マクロの引数の中では今のトークンの位置(ほかの `ExpectAndConsume` と同じ `after_previous`)。字句解析が拒否する数値(J3)より先なのは、**その前の引数**の誤り(`aligned(*x), aligned(08)` は `*x`)。以前は同じ `__attribute__` の中なら全部後にしていた。
- **K10 そのほか**: `switch` の `default` の重なりは本体を読み終えてから(本体の中の誤りが先)。asm のメモリの入力に大きさの無い配列(`"m"(*(char (*)[])p)`)は不完全型。`__extension__` の宣言の後の余分な `;` の誤りの前に、範囲の中の拡張を報告しない。ラベルの後の GNU 属性はラベルのもので、宣言が終わってから調べる(`L: __attribute__((aligned(3))) char x }` は `;`)。ラベルを対象にしない属性(`weak` など)は無視する(以前は `L: __attribute__((weak(1))) char x;` を誤拒否)。

**実装**: `c_attributes.py` の `type_attribute_errors`・`type_name_groups`・`outside_type_names`・`parsed_operand`、`c_decls.py` の `check_type_name`・`typeof_errors`・`wrong_tags`、`c_builder.py` の `specified_ft`・`in_place`・`unlabelled`、`declarations.py` の `specifier_error`、`pipeline.py` の `act_on_open_parameter`・`type_name_unclosed`・`member_parameter`・`open_declarators`、`source_map.py` の `_argument_begin`・`_TYPE_NAME_ERROR`。

**実測**(2026-12-25。位置の一致、`eb8f8583` → 後、GNU / 厳密。表は固定した木 2 つの値。1 つ目の木の後に、ラベルの属性(K10)と、指定子の衝突のある型名(型を作らない)を直し、その文言や形に当たる記録済みの変種だけを流し直した: ラベルの 962 判定(x86-64)と 136 判定(AArch64)、文言の 6,616・4,276・4,197 判定(3 ターゲット)で、合わなくなったもの 0。ou に残っていた退行 1 / 1 はこれで消えた)

| 組(Checker 6) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| oa | 2200 | 2060 → 2131 / 2012 → 2133 | 2055 → 2131 / 2012 → 2133 | 2060 → 2131 / 2012 → 2133 |
| ob | 900 | 796 → 852 / 755 → 848 | 796 → 852 / 755 → 848 | 796 → 852 / 755 → 848 |
| oc | 1500 | 1193 → 1348 / 1182 → 1353 | 1194 → 1349 / 1183 → 1354 | 1193 → 1348 / 1182 → 1353 |
| ou | 8000 | 7523 → 7797 / 7437 → 7811 | – | – |
| ov | 1500 | 1400 → 1464 / 1376 → 1467 | 1400 → 1464 / 1376 → 1467 | 1400 → 1464 / 1376 → 1467 |
| al | 1500 | 1490 → 1490 / 1496 → 1499 | 1484 → 1484 / 1490 → 1493 | 1490 → 1490 / 1496 → 1499 |
| pl | 1500 | 1280 → 1286 / 1370 → 1374 | 1280 → 1286 / 1370 → 1374 | 1280 → 1286 / 1370 → 1374 |
| af | 1300 | 1244 → 1284 / 1074 → 1272 | 1236 → 1276 / 1067 → 1265 | 1244 → 1284 / 1074 → 1272 |
| ax | 716 | 687 → 688 / 680 → 680 | – | – |
| fm | 2200 | 2136 → 2136 / 2131 → 2131 | 2126 → 2126 / 2131 → 2131 | 2123 → 2123 / 2129 → 2129 |
| fv | 900 | 900 → 900 / 900 → 900 | 900 → 900 / 900 → 900 | 900 → 900 / 900 → 900 |
| as2 | 1700 | 1679 → 1679 / 1679 → 1679 | 1678 → 1678 / 1679 → 1679 | 1672 → 1672 / 1673 → 1673 |
| st | 1700 | 1646 → 1648 / 1645 → 1646 | 1646 → 1648 / 1645 → 1646 | 1646 → 1648 / 1645 → 1646 |
| kr6 | 1500 | 1492 → 1493 / 1492 → 1493 | 1492 → 1493 / 1492 → 1493 | 1492 → 1493 / 1492 → 1493 |
| vb | 1200 | 1192 → 1192 / 1184 → 1184 | 1192 → 1192 / 1184 → 1184 | 1192 → 1192 / 1184 → 1184 |

| 組(Checker 5) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| im | 1300 | 1248 → 1248 / 1259 → 1259 | 1245 → 1245 / 1256 → 1256 | 1248 → 1248 / 1259 → 1259 |
| od | 2000 | 1955 → 1970 / 1956 → 1969 | 1955 → 1970 / 1957 → 1970 | 1955 → 1970 / 1956 → 1969 |
| ty | 2000 | 1886 → 1896 / 1969 → 1969 | 1886 → 1896 / 1969 → 1969 | 1886 → 1896 / 1969 → 1969 |
| tys | 1977 | 1864 → 1874 / 1868 → 1874 | 1864 → 1874 / 1868 → 1874 | 1864 → 1874 / 1868 → 1874 |
| kn | 1500 | 1498 → 1498 / 1498 → 1498 | 1498 → 1498 / 1498 → 1498 | 1498 → 1498 / 1498 → 1498 |
| ct | 1500 | 1500 → 1500 / 1500 → 1500 | 1500 → 1500 / 1500 → 1500 | 1500 → 1500 / 1500 → 1500 |
| ctb | 1500 | 1500 → 1500 / 1500 → 1500 | – | – |
| sc | 1300 | 1297 → 1297 / 1298 → 1298 | 1297 → 1297 / 1298 → 1298 | 1297 → 1297 / 1298 → 1298 |
| pt | 2400 | 2389 → 2389 / 2388 → 2388 | 2389 → 2389 / 2388 → 2388 | 2389 → 2389 / 2388 → 2388 |
| vk | 1300 | 1294 → 1294 / 1277 → 1277 | 1292 → 1292 / 1277 → 1277 | 1294 → 1294 / 1277 → 1277 |
| as | 1600 | 1587 → 1590 / 1584 → 1589 | 1582 → 1585 / 1579 → 1584 | 1583 → 1586 / 1580 → 1585 |
| vg | 900 | 897 → 897 / 898 → 898 | 897 → 897 / 898 → 898 | 897 → 897 / 898 → 898 |
| sh | 1507 | 1495 → 1495 / 1499 → 1499 | 1495 → 1495 / 1499 → 1499 | 1495 → 1495 / 1499 → 1499 |
| pg | 798 | 798 → 798 / 792 → 792 | 798 → 798 / 792 → 792 | 798 → 798 / 792 → 792 |

| 組(Checker 4) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| kd | 1096 | 1096 → 1096 / 1095 → 1095 | 1096 → 1096 / 1095 → 1095 | 1096 → 1096 / 1095 → 1095 |
| kr | 1375 | 1375 → 1375 / 1375 → 1375 | 1375 → 1375 / 1375 → 1375 | 1375 → 1375 / 1375 → 1375 |
| kc | 936 | 931 → 931 / 932 → 932 | 931 → 931 / 932 → 932 | 931 → 931 / 932 → 932 |
| ii | 2215 | 2208 → 2210 / 2212 → 2213 | 2208 → 2210 / 2212 → 2213 | 2208 → 2210 / 2212 → 2213 |
| tp | 2515 | 2458 → 2460 / 2397 → 2399 | 2458 → 2460 / 2397 → 2399 | 2458 → 2460 / 2397 → 2399 |
| ve | 1240 | 1184 → 1184 / 1175 → 1175 | 1184 → 1184 / 1175 → 1175 | 1184 → 1184 / 1175 → 1175 |
| tg | 1208 | 1189 → 1191 / 1194 → 1197 | 1191 → 1191 / 1197 → 1197 | 1193 → 1193 / 1199 → 1199 |

- **上に挙げた組の中では**(新しい入力では成り立たない。Checker 7 の 8 組 10,600 本では `62290dfb` に対する退行が 3 ターゲットとも GNU 474・厳密 568 判定、うち誤拒否 364・438: §12.22.24)、`62290dfb` で一致していて合わないもの 0(x86-64 の 15 組では `eb8f8583` で 65 / 188)、`eb8f8583` で一致していて合わなくなったもの 0、`62290dfb` に対する新しい誤拒否 0(14 / 138)、内部エラー 0(3 / 3)、時間切れ 0。最小例 `r1`〜`r19` の退行 0。
- 乱数で壊した入力(seed 71、700 本 × 2 モード): 退行 0、通常の解析の内部エラー 0。型の配置(x86-64、891 本)は両モードとも全部一致。コーパス(x86-64、297 本 × 2 モード)は 594 判定が全部一致。
- `check_c_cases` 172 / 46、`check_c_pedantic` は変種 `w9zk_*` 1,041 本を足した 10,341 本・20,682 回で差 0、`check_c_target_builtins` 差 0。`check_c_dataflow`(GNU / 厳密)0 / 0、`check_c_graph` 不一致 0、`check_c_cache` 0。テストは `tests/graph/test_c_audit9_zk.py`(170 例、3 ターゲット × 2 モード)。

**前の節の「残る差」のうち、これで直ったもの**: §12.22.20 の `mode` と関数の型の誤りの順・`a[[0]`・仮引数の宣言子の後の構文の誤り・`typeof` の被演算子と初期化子の順(代入や波括弧の無い式)、§12.22.22 の `x(void)[2]` の後の `vector_size` `mode`・ビットフィールドの幅の式と型の順・`_Alignas(struct q)`。

**残る差**(どれも `62290dfb` でも合わない。x86-64。clang → Orion):
- 名前の無い宣言・型名に使えない指定子の前の属性と `_Alignas` の引数: `int __attribute__((aligned(u))) { }`(`u` → `;`)、`struct z { __attribute__((cleanup(u))) auto int x; };`(`u` → `auto`)、`__attribute__((aligned(u))) T int x;`(`u` → `T`)、`int k = sizeof(__attribute__((aligned(8))) static extern int);`。
- `aligned(08)`(字句解析が拒否する数値)と、宣言の後の構文の誤りが重なるとき: `int a __attribute__((aligned(*x), aligned(08))) 5;`(`*x` → `08`)。
- 不完全型のポインタの間接参照の位置(`(void)(*qp)`、`n = *qp`)、`__builtin_va_arg(u, struct q)`(型の側 → `u`)、`_Alignas(__builtin_clz()) int a[-1];`、`_Alignas(struct { int x[-1]; }) int a[-2];`、`_Alignas(struct q[]) char x;`(受理)、`sizeof bb.m`(属性の引数の中のビットフィールド。受理)、`_Alignas(1) extern int x[]; int x[3];`(受理)。
- `[[`: `int x[[;` `int *[[ x;` の位置、メンバの `,` の後(`struct s { int a, [[ x ] ; };`)、文の始まりの閉じない `[[`、`int a[[0]];`(受理)。関数の定義の後の `[[deprecated]] asm("");`(受理)、文の `[[deprecated]] asm("");`(誤拒否)、`__attribute__((unused)) [[]] k = 1;`(受理)。
- `int (*x) __attribute__((unused)) (void);` は `;` の誤り(clang は `(void)` を式と読んで `expected expression`)。`int f(int x = u)[2];`(clang は `u`)。`int x[-1] = { sizeof(_Alignas(8) int) };`(clang は大きさが先)。
- 名前のラベルの後の宣言の属性と初期化子の誤りの順(`L: __attribute__((aligned(3))) char x = &n;`)、ラベルの後の `mode` と `;` の誤り。asm の空の 4 つ目の節(`"" : : : :)`)の位置。
- 構造体の波括弧の中の複合リテラル(`struct z { int a[2]; } v = { (int[]){ 1, 2 } };` を受理)。
- 属性の引数の中の `"\e"` `1i`(厳密モードで受理)、ARM の `sizeof(__int128)`(`#pragma … error "-Wpedantic"` の後。受理)。
- 誤拒否: 属性の引数の中でタグを定義する型名(`aligned(sizeof(struct { char c[16]; }))`、`sizeof(enum { ZQ })`、`__builtin_offsetof(struct { … }, b)`)、`aligned` の付いた関数の `__alignof__(vf)`(4 と見る。clang は属性の値)、`__extension__ ({ *qp; })`、厳密モードの `int x __attribute__((vector_size(16))) = { 1, 2 };`、`_BitInt(12)`、`#pragma … ignored "-Wimplicit-function-declaration"` の後の `(*foo)(1)`、群を切った後の余分な `#pragma … pop`・知らない群・`struct { int a };`・`, ##__VA_ARGS__`(厳密モード)。


#### 12.22.24 担当 Zl の項目(`)` で終わる指定子の後の属性・プロトタイプのタグ・属性の引数のトークン・宣言子の部分ごとの順・要素の無い配列)

Checker 7 の報告(`docs/handoff/2026-12-27-checker7-report.md`)の差し戻し。正解役と設定は §12.22.23 と同じ。`GRAPH_SCHEMA_VERSION` は 26 のまま(判定だけの変更)。

- **L1 `)` で終わる指定子**: `__typeof__( )` `_Atomic( )` `_Alignas( )` の `)` は、配列や引数の並びの後の `)` ではない。その後の属性は指定子の属性で、型名・仮引数・ビットフィールドのどこでも書ける(`sizeof(__typeof__(int) __attribute__((unused)))`、`*(__typeof__(*p) __attribute__((may_alias)) *)p`、`int f(__typeof__(int) __attribute__((unused)) (x));`、`struct s { __typeof__(int) __attribute__((packed)) : 2; }`)。構文解析器のスタックで `(` の前の記号を見て決める(`specifier_closed`)。`(` の直後に属性があれば `_Alignas` も型名を始める(`sizeof(__attribute__((unused)) _Alignas(8) int)`)。
- **L2 プロトタイプのタグ**: 仮引数(と K&R の宣言)が定義または初めて宣言したタグは、その並びの中では外の同名のタグを隠す(`enum t { A }; int f(struct t { int a; } *x, struct t *y);`)。並びの中の並びは別の有効範囲。タグの種類の不一致は、指定子・大きさの式・`typeof` の中のどれでも、書かれた順に報告する(`walk_tags`)。1 つの並びの中で同じタグを 2 度定義してよい。ファイル有効範囲のプロトタイプで、構造体の**本体の中**に書いた定義は、外のタグと種類が違えば誤り。
- **L3 属性の引数の中の名前**: タグと typedef の名前はトークンの列で見分ける(文字列リテラルの中身 `_Generic("struct b", …)` は名前ではない)。タグの名前空間は typedef と別(`typedef enum e { A = 8 } e; … aligned(sizeof(enum e))`)。引数の中でタグを定義してよく、そのタグは属性のある有効範囲に入る(`aligned(sizeof(struct { char c[16]; }))`)。`__const` などの綴り、属性で始まる型名、`__builtin_va_list` も型名の始まり。型名の構文の誤りは、その位置で報告する(以前は受理)。
- **L4 指定子の順**(§12.22.23 K4 の 1 を仮引数・K&R・メンバでも守る): 属性の引数・`_Alignas( )` `__typeof__( )` の式・タグは書かれた順。`unsigned float`・`long float`・型名やメンバの記憶域クラス(`static`)の誤りは、指定子を**全部読んでから**(DeclSpec::Finish)で、後ろの属性の引数の誤りが先。`typedef` の名前の後の型(`T int x`)はその位置。`restrict` の誤りは型の属性の後、宣言子の部分の前。
  キーワードとタグの間の属性はそのタグのもので、宣言のものではない(`struct __attribute__((aligned(16))) s x;` の `x` の整列は変わらない。前方宣言に書いた分は、後の定義に効く)。その誤りはタグの種類の不一致より先。
- **L5 仮引数の中のタグの本体**: 本体の中の誤りは、同じ仮引数の後ろの誤りより先(`int f(enum { Q = 1 / 0 } x __attribute__((aligned(u))));`)。ほかに誤りが無くても調べる。プロトタイプのタグはグラフの節を作らないので、2 つ目の組み立て(グラフは捨てる)で調べる(`define_bodies`)。
- **L6 asm の入力**: 制約にメモリがあってレジスタが無ければ、即値があっても(`"im"` `"mi"`)左辺値が要り、不完全型は誤り。関数は左辺値でない。出力に結び付いた入力は、その出力の制約で決まる。
- **L7 属性の引数の中の属性**: `aligned(sizeof(int __attribute__((vector_size(16)))))` の内側の属性も、その型名の属性として読み、値にも効く。外側の宣言のものにはならない(`offsets_at`)。
- **L8 宣言子ごとの属性**: `,` の後の属性は次の宣言子のもので、前の宣言子の処理の後に読む(`int a[-1], __attribute__((aligned(u))) c;` は `a`)。次の仮引数の前の属性も同じ。`(* __attribute__((x)))(void)` の属性は `*` のもので、引数の並びのものではない。名前の無いビットフィールドの属性も調べる。ビットフィールドに `_Alignas` は書けない。ラベルの後が文のときも、ラベルの属性を調べる(文を読んだ後)。
- **L9 宣言子の部分の順**: 型は、名前から遠い部分から作る。部分ごとに、要素の型・戻り値の型 → 大きさの値 → その部分に書いた型の属性(`vector_size` の数や型、`regparm`)。指定子か宣言子の後に書いた `regparm` は、名前に一番近い関数の部分が受け取る。部分の中(`*` の後)に書いたものはその部分で調べる。型名・変数・メンバ・仮引数・typedef で同じ。
  型名の型は、`_Atomic( )` `_Alignas( )` `_Generic` の関連・`__builtin_va_arg` `__builtin_offsetof` `__builtin_types_compatible_p` では読んだ時、`sizeof` `_Alignof` `__typeof__` では `)` の後、キャストでは被演算子の後。`( int [2] __attribute__((x)), m)` のように属性が書けない所で足りないトークンは、続きに応じて `)` `,` `:`。
  キーワードで終わる仮引数(`int f(int (void) int)`)は、名前が無ければその仮引数を処理する前に誤り。それ以外の構文の誤りの前には、読み終えた仮引数の記憶域クラス・`restrict`・引数の並びも調べる。
- **L10 要素の無い集成体の初期化子**: 波括弧の省略で、要素の無い集成体(`int[0]`、空の構造体)に式が当たれば `initializer for aggregate with no elements requires explicit braces`。以前は、長さの無い配列(`int x[][0] = { 1 };`)で同じ要素を無限に進め、終わらなかった(遅いのではなく無限ループ。`62290dfb` でも同じ)。
- **L11 文と属性の後始末**: ラベルの後の宣言では、ラベルの属性を宣言の型に使わず、宣言(初期化子まで)を処理した後にラベルの属性として調べる(`L: __attribute__((mode(ZZ))) int x __attribute__((aligned(3)));` は `aligned`)。部分や指定子の後の `[[ ]]` は、その部分を作った直後に調べ、もっと名前に近い部分はその後。ビットフィールドは、幅を読み終えるまで処理しない(`float x : 1 + ;` は `;`)。名前の無いビットフィールドでも、幅の未宣言名 → 型の属性 → 型 → 幅の値 → 宣言の属性の順。引数の途中の構文の誤り(`_Generic(1 = 1 8, …)`)では、その前までに読み終えた式の誤りが先。`_Alignas(__attribute__((…)) 8)` は型名として読み、`8` で誤り。
- **L12 そのほか**: ビットフィールドへの `__typeof__` `sizeof` `_Alignof`、算術型でない `__real__` `__imag__`、`__typeof__(int[n])` の可変長の配列(ファイル有効範囲・`static`・メンバ。畳まない)、`_Atomic(int) x : 2`、配列・関数へのキャスト、関数型の複合リテラル、`__builtin_va_arg` の 2 つの引数の型を誤りにする(以前は受理)。asm のラベルの前に属性のある変数は、ラベルの文字列を読む前に `;` の誤り。属性の後の空の `[[` の前の宣言は処理してから。前処理の拡張(可変長マクロの引数の不足)は、そのマクロの展開の中の誤りより先。

**実装**: `pipeline.py` の `specifier_closed`・`act_on_open_parameter`・`reduce_for`・`type_name_unclosed`・`parameter_read`・`member_in_width`・`not_made_before`、`declarations.py` の `specifier_error`、`source_map.py` の `_semantic_error_before`(拒否された数を `0` と読み、続く構文の誤りまでを補って調べる)、`c_decls.py` の `walk_tags`・`after_bodies`・`specifier_errors`・`check_declarator_shape`・`check_type_name`、`c_attributes.py` の `parsed_operand`・`type_attribute_errors`・`chunk_attribute`、`c_layout.py` の `offsets_at`・`item_begin`、`c_builder.py` の `place`・`with_chunks`・`declaration`(ラベルの属性)・`build_c_graph`。

**実測**(GNU / 厳密。`efcee359` → この節の版。位置が clang と一致した本数)。

| 組(Checker 7) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| na | 1500 | 1076 → 1500 / 1089 → 1500 | 1076 → 1500 / 1089 → 1500 | 1076 → 1500 / 1089 → 1500 |
| nb | 1100 | 1005 → 1095 / 853 → 1095 | 1005 → 1095 / 853 → 1095 | 1005 → 1095 / 853 → 1095 |
| nc | 1100 | 998 → 1085 / 1002 → 1088 | 998 → 1085 / 1002 → 1088 | 998 → 1085 / 1002 → 1088 |
| nd | 1800 | 1695 → 1793 / 1695 → 1794 | 1695 → 1793 / 1695 → 1794 | 1695 → 1793 / 1695 → 1794 |
| ne | 1300 | 1035 → 1266 / 1031 → 1265 | 1035 → 1266 / 1031 → 1265 | 1035 → 1266 / 1031 → 1265 |
| nf | 1200 | 1037 → 1154 / 1037 → 1159 | 1037 → 1154 / 1037 → 1159 | 1037 → 1154 / 1037 → 1159 |
| ng | 1200 | 1090 → 1177 / 1085 → 1175 | 1090 → 1177 / 1085 → 1175 | 1090 → 1177 / 1085 → 1175 |
| nh | 1400 | 1294 → 1369 / 1309 → 1380 | 1294 → 1369 / 1309 → 1380 | 1294 → 1369 / 1309 → 1380 |

| 組(Checker 6) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| oa | 2200 | 2132 → 2145 / 2133 → 2144 | 2132 → 2145 / 2133 → 2144 | 2132 → 2145 / 2133 → 2144 |
| ob | 900 | 852 → 855 / 848 → 854 | 852 → 855 / 848 → 854 | 852 → 855 / 848 → 854 |
| oc | 1500 | 1348 → 1413 / 1353 → 1416 | 1349 → 1414 / 1354 → 1417 | 1348 → 1413 / 1353 → 1416 |
| ou | 8000 | 7816 → 7869 / 7821 → 7862 | 7815 → 7868 / 7821 → 7862 | 7816 → 7869 / 7821 → 7862 |
| ov | 1500 | 1466 → 1475 / 1469 → 1471 | 1466 → 1475 / 1469 → 1471 | 1466 → 1475 / 1469 → 1471 |
| al | 1500 | 1490 → 1490 / 1499 → 1499 | 1484 → 1484 / 1493 → 1493 | 1490 → 1490 / 1499 → 1499 |
| pl | 1500 | 1286 → 1287 / 1374 → 1375 | 1286 → 1287 / 1374 → 1375 | 1286 → 1287 / 1374 → 1375 |
| af | 1300 | 1284 → 1293 / 1272 → 1281 | 1276 → 1285 / 1265 → 1274 | 1284 → 1293 / 1272 → 1281 |
| ax | 716 | 688 → 695 / 680 → 687 | 691 → 695 / 683 → 687 | 691 → 695 / 683 → 687 |
| fm | 2200 | 2136 → 2136 / 2131 → 2131 | 2126 → 2126 / 2131 → 2131 | 2123 → 2123 / 2129 → 2129 |
| fv | 900 | 900 → 900 / 900 → 900 | 900 → 900 / 900 → 900 | 900 → 900 / 900 → 900 |
| as2 | 1700 | 1679 → 1679 / 1679 → 1679 | 1678 → 1680 / 1679 → 1681 | 1672 → 1674 / 1673 → 1675 |
| st | 1700 | 1648 → 1648 / 1646 → 1646 | 1648 → 1648 / 1646 → 1646 | 1648 → 1648 / 1646 → 1646 |
| kr6 | 1500 | 1493 → 1496 / 1493 → 1495 | 1493 → 1496 / 1493 → 1495 | 1493 → 1496 / 1493 → 1495 |
| vb | 1200 | 1192 → 1192 / 1184 → 1184 | 1192 → 1192 / 1184 → 1184 | 1192 → 1192 / 1184 → 1184 |

| 組(Checker 5) | 本数 | x86-64 | ARM | AArch64 |
|---|---|---|---|---|
| im | 1300 | 1248 → 1248 / 1259 → 1261 | 1245 → 1245 / 1256 → 1258 | 1248 → 1248 / 1259 → 1261 |
| od | 2000 | 1970 → 1973 / 1969 → 1973 | 1970 → 1973 / 1970 → 1974 | 1970 → 1973 / 1969 → 1973 |
| sh | 1507 | 1495 → 1496 / 1499 → 1500 | 1495 → 1496 / 1499 → 1500 | 1495 → 1496 / 1499 → 1500 |
| pg | 798 | 798 → 798 / 792 → 792 | 798 → 798 / 792 → 792 | 798 → 798 / 792 → 792 |
| as | 1600 | 1590 → 1592 / 1589 → 1591 | 1585 → 1587 / 1584 → 1586 | 1586 → 1588 / 1585 → 1587 |
| ty | 2000 | 1896 → 1911 / 1969 → 1969 | 1896 → 1911 / 1969 → 1969 | 1896 → 1911 / 1969 → 1969 |
| tys | 1977 | 1874 → 1889 / 1874 → 1888 | 1874 → 1889 / 1874 → 1888 | 1874 → 1889 / 1874 → 1888 |
| kn | 1500 | 1498 → 1498 / 1498 → 1498 | 1498 → 1498 / 1498 → 1498 | 1498 → 1498 / 1498 → 1498 |
| ct | 1500 | 1500 → 1500 / 1500 → 1500 | 1500 → 1500 / 1500 → 1500 | 1500 → 1500 / 1500 → 1500 |
| ctb | 1500 | 1500 → 1500 / 1500 → 1500 | 1500 → 1500 / 1500 → 1500 | 1500 → 1500 / 1500 → 1500 |
| sc | 1300 | 1297 → 1297 / 1298 → 1298 | 1297 → 1297 / 1298 → 1298 | 1297 → 1297 / 1298 → 1298 |
| pt | 2400 | 2389 → 2389 / 2388 → 2388 | 2389 → 2389 / 2388 → 2388 | 2389 → 2389 / 2388 → 2388 |
| vk | 1300 | 1294 → 1294 / 1277 → 1277 | 1292 → 1292 / 1277 → 1277 | 1294 → 1294 / 1277 → 1277 |
| vg | 900 | 897 → 900 / 898 → 900 | 897 → 900 / 898 → 900 | 897 → 900 / 898 → 900 |

- `62290dfb`・`eb8f8583`・`efcee359` に対する退行、新しい誤拒否、内部エラー、時間切れは、37 組 × 3 ターゲット × 2 モード(362,988 判定、一致 356,054)で全部 0(x86-64 118,712、ARM 118,662、AArch64 118,680 / 120,996。clang が受理して Orion が拒否するものは各 79、逆は 441・474・459 で、どれも以前から)。**これは上の組の中だけの値で、新しい入力では 0 にならない**。Checker 7 の生成器を新しい種で回した 7,200 本(x86-64、14,400 判定。この節の版): 一致 14,161、古い版のどれかに対する退行 7 判定(4 本)、誤拒否 1(以前からの `int a [[; };`)。その 4 本は直していない(下の「残る差」の最初の項)。
- 最小例(`fail.txt` 64 判定、`ck6.txt` 146 判定、3 ターゲット): 3 ターゲットとも 64 / 64、146 / 146 で全部一致。
- `check_c_cases` 172 / 46。`check_c_pedantic` は変種 `w9zl_*` 1,973 本を足した 12,314 本・24,628 回で差 0。`check_c_target_builtins` 差 0。`check_c_dataflow`(GNU / 厳密)900 関数で 0 / 0、`check_c_graph` 271 本・4,646 関数で不一致 0、`check_c_cache` 差 0。テストは `tests/graph/test_c_audit9_zl.py`(265 例、3 ターゲット × 2 モード)。

**残る差**(最初の項を除いて、どれも `62290dfb` でも合わない。x86-64 で、Checker 7 の組に 305 判定(176 本)、Checker 6 の組に 1,435 判定(868 本)、Checker 5 の組に 544 判定(393 本)。clang → Orion。1〜3 本の形が多く、下は主な形。§12.22.23 の「残る差」のうち上の L に挙げていないものも残る):

- **`62290dfb` か `eb8f8583` では合っていたもの**(新しい種で見つけた 4 形と、直し残し 1 形。§12.22.25 で全部直した。この版では、ほかに Checker 4 の組 tp の 12 判定と、新しい種の入力で多くの退行が後から見つかった: §12.22.25): `int k = (int (* __attribute__((regparm(9), mode())))[2])(y.m) 5;` と `int k = (__typeof__(y) __attribute__((vector_size())))(y.m) 5;`(キャストの被演算子の誤りが先。後ろに構文の誤りがあるときだけ、型の属性の誤りを先に出す)、`int k = sizeof(int (*)(int (int, void) __attribute__((aligned(8))) (void)));`(`void` → 関数を返す関数)、`struct z { __attribute__((may_alias)) enum s __attribute__((aligned(1,2))); };`(厳密モード。`s` は構造体。タグの不一致 → 宣言子の無い宣言)、仮引数の未宣言名・前方参照の列挙型・代入のある幅が 1 つの共用体に重なる形(厳密モード)。
- **構文の誤りの位置の選び方**(構文解析器が止まるトークンと clang の回復の違い): `int k = ([[deprecated]]);`(`[[` → `)`)、`struct z { int a, [[ b; };`、`int (*p)[[(void);`、K&R の宣言の後の `__asm__`(`int f(x) int (*x)(void, int) __asm__;` は `void` → `__asm__`)と `= 1 { }`、`int f(struct s x = u);`(`u` → `=`)、`_Static_assert(0 5, "");`(1 桁)、`int f(static int x __asm__);`、`struct z { struct { int a; } : 1; };`(`;` が先)、`_BitInt(12)`(構文に無い。GNU モードでは誤拒否)。
- **受理してしまう**: `int __extension__ x;` のように宣言の途中に置いた `__extension__`(Checker 6 の組に 67 判定。構文の前に外しているので場所を調べない)、属性の引数の中の `__extension__`、`address_space(-1)`、`_Atomic(int) x __attribute__((mode(SI)))`、`static __typeof__(h) x;`(ブロックの中の関数)、`aligned((struct q *)8 == 0)`(初めて出るタグ)、宣言子の無い宣言の前のラベルの属性(`L: __attribute__((aligned(3))) struct { int a; };`)、`enum e { A = 8, B = sizeof(enum e) };`(§12.22.25 で直した)、`struct z { int a[2]; } v = { (int[]){ 1, 2 } };`、`-Weverything` の no previous extern、書式の検査の一部。
- **誤拒否**(以前から): `__typeof__(int[]) x = { [3] = 1 };` の後の `sizeof x`(配列の長さを typeof の型に戻していない。§12.22.25 で直した)、GNU モードの `struct z { int a [[; };`(clang が受理する壊れた形)、属性の引数の中の `sizeof(x += d)` `sizeof(__real__ cd)`(この 2 つは §12.22.25 で直した)`sizeof(__func__)`(引数の小さい読み手が知らない演算子)、`#pragma … pop` の余り。
- **1 つの宣言に誤りが 3 つ以上あるときの順**: `_Alignas(sizeof(struct q)) int x[u] = 08;`、`int k = sizeof(int [-1][u]);`(未宣言名 → 大きさ)、`int k = (int [-1] = 4)1;`、`int f(int x[2] [[deprecated]](void));`、`int k = sizeof(restrict int __attribute__((regparm())));`、`aligned(*1 8)`、`_Atomic(enum e []) k;`(未定義の列挙型)、`__builtin_va_arg(u, struct q)`、`case` の値の誤りと `switch` の外の `case`。
- **波括弧のある式を `typeof` に書いたとき**: `__typeof__((struct s){ .n = 1 }) *x = { [0].m = 1 };`(波括弧の中は、グラフを組み立てるときに調べるので、宣言の誤りより後になる)。
- 厳密モードだけの位置: `int x[][0][0];`(1:12 → 1:9)。
- 前処理の拡張の順: 引数の多すぎるマクロ(`int x[-1] AL(8, 9);`)。


#### 12.22.25 担当 Zm の項目(大きさの式を組み立てと同じ検査で見直す・書かれた順・作られていない宣言子・2 つ目の字句の誤り・列挙型の本体)

司令塔の測り直し(Checker 4 の組 tp、12 判定)と §12.22.24 の「残る差」の最初の項の差し戻し。正解役と設定は §12.22.23 と同じ。`GRAPH_SCHEMA_VERSION` は 26 のまま(判定だけの変更)。

- **M1 仮引数の大きさの式**: §12.22.24 L4 で、仮引数の大きさの式を(属性が無いときも)本体の組み立てより先に `attribute_operands` で調べるようにした。その検査は `__builtin_convertvector` `__builtin_shufflevector` `__builtin_bit_cast`、代入の型、波括弧の中、`,` などを知らないので、内側の誤りを飛ばして外側の誤りを出していた(`void h(int a[(__builtin_convertvector(ip, V4))->m]);`、`void h(int a[g1(__builtin_convertvector("a" = 0, V4))]);`)。誤りが 1 つでも見つかったら、同じ並びをもう一度、式を組み立てと同じ検査(`with_built`)で見直し、足りない誤りを「それを囲む式・後ろの式より前」の位置に入れる(`with_inner`)。誤りの無い宣言では何もしない。1 度しか見ない印(`_READ_ONCE`)は見直す前に戻す。
  大きさの式は**書かれた順**に読む(`int a[y.m][sv.zz]` は `y.m`。以前は名前から遠い方が先)。typedef も、節を作る順ではなく書かれた順。大きさの値を求める途中で見つかった内側の誤り(`int x[_Generic(g, int[1.5]: 1, default: 2 % 1.5)]`)は、式を読む時の誤り(`inner_errors`)。`_Generic` の型名の誤りは、その関連の式より先。
- **M2 キャストの型**: 型名の型の誤りは、被演算子を読んだ後(`int k = (int (* __attribute__((regparm(9), mode())))[2])(y.m) 5;` は `y.m`)。誤りの対象を型名ではなくキャストの式にする(`made_with`)。被演算子に未宣言名があるときだけ、それより先(遅れて直される打ち間違い)。
- **M3 型名の中の、引数の並びの後の属性**: 型名の中の仮引数でも、`)` の後の属性で宣言子は終わる(`sizeof(int (*)(int (int, void) __attribute__((aligned(8))) (void)))` は `void`、`void` が無ければ `(` で `expected ')'`)。
- **M4 宣言子の無い宣言**: 「何も宣言しない」拡張(厳密)は `;` を読んだ時で、指定子の中の誤りが先(メンバも)。属性の引数は、ファイル有効範囲・ブロック・`for` のどこでも調べる(`void h(void) { __attribute__((aligned(y.m))) int; }`。以前は受理)。ブロックと仮引数の並びの `enum s;` は、そこの新しいタグの宣言(外の `struct s` とは不一致にならず、厳密モードでは前方参照の拡張)。`enum s const;` `enum s __attribute__((x));` は外のタグへの参照。
- **M5 作られていない宣言子**: 構文解析器が誤りを出した時に括弧が開いている宣言子、名前の無い仮引数、幅を読んでいるビットフィールド、指定子を読んでいる仮引数は、まだ処理されていない(`declarators_in_progress`)。それらの属性の値・型の誤りは後(`void h(__attribute__((aligned(3))) int [y ?: 1]);` の厳密モード、`sizeof(int (*)(__attribute__((aligned(3))) __typeof__(u) (*)(void)))`、`__attribute__((aligned(3))) int a[1.5.2];`)。以前は、構文の誤りと名前のある宣言子だけ。名前の無い仮引数の定義の拡張は、本体の `{` で出る(宣言子の誤りが先)。
- **M6 定義の途中の列挙型と長さの決まる配列**: 列挙子の並びの中では、その列挙型は不完全(`enum e { A = 8, B = sizeof(enum e) };`、キャスト、`_Generic`、配列の要素、メンバ。以前は受理。厳密モードでは前方参照として拒否していた。`sizeof(enum e *)` は受理)。`__typeof__(int[]) x = { [3] = 1 };` と `typedef int A[]; A x = { 1, 2 };` は初期化子で長さが決まる(以前は `sizeof x` を誤って拒否)。
- **M7 メンバの仮引数の `=`**: `struct { int (*f)(__typeof__(y = 1) x); }` の括弧の中の `=` は既定の引数ではない(以前は `= 1` を読み捨てていた)。
- **M8 同じ宣言に字句・構文の誤りが 2 つ以上あるとき**: 1 つ目(遅れて出る未宣言名・拡張・`08` など)より前の誤りを探す解析が、2 つ目で止まっていた(`struct { int a[-1]; int b[u]; int c : 08; };`)。2 つ目も読み越す(`_past_error`、4 つまで)。`int f(int a) { return 08; }` は `08`(以前は文を切り取って「値を返さない」)。ビットフィールドの幅の後の `[[` の前の誤りも先。
- **M9 そのほか**: 不完全な構造体の値(`*qp && y` は演算子の誤り、`(1, *qp)` は `,`、代入の左は「代入できない」)、不完全型を返す関数の呼び出し、`__builtin_va_arg` の最初の引数の型(ポインタ・配列・構造体も。ARM と AArch64 では先に左辺値か)、`__builtin_bit_cast` の配列と関数(崩れない)と不完全型、左辺値でないものへのキャストへの代入、構造体の整数定数式、`__builtin_convertvector(y ? 1 : v, V4)`(誤って拒否していた)、ラベルの `regparm()` の引数の数、`__typeof__` の中で構造体を定義する式の検査(§12.22.24 の版で抜けていた)、`printf` の `%[`(書式はそこで終わる)、`__builtin_offsetof(struct k, n[(1, 2)])`(畳める添字は整数定数式。以前は誤って拒否)、折り畳むと大きすぎる可変長の配列(拡張ではなく誤り)。`static assertion failed` の後の別の文の未宣言名は後。

- **M10 新しい種の入力で見つけたもの**(どれも、直す前は古い版のどれかで合っていた形か、その近くの形):
  - 型の属性: 型名の部分ごとの `vector_size` は、その部分の型から作る(`__typeof__(T (* __attribute__((vector_size(3))))[2])` は配列へのポインタの要素で誤り)。タグの仮引数の `mode`(`int f(struct q __attribute__((mode(ZZ))) a);`)。指定子の `regparm` は名前に一番近い関数の部分のもの(型名でも)。名前の無いビットフィールドの型には、そのメンバ自身の属性だけを使う(`struct { _Bool : 33; int x __attribute__((mode(SI))); }` の 1 つ目。以前は受理)。
  - 本体のあるキャスト: `(struct { int a[-1]; } *)y.m` と `(enum { Q = 1.5 } __attribute__((deprecated(1))))y` は、本体・本体の後の属性・被演算子の順。
  - `__builtin_bit_cast(T, x)` の `T` の型は `x` を読んだ後に作る。`void` へは誤り。
  - `struct { enum s : u; }`: 知らない名前は列挙型の基底の型と読まれ、タグの不一致はその後。
  - `_Alignof(y) [[x]]`: `[[` が先(後置演算子を探す所で拒否)。キャスト・`sizeof` でも同じ。
  - 宣言されていない関数の呼び出しの誤りの前に、同じ宣言の後ろに構文の誤りがあっても、前の誤りを探す(`int f(int a[-1], int b[g2(1)]) 5;`)。
  - `[static 2]` の後の属性(`sizeof(int [static 2] __attribute__((unused)))`)、`(...)` の後の `__asm__`(仮引数)、閉じていない文字定数の直前の `enum s 'ab;`(字句の誤りが先)。
  - 組み込み関数の値は左辺値でない(`&__builtin_types_compatible_p(int, int)`)。`__builtin_choose_expr` は選んだ式が左辺値なら左辺値(以前は `__builtin_choose_expr(1, y, 1) = 1` を誤って拒否)。`__builtin_{add,sub,mul}_overflow` の 3 つの引数の型。`~` を複素数に使う拡張(厳密)。
  - 属性の引数の中の複合リテラル(`aligned((int){ y })`)と、括弧・`__extension__`・メンバの参照がある引数の位置。`_Generic` の関連の型の位置は型指定子(`const` `_Alignas( )` の後)。
  - ブロックの `static __typeof__(int[n]) x[];` は「可変長の配列」ではない(要素が可変長の、長さの無い配列)。
  - **誤拒否**(`62290dfb` は受理。`94d9b7f2` は拒否): 仮引数の無名の構造体の中で定義したタグを、後の仮引数・本体で使う形(`int f(struct { struct t { int a; } i; } *x) { return sizeof(struct t); }`、K&R の宣言でも)。
  - 宣言子の大きさ: `int a[1.5][-1]` は名前から遠い `[-1]` が先(要素の型から作る)。`int a[__builtin_bit_cast(int[1.5], 1 % 1.5)]` は被演算子が先。`_Alignof(int[n])` は定数(要素の配置)。以前は「値が分からない」と拒否していた。
  - 初期化子の `{ }` の後の属性(`int a = { 1 } __attribute__((unused));`)は `;` の誤り(以前は受理)。
  - `__builtin_bit_cast(int, 1, 2)` は受理(clang は 2 つ目を `,` のある式として読む。以前は誤って拒否)。属性の引数の中の複合代入 `sizeof(x += 1)` と `sizeof(__real__ x)` も受理(以前は誤って拒否)。
  - 集成体の本体の中で誤りがあれば、その集成体を指定子に持つ仮引数の属性・型の誤りは後(`int f(__attribute__((aligned(3))) struct { u a; } *x);`)。宣言子の部分の直後の `[[ ]]` の誤りは、指定子の型の誤りの後・その部分より名前に近い部分の前。
  - ext_vector_type と複素数の演算、`_Atomic( )` の型(型名の中では、型名の型と一緒に作る)、`_Alignas( )` だけの指定子の後のメンバ(`struct { _Alignas(8) 5; }` はそのトークンの位置)、`__builtin_strlen(0)` などの空ポインタ(属性・定数式の誤りの位置は式の始まり)。

**実装**: `c_decls.py` の `with_built`・`with_inner`・`made_with`・`after_bodies`・`bound_errors`、`c_builder.py` の `bounds`・`inner_errors`・`complete_named_array`、`c_types.py` の `check_comma_operands`、`pipeline.py` の `declarators_in_progress`・`open_parameters`・`parameter_begun`、`source_map.py` の `_past_error`・`_declarator_open`・`_in_parentheses_after`、`c_constant.py` の `evaluate`(値を求める間は、宣言子の処理ではない)。

**実測**。この節の最後の版(コミット `bb789c2f`)では、**全件の測定を終えていない**(途中で止めた)。測ったものと、測っていないものを分けて書く。

| 測ったもの | 版 | 結果 |
|---|---|---|
| 最小例 `fail.txt` 64 判定・`ck6.txt` 146 判定(3 ターゲット) | `bb789c2f` | 全部一致 |
| tp0286・tp1673(12 判定)、§12.22.24 の残りの 5 形ほか 6 本(3 ターゲット × 2 モード) | `bb789c2f` | 全部一致 |
| Checker 3・4 の攻撃のうち、x86-64 の kd・kc・ii・kr と Checker 3(3 ターゲット) | `bb789c2f` | 「前に一致していて今は合わない」0 |
| Checker 3・4 の攻撃のうち、x86-64 の全部と ARM の kd・kr・kc | `47cac31f` | 同 0 |
| Checker 5・6・7 の 37 組、x86-64(120,996 判定) | `8727f300` | 一致 118,913。退行 4 判定(2 本。後で直し、合わなかった入力 595 本で測り直して退行 0)、新しい誤拒否・内部エラー・時間切れ 0 |
| 同、ARM(120,996 判定) | `1a063d06` | 一致 118,894。退行・新しい誤拒否・内部エラー・時間切れ 0 |
| 同、AArch64(120,996 判定) | `3945ea4b` | 一致 118,911。同 0 |
| テスト `test_c_audit9_zm.py`(420 例、3 ターゲット × 2 モード)・`_zl.py`・`_zk.py` | `bb789c2f` | 24 件とも合格 |

- **`bb789c2f` で測っていないもの**: 37 組 × 3 ターゲットの全件、攻撃の残り(x86-64 の tp・tg・ve、ARM と AArch64 の Checker 4)、153 組の再測定、表の検査(cases・pedantic・データフロー・target_builtins・graph・cache・audit159・tgt。`w9zm_*` 1,932 本を足した pedantic も)、ほかの `test_c*.py`。
- **新しい種の入力では 0 にならない**。Checker の生成器を新しい種で回すと、7,500 本(約 15,000 判定)ごとに、古い 4 つの版のどれかに対する退行が 0〜6 判定(0〜3 本)見つかり、直しても同じ割合で別の形が出る。最後の 10 回は 3・3・5・4・3・2・2・5・1・2 判定。`bb789c2f` の回(7,489 本、14,978 判定)は一致 14,764、退行 2 判定(1 本)、誤拒否 4(どれも以前から)。それより前の回で見つけた形は全部直した。古い版の一致には、別の誤りがたまたま同じ位置に出ていたものも含む。

**残る差**: `bb789c2f` に残る、`94d9b7f2` では合っていた形は 1 つ: `sizeof(__typeof__(__attribute__((vector_size(16))) _Atomic(int) [2][]))`(指定子のベクトルの誤り → 配列の要素の誤り)。このほか §12.22.24 の「残る差」で直っていないものは残る。ARM・AArch64 の攻撃と新しい種の入力は x86-64 以外では回していない。
