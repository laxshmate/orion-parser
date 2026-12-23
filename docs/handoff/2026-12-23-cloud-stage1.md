# 引き継ぎ書: クラウドへの移行 段階 1 の結果(2026-12-23)

`docs/handoff/2026-12-23-cloud.md` の「段階 1: 環境を移す」をクラウド(Ubuntu 24.04)で行った結果です。
作業ブランチは `cloud/env-setup`(`maker-z-audit9` から作成)。`tests/` は変えていません。`src/` は、ユーザの了承を得た
§4 の 1 行だけを最後に入れました(それより前のコミットは `src/` 未変更です)。

## 1. 結論

- 正解役の環境(clang 18.1.8、GCC 11.4.0 / glibc 2.35、GNU の設定)は、手元と同じものをクラウドに作れました。
- しかし **`src` を変えないままでは、表の 10 項目のうち 4 項目が再現できません**(`pytest`、`check_c_cases`、`check_c_pedantic`、
  監査 159 本)。原因は環境ではなく、解析器の組み込み前処理器が Windows 以外のホストでもファイル名を逆スラッシュで
  書き出すことです(§4)。Linux で動かしたのは今回が初めてです。残りの 6 項目は `src` 未変更のまま手元と一致しました。
- その 1 行だけを実験用に変えると、**pytest 以外の 9 項目はすべて手元と同じ値**になりました(§3)。
- pytest は、その場合でも 185 件が手元と違います。176 件は手元の PC にしか無いファイルが要るテスト、
  9 件は Windows のホストでしか成り立たないテストです(§5)。
- §4 の 1 行は、2026-12-23 にユーザの了承を得て `cloud/env-setup` に入れました。
- **残っている判断(§6)**: (a) PC にしか無いファイルを材料に足せるか、(b) Windows 専用のテスト 9 件の扱い。

## 2. クラウドに作った環境

| 項目 | 手元 | クラウド | 同じか |
|---|---|---|---|
| clang / llvm-nm / libclang | 18.1.8(Windows 版) | 18.1.8(LLVM 公式リリースの Linux 版。`/opt/orion-env/llvm`) | 版は同じ |
| GCC | gcc-11 11.4.0-1ubuntu1~22.04 | 同じ(Ubuntu 22.04.4 の Docker コンテナ `orion-jammy`) | 同じ |
| glibc / カーネルのヘッダー | libc6-dev 2.35-0ubuntu3.8 / linux-libc-dev 5.15.0-119.129 | 同じ(snapshot.ubuntu.com の 2024-09-05 時点から取得) | 同じ |
| GNU の設定 `gnu-11.4-glibc-2.35` | `audit9-material` の控え | `orion-parser target make` で作成 | 下記 |
| Python | 3.13.1 | 3.13.1(uv で導入。24.04 標準の 3.13.18 では構文エラーの文言が 3 件違う) | 同じ |
| Python の依存 | `uv.lock` + 手で入れたもの | `uv sync --frozen --all-extras` + libclang 18.1.1 + openpyxl 3.1.5 | openpyxl の版は不明 |
| Graphviz | あり(版は不明) | 2.43.0(Ubuntu 24.04) | 版は不明 |

GNU の設定の照合(`tools/cloud/check_target_profile.py`):

- `compiler`・`libc`・`predefined`(360 個)・`std_predefined`・`assertions`・`system_dirs`・`types`・`type_layout`・`has_c_attribute` は一致。
- ヘッダーは、クラウドにある 1,708 本すべてが手元の SHA-256 と一致(内容の違い 0 本、GCC とカーネルのフォルダーに欠け 0 本)。
  手元にだけある 3,441 本は GTK・cuDNN・ATLAS・curses・ObjC など、追加パッケージのものです。
- `has_attribute` / `has_builtin` / `has_cpp_attribute` は、共通の名前の値がすべて一致。手元にだけある 17 個の名前
  (`__dmb`、`x` など。手元にだけあったヘッダーが由来で、値はすべて 0)は、控えから写して表を同じにしました。

手元と違う作りにした所:

- **jammy は Docker コンテナ。** このクラウドの `tar` は、展開先の外を指しうるリンクを普通のファイルとして保存します
  (安全のための仕組み)。そのため `debootstrap` + `chroot` は使えません(`/lib64/ld-linux-x86-64.so.2` が壊れる)。
  コンテナは作業フォルダーを同じパスでマウントし、`orion-gnu <コマンド>` で中の道具を呼びます(1 回約 7ms)。
- **道具の `wsl -e cpp` は 1 か所で切り替え。** `tools/conformance/gnu_env.py` が `ORION_GNU_PREFIX`(ここでは `orion-gnu`)、
  無ければ Windows は `wsl -e`、他は何も付けない、を返します。Windows での呼び出しは変更前と同じです
  (Maker が 16 か所の引数を記録して照合。差分は司令塔が読んで確認)。
- **`src` が呼ぶ `cpp` は shim。** `src` は PATH 上の `cpp` を使うので、コンテナの `cpp` を呼ぶ shim を PATH の先頭に置きます。
- hdr9 のケースが使う `<X11/bitmaps/Stipple>` のために、コンテナに `xbitmaps` と `x11-apps` を入れています。
- Lua の配布元は、Ubuntu のアーカイブにある同じ原本(SHA-256 一致)で代用できます。SQLite は www.sqlite.org が要ります
  (途中で環境の通信が「制限なし」になったので取得できました)。

## 3. 表の値(コミット 202a865)

「未変更」は 202a865 に道具の修正(`gnu_env.py`)だけを当てたもの(`src` と `tests` は 202a865 のまま)。
「1 行変更」は、それに §4 の 1 行を加えたもの(測定は実験用の worktree で行い、了承のあと同じ変更を作業ブランチに入れました)。

| 検査 | 手元の値 | クラウド(未変更) | クラウド(1 行変更) | 一致(1 行変更) |
|---|---|---|---|---|
| `pytest`(全体) | `5396 passed, 77 skipped` | `5156 passed, 147 skipped, 111 failed, 59 errors` | `5211 passed, 147 skipped, 56 failed, 59 errors` | **不一致**(§5。差 185 件は説明済み) |
| `check_c_cases` | `total 218: {'match': 172, 'clang-rejects': 46}` | `total 218: {'mismatch': 172, 'clang-rejects': 46}` | `total 218: {'match': 172, 'clang-rejects': 46}` | 一致 |
| `check_c_pedantic` | `files: 4192 runs: 8384 unexpected differences: 0` | `files: 4192 runs: 8384 unexpected differences: 3` | `files: 4192 runs: 8384 unexpected differences: 0` | 一致 |
| `check_c_graph` | mismatches 0 | `files checked: 271 … mismatches: 0` | `files checked: 271 … mismatches: 0` | 一致(※1) |
| `check_c_dataflow`(GNU) | differing functions 0 | `differing functions 0`(900 関数、38547 組) | `functions 900, definition-read pairs 38547, differing functions 0` | 一致 |
| `check_c_dataflow --strict` | differing functions 0 | `differing functions 0`(900 関数、21637 組) | `functions 900, definition-read pairs 21637, differing functions 0` | 一致 |
| `check_c_cache` | 0 | `files: 15 differences: 0` | `files: 15 differences: 0` | 一致 |
| `check_c_target_builtins` | 0 | `files: 71 runs: 142 differences: 0` | `files: 71 runs: 142 differences: 0` | 一致 |
| 監査 159 本 | `files 159 agree 158 disagree 1`(`df06_cond_def_forms.c`) | `files 159 agree 45 disagree 114` | `files 159 agree 158 disagree 1`(`df06_cond_def_forms.c`) | 一致(※2) |
| `tgt.py`(3 ターゲット) | 残りは px02 / px08 / px23 / px24 だけ | 3 ターゲットとも 155 本 OK、残りは px02 / px08 / px23 / px24 | 3 ターゲットとも 159 本中 155 本 OK、残りは px02 / px08 / px23 / px24 | 一致 |

※1 手元のコーパスには `beginners-C-program-examples` と `vscode-triview-samples`(PC のフォルダーを直接参照)もありました。
クラウドには無いので、zlib 15・c-testsuite 220・Lua 34・SQLite 2 の 271 本で測っています。

※2 `summary.py` の出力は、手元の `summary_ck.txt`(55 行)と 5 行だけ違います。どれもパスの区切り文字、
例外メッセージの言い回し(`OverflowError`)、道具の行番号の違いで、判定は同じです。

## 4. `src` を変えないと再現できない理由(1 行)

`src/orionparser/languages/c/preprocess.py` の 342 行:

```python
path_style="posix-mnt" if self.posix else "native", …      # self.posix = (os.name == "nt")
```

Windows 以外では `path_style="native"` になり、前処理エンジン(`cpp/preprocessor.py` の `spell`)は `native` のとき
`host.replace("/", "\\")` でファイル名を書きます。Linux では行マーカーが `# 0 "\\home\\user\\…\\a01_kr.c"` になり、
グラフの File ノードが起点のファイルと結び付きません(`check_c_cases` の 172 本が `no File node`)。

入れた変更(これだけです。測定に使ったものと同じ):

```python
path_style="posix-mnt" if (self.posix or os.sep == "/") else "native", …
```

`posix-mnt` は「ユーザのファイルは POSIX のパス、設定のヘッダーは `/usr/include/...`」という、GNU cpp と同じ書き方です。
判定の規則には触れません。ただし `/mnt/<1 文字>/` で始まる Linux の実パスを Windows のドライブと読む動作が残るので、
「POSIX のホスト用の書き方」を分けるのが本来の形です(段階 2 の Maker の仕事。仕様 §3 に既知の制限として書きました)。

作業ブランチ(`maker-z-audit9` + この 1 行)での確認: `check_c_cases` は `total 218: {'match': 172, 'clang-rejects': 46}`。
`tests/languages/c` と、未変更の側で落ちていた `tests/graph` の 8 ファイルは `687 passed, 2 skipped, 3 failed`
(落ちる 3 件は §5 の Windows 専用のもの)。このブランチでの全体の検査は、段階 2 の「Z の分の全体確認」で行います。

## 5. pytest の差 185 件の内訳(1 行変更の側)

合計は手元と同じ 5,473 件です。スキップ 147 件のうち 77 件(`not target dependent` 76、`GitHub repo fixtures not downloaded` 1)は
手元の 77 件と同じものと見ています(件数が一致。手元のスキップ理由の記録はありません)。

| 原因 | 件数 | クラウドでの結果 | テスト |
|---|---|---|---|
| `C:/tmp/fc_test/*.py` が無い | 49 | failed | `tests/gui/test_code_reconstruction.py` |
| `C:/tmp/reconstruct_test/{models,processor}.py` が無い | 59 | error | `tests/gui/test_full_reconstruction.py` |
| `C:/tmp/dfd_test/app.py` が無い | 26 | skipped | `tests/gui/test_dfd.py` |
| `C:/workspace/vscode-triview/samples` が無い | 34 | skipped | `tests/graph/`(adc.c を使うもの)ほか |
| `C:/workspace/OrionParser/parser_sample/python` が無い | 8 | skipped | `tests/languages/python/`(algorithms、flask) |
| **PC にしか無いファイル 小計** | **176** | | |
| 大文字小文字を区別しないファイルシステムと `/mnt/<ドライブ>` | 1 | failed | `test_c_pp_cases::test_same_as_gnu_cpp[pp]`(p38b、p38d、p40 の 3 ケース) |
| Windows のパスの意味論(`C:\inc\a` が絶対パス) | 2 | failed | `tests/graph/test_project.py` |
| `path_style="native"` / `/mnt` の書き方の期待値 | 3 | failed | `test_cpp_api.py` 2 件、`test_cpp_std.py` 1 件 |
| Windows 版 CPython の再帰の上限(3000。他は 10000) | 1 | failed | `test_syntax_errors[core:later-recursion-compile]` |
| Windows でだけ実行するテスト | 2 | skipped | `WSL is a Windows host feature`、`/mnt/<drive>/ paths name Windows files` |
| **Windows のホスト専用 小計** | **9** | | |

ほかに `tests/gui/test_views.py`(16 件)は、12 回中 6 回、Qt の中で異常終了しました(segfault。`test_welcome_page_hidden_after_file_load`、
裏のスレッドがファイルを読んでいる最中。未変更の側でも同じ)。通った回は 16 件とも成功で、上の集計は通った回の値です。

未変更の側の pytest は `5156 passed, 147 skipped, 111 failed, 59 errors` で、1 行変更の側より失敗が 55 件多くなります
(`tests/graph/test_recovery.py` 17、`test_c_audit9_m.py` 9、`test_lists.py` 8、`test_variants.py` 4、`test_macro_origin.py` 4、
`tests/languages/c/test_source_map.py` 3、`tests/conformance/test_c_cases.py` 2 ほか)。どれも §4 のファイル名の書き方が原因で、
1 行変更の側では通ります。

## 6. 判断が要ること

1. ~~§4 の 1 行を `src` に入れてよいか。~~ → 了承済み(2026-12-23)。`cloud/env-setup` に入れました。
2. **PC にしか無いファイルを `audit9-material` に足せるか。** `C:/tmp/fc_test`、`C:/tmp/reconstruct_test`、`C:/tmp/dfd_test`、
   `C:/workspace/vscode-triview/samples`、`C:/workspace/OrionParser/parser_sample/python`、`C:/workspace/beginners-C-program-examples`。
   足せば 176 件と `check_c_graph` の残り 2 コーパスも測れます(テストの中の `C:/` のパスは、環境変数などで切り替える修正が別に要ります)。
3. **Windows 専用の 9 件。** Linux では原理的に通りません。「Windows でだけ実行する」印を付けるか、基準値から外すかの判断です。
4. 段階 2(監査9回目の続き)には、まだ進んでいません。pytest が手元と一致していないので、進めてよいかはユーザに確認します。

## 7. 環境の作り直し方

```bash
tools/cloud/setup.sh                 # 全部(llvm gnu python target material corpus)。終わった段は飛ばす
. tools/cloud/env.sh                 # 検査の前に読み込む(clang 18.1.8、cpp / gcc の shim、ORION_GNU_PREFIX など)
tools/cloud/baseline_chain.sh <worktree> <ログの置き場>      # 表の検査を 1 つずつ。途中から再開できる
python tools/cloud/pytest_chunks.py <状態の置き場> --tree <worktree>   # テスト全体をファイル単位で。再開できる
```

- マシンが作り直されたら `tools/cloud/setup.sh` をもう一度実行します(Docker デーモンとコンテナの起動も含む)。
- 材料(`/home/user/a9`)の道具は、試す worktree の場所を直に書いています。別の worktree を試すときは
  `python tools/cloud/fix_material_paths.py /home/user/a9 --remap <古い場所> <新しい場所>`。
- 所要時間の目安(4 コア): 表の検査 8 項目で約 30 分、テスト全体で約 70 分(C++ 17 分、TypeScript 18 分、pedantic 8 分が大きい)。
- 基準の worktree の作り方: `git worktree add -b cloud/base-202a865 <場所> 202a865` のあと、`cloud/env-setup` の
  `tools/conformance/` の 8 ファイル(`gnu_env.py` と、それを使う 7 本)だけを取り出します。

## 8. 気づいたこと

- `uv.lock` が古く、`pyproject.toml` で必須になった networkx が入っていません(`--frozen` + 追加依存で回避)。`uv sync` だけだとロックが書き換わります。
- openpyxl(GUI の Excel 出力)と libclang は、どの追加依存にも入っていません。
- CI がありません。Linux で動かすなら、Windows を前提にした所(§4、§5 の Windows 専用のテスト、テストの中の `C:/` のパス)の整理が要ります。
- `tests/languages/c/test_cpp_api.py` の 323 行(`wsl`・`cpp`・`clang` が無い状態のテスト)は、クラウドでも通りました。
- `tools/cloud/fix_material_paths.py --remap` は、出力ファイル(`out/` など)の中のパスも書き換えます。記録として残す出力は、材料の外に置いてください。
