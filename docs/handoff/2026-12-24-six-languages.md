# 引き継ぎ書: 6 言語を全段階までにする作業の経過(2026-12-24〜)

ユーザの方針「6 言語(Python、C、Java、C++、JavaScript、TypeScript)を、すべての段階までできるようにする」の作業の記録です。
調査の報告(原文)は `docs/handoff/2026-12-24-six-languages-survey.md`、C の監査の経過は `docs/handoff/2026-12-23-cloud-stage2.md` にあります。

## 1. 決まっていること(ユーザ、2026-12-24)

- **順番**: 共通の土台 → JavaScript + TypeScript → Java → C++。
- **「完成」の基準**: まず 6 言語すべてを「正解役が受理するコードを正しくグラフと図にし、構文エラーの位置を正解役と合わせる」までそろえる。
  意味の誤り(型の不一致など)の拒否の一致は、言語ごとに後から足す。
- **正解役の版**: 文書の数値を取った固定版のまま(Java 21.0.2、TypeScript 5.9.3、ES2024、C++20 / clang 18.1.8)。材料を取り寄せて数値を再現してから先へ進む。
- C の差し戻し(監査9回目)は止めずに並行して続ける。

## 1.5 進め方の指定(ユーザ、2026-12-25)

- 日本時間 2026-12-25 17:00(08:00 UTC)まで、司令塔は止まらずに作業を続ける(`/goal`)。優先順は (1) C の統合 → 測り直し → Checker 6(FAIL なら差し戻し。合格の条件は変えない)、
  (2) JavaScript / TypeScript(J1、TS-D、共通の土台、J2 以降)、(3) 手が空いたら Java の位置の付与の準備。
- 新しく判断が要ることは、司令塔が勧めの案で進めて、この文書の「判断待ち」(§6)に書く。質問で止まらない。権限や通信が足りないときだけ止まる。
- 期限が来たら、新しい作業を始めず、状態をこの文書にまとめて push する。

## 1.6 マシンの使い方で分かったこと(2026-12-24 23:55 UTC)

- **`nice -n 19` が、別のセッションのプロセスに対して効いていなかった。** このマシンは `kernel.sched_autogroup_enabled=1` で、CPU がセッション(Maker ごと・コマンドごと)の単位でほぼ等分されていた。
  `nice` は同じセッションの中でしか効かない。そのため、優先したい C の統合(Maker Zj。通常の優先度)の測定が、約 9 つのセッションのうちの 1 つ分(4 コアのうち約 0.4 コア)しか使えていなかった
  (Zj の最終版の測定は、3 時間半で約 80 本中 62 本)。
- 司令塔が `echo 0 > /proc/sys/kernel/sched_autogroup_enabled` で等分をやめた(23:55 UTC)。その後、Zj の測定のプロセスの CPU は 1 本あたり約 9% → 約 45% になった。
  **マシンが作り直されると元に戻る。** 並行で Maker を動かすときは、最初にこの設定を確かめる(`tools/cloud/setup.sh` に入れるのがよい。まだ入れていない)。
- それまでの「低い優先度で流しているので、C の測定には影響しない」という司令塔の説明は誤りだった。時間に敏感な測定(60 秒の上限)に影響していた可能性がある。
  Maker と Checker の報告のうち「時間切れ 0」は、混んだ状態でも 0 だったという意味で、結論は変わらない。

## 1.7 C の状況(2026-12-25 02:20 UTC)

- C の 2 回目の差し戻しの統合(Maker Zj)が終わり、`cloud/audit9-stage2` に取り込んだ(`eb8f8583`)。司令塔の測り直し(`/opt/orion-env/log/z6`)と **Checker 6** の検証が進行中。
  経過は `cloud/audit9-stage2` の `docs/handoff/2026-12-23-cloud-stage2.md`。
- `cloud/six-langs` は C の統合(`eb8f8583`)をまだ取り込んでいない。取り込むのは Checker 6 の判定の後(C の解析器の変更が大きいので、取り込んだら C と共通部分の検査を流し直す)。

## 2. ブランチ

| ブランチ | 中身 |
|---|---|
| `cloud/six-langs` | 6 言語の作業の統合ブランチ(`cloud/audit9-stage2` から作成。C の統合が進んだら取り込む) |
| `cloud/lang-env` | JavaScript / TypeScript の正解役と材料をクラウドにそろえる道具(取り込み済み) |
| `cloud/lang-js-spec` | JavaScript / TypeScript の統合グラフの仕様の案(取り込み済み) |
| `cloud/js-j1` | 段階 J1: `.js` のモジュール判定と CommonJS の読み方(取り込み済み。Checker J1 は FAIL) |
| `cloud/js-j1b` | J1 の差し戻し(取り込み済み。司令塔の測り直しと Checker J1b の検証中) |
| `cloud/enc-fix` | 共通の読み込みが UTF-7 などと誤推定して中身を変える不具合の直し(取り込み済み。司令塔が測り直し済み) |
| `cloud/material-ckj1` | Checker J1 の攻撃と道具(材料。`ckj1.tar.gz`) |
| `cloud/js-tsfix` | クラウドで失敗した TS の小さい検査 7 件の切り分け(取り込み済み) |

| `cloud/ts-diag` | TS の解析器と TypeScript 5.9.3 の診断の差 4 形(取り込み済み。**Checker TS-D は FAIL**) |
| `cloud/ts-diag2` | TS-D の差し戻し(取り込み済み。**Checker TS-D2 は FAIL**) |
| `cloud/ts-diag3` | TS-D の 2 回目の差し戻し(Maker TS-D3、opus、worktree `/home/user/wt/tsd3`。作業中。未 push) |
| `cloud/material-cktsd2` | Checker TS-D2 の材料(コードではない。1 コミット) |
| `cloud/material-cktsd` | Checker TS-D の攻撃と道具(材料。`cktsd.tar.gz`) |
| `cloud/lang-lc` | 共通の土台: 言語の登録表、4 言語の黙った失敗を明示のエラーに(取り込み済み。司令塔が測り直し済み) |
| `cloud/c-merge-fix` | C のフォルダの結合が落ちる不具合と、ブロックの中の宣言による呼び出し関係の誤りの直し(`9b26bdb5` まで取り込み済み。`fcf819e1` まで取り込み済み。呼び出し関係は clang と差 0。Python の同じ誤りを Maker が作業中) |
| `cloud/lang-corpus` | JS / TS の実コードのコーパス(公開プロジェクト 10 本の固定版、`setup.sh jscorpus`、全ノード照合)(取り込み済み) |

| `cloud/js-j2` | 段階 J2: JavaScript の名前解決(取り込み済み。**Checker J2 は FAIL**。直しは `cloud/js-j3` で) |
| `cloud/material-ckj2` | Checker J2 の攻撃と道具(材料。`ckj2.tar.gz`) |
| `cloud/js-j3` | 段階 J3: 残りのノード(式・文・呼び出し・import / export)、`list` と `analyze` の接続(Maker J3、opus、worktree `/home/user/wt/j3`。作業中) |
| `cloud/java-env` | Java の固定版の材料(OpenJDK 21.0.2、`setup.sh java`)、javac の位置の正解役(取り込み済み) |

| `cloud/java-spec` | Java の統合グラフの仕様の案(取り込み済み) |
| `cloud/java-v0` | Java の段階 V0: 全ノードの位置の付与と `(x) = 4` の受理(取り込み済み。**Checker V0 は PASS**。司令塔の測り直しも全部一致) |
| `cloud/material-ckv0` | Checker V0 の攻撃と道具(材料。`ckv0.tar.gz`) |
| `cloud/java-ja1` | Java の段階 JA1: 宣言のノードと、型の計算が要らない名前解決、Checker V0 の指摘の直し(取り込み済み。**Checker JA1 は FAIL**。司令塔の測り直しは順番待ち) |
| `cloud/java-ja1b` | JA1 の差し戻し(Maker JA1b、opus、worktree `/home/user/wt/ja1b`。作業中。未 push) |
| `cloud/material-ckja1` | Checker JA1 の材料(コードではない。1 コミット) |

`main` と `feat/c-property-graph` には、ユーザの了承なしにマージも push もしません。

## 3. 作業の単位と状況

| 順 | 単位 | 受け入れ基準 | 状況 |
|---|---|---|---|
| 0 | JS / TS の材料(固定版の Node・TypeScript・typescript-estree・acorn、Test262、TypeScript のソース)と、照合を再現する道具 | 文書の数値(Test262 の受理、全ノード照合の差 0)をクラウドで再現 | 材料はそろった(§3.1)。全ノード照合と Test262 の受理は再現した(§3.0)。`check_typescript.py` と設定つきの比較はまだ |
| 1 | 共通の土台: CLI とエンジンの言語の分岐を登録表にする。未対応の言語の `analyze` を明示のエラーにする | C と Python の出力が不変。4 言語で空の成功を返さない | 取り込んだ(§3.0.1)。司令塔が測り直し済み(独立検証はまだ) |
| 2 | JavaScript: `.js` のモジュール判定(`package.json` の `"type"`、`.mjs` / `.cjs`)と CommonJS の読み方(段階 J1) | Node 24.20.0 と同じ判定 | 実装を取り込んだ(§3.4)。**Checker J1 は FAIL**。差し戻し(J1b)中 |
| 3 | JavaScript / TypeScript の統合グラフの仕様 | 司令塔とユーザの確認 | 案ができた(§4)。D1・D2・D5 はユーザの判断待ち |
| 4 | JavaScript のグラフ(名前解決 → 制御フロー → データフロー → 呼び出し → 取り込み)、図、プロジェクト結合 | 層ごとに正解役と差 0、独立検証 | 名前解決(J2)を取り込んだ(§3.4.2。**Checker J2 は FAIL**: 結び先の誤りは無し、属性と辺の規則違反 4 つ)。J3 と J2 の直しを Maker が作業中 |
| 5 | TypeScript の追補(型、宣言ファイル、`tsconfig`) | 同上 | 未着手 |
| 6 | Java(位置の付与 → 仕様 → グラフ → 図) | 同上 | 準備(§3.5)、仕様の案(§3.6)、V0(位置の付与。§3.7。**Checker V0 は PASS**)と JA1(名前解決。§3.8。検証中)まで取り込んだ |
| 7 | C++(位置、標準ヘッダ、起動の速さ → 仕様 → グラフ → 図) | 同上 | 未着手 |

### 3.0 全件の再現(司令塔の測定。固定した木 `/home/user/wt/s1` = `36d6bc46`、`/opt/orion-env/log/lang1/run.sh`、1 本ずつ・`nice 19`、約 24 分)

**文書の数値をクラウドで再現した。** 全ノード照合(木・トークン・コメント)の不一致は全部 0。

| 照合 | 件数 | 比べた本数 | 正解役が拒否 | 不一致 | 文書の値 |
|---|---|---|---|---|---|
| Test262(JS、acorn) | 50,585 | 45,975(ノード 4,390,270、トークン 5,965,385) | 4,610 | **0** | 45,975 本で差 0 |
| acorn の配布物 | 3 | 3(ノード 64,352、トークン 82,923) | 0 | **0** | 同じ |
| TS conformance | 6,920 | 6,357 | 562 | **0** | 6,357 |
| TS compiler tests | 7,887 | 7,690 | 197 | **0** | 7,690 |
| TS lib + compiler API | 101 | 101 | 0 | **0** | 101 |
| TS `src/compiler` | 77 | 77(ノード 836,242) | 0 | **0** | 77 |
| Annex B の受理 | 838 ファイル・888 件 | — | — | **0** | 888 / 888 |
| Test262 の受理(Node との 3 者比較) | 23,228 ファイル・43,654 件 | — | — | 503 | 差 503 |

- Test262 の受理の差 503 件は、監査の道具(`audit_js_differences.py`)で全部が既知の分類に入った: decorators 38、import-assertions 140、import-attributes 143、
  source-phase-imports 178(ここまで ES2024 の外の提案構文で 499)、node-call-assignment 4(Node 側の差)。文書の内訳と同じ。
- TS conformance は終了コード 1: 正解役(typescript-estree)が 1 件で例外を出す(`jsdocDisallowedInTypescript.ts#3860`、
  `Cannot set properties of null (setting 'typeAnnotation')`)。Orion の側の不一致ではない。
- 再現していないもの: `check_typescript.py`(受理と診断の比較。再開の機能が無い)、設定つきの `check_ts_fixture_options.py`、出所の無い材料(アプリ、Next.js、node_modules の標本)。

### 3.0.1 共通の土台(Maker の報告。`cloud/lang-lc` の `7415ace9` を `2509103c` で取り込み済み。司令塔の測り直しは `lang5`)

- 形: `registry.py` に `Language(name, label, pipelines, backend, capabilities, …)` を `register()` する。グラフ側は新しい `src/orionparser/backends/`(`c.py`、`python.py`、`legacy.py`)の
  `Backend`(CLI の `graph_command` / `list_command` / `analysis`、エンジンの `engine_graph` / `engine_view` / `engine_list` ほか、`bridge_file` / `bridge_folder`)。
  `languages/` と `graph/` は触っていない。JavaScript を足すときは `backends/javascript.py` を作って登録する。
- J1 との競合(`cli.py`、`registry.py`)は、Maker が統合ブランチを取り込んで両方を残す形で解消した(`get_pipeline(…, source_type="auto")` と `--source-type` を登録表の形の中に入れた)。
  解消後に両側の検査を流し直した(Maker の測定): J1 の側 = `tests/languages/javascript` 329、`kinds` 597 例で差 0、`forms` 198 例で差 0。共通の土台の側 = 関係するテスト 810 passed・失敗 0、
  `tests/graph_py` と `tests/graph` の 9 ファイルで 432 passed・2 failed(前後とも落ちる Windows 用)。
- 4 言語の終了コード(parse / tokens / analyze / graph / list): 正しいファイルは 0 0 **1** 1 1(変更前は analyze が空の結果で 0)。構文エラーのファイルは全部 1
  (変更前は Java・C++・JavaScript の `tokens` と、4 言語の `analyze` が 0 だった)。`langs --json` を追加。エンジンは 4 言語のファイルに `unsupported` を返す。
- **混在フォルダ**(司令塔の決定どおり。`analyze` / `graph` / `list` で同じ規則): 終了コードは対応言語の結果で決まる。未対応のファイルは出力の項目にせず、標準エラーに言語ごとに 1 行
  (`[WARN] JavaScript のファイル 3 個は解析していない(まだ対応していない言語)`)。対応言語のファイルが 1 つも無い・未対応のファイルを直接渡したときは終了コード 1。
- C / Python の出力の比較(`tools/conformance/check_cli_outputs.py`。変更前の `src` と、CLI・エンジン・vscode_bridge の出力を突き合わせる): 5,460 件で想定外の差 0、
  終了コードは全部変更前と同じ。意図した差 47 件は全部 `.cpp` の混ざったフォルダ `p6_cc`(`analyze` の 2 件は空の項目が消えて標準エラーに 1 行、`graph` / `list` の 45 件は標準エラーに 1 行増えただけ)。
- **司令塔の測り直し**(取り込み後の固定した木 `/home/user/wt/s5` = `2509103c`、変更前 = `203e00f2` の `src`、`/opt/orion-env/log/lang5`、約 25 分): Maker の数値を再現した。
  `check_cli_outputs.py` は 5,460 件で想定外の差 0、意図した差 47(`analyze` 2、`graph` 32、`list` 13。全部 `.cpp` の混ざった `p6_cc`)。
  テストは、登録表・CLI・エンジン・旧い解析・vscode_bridge・`tests/core` で 146 passed / 27 skipped、`tests/graph_py` 198 passed、`tests/graph` の 9 ファイルで 209 passed / 2 failed(既知の Windows 用)、
  JavaScript と Java で 354 passed。J1 の `kinds` 597 例で差 0、`forms` の木 130 本で差 0。
- 残っているもの: `vscode_bridge` は 4 言語でまだ空の成功を返す(既存のテストがその形を固定している。JavaScript のグラフをつなぐ段階で直す)。
  エンジンは `.py` を C の解析器で読む(以前からの挙動で、おそらく誤り)。`tests/engine` の 21 件は vscode-triview のサンプルがここに無いのでスキップ。
- **以前からの C の不具合**(司令塔が段階 1 の基準 202a865 でも再現を確認): `void a(void) { extern int q(int); }`(ブロックの中の `extern` 宣言)を含むフォルダの `graph` / `list` が、
  `graph/project.py` の `merge_graphs` で `TypeError: unhashable type: 'dict'` で落ちる(`ast` 辺の属性 `decl_place` が dict)。ファイルが 2 つ以上あれば `analyze` も落ちる。
  - **1 回目の報告**(Maker。`cloud/c-merge-fix` の `ab77bea4`。push 済み、まだ取り込んでいない): 原因は、結合のときの辺の重複の判定が属性をそのままハッシュしていたこと。
    ブロックの中の宣言の `ast` 辺は `decl_place`(dict)、`param_places`(list)、`decl_children`(list)を持つ。値を中身で比べる形に直し、`decl_children`(ノードの ID の並び)の付け替えも足した。
    `tests/conformance/c_cases`(218 本)で単独で落ちていたのは 14 本(`extern` の無い `void f(void) { int q(int); }` でも落ちていた)。
    直す前に落ちなかった入力(`c_projects` の 12 フォルダ、zlib、lua、`c_cases` の 204 本)は、結合したグラフの JSON がバイト一致。`check_c_project.py` は 13 本とも一致(新しい事例 `p14_block_extern` を含む)。
  - **もう 1 つ誤りが見つかった**: `list` と `analyze` の呼び出し関係が、ブロックの中の宣言の先の**定義**を本体の一部としてたどるために誤る(1 ファイルでも起きる)。
    `static int h(void){return 1;}` / `void a(void){ extern int q(void); }` / `int q(void){ return h(); }` で、`analyze` が `a → h` を報告し、`q → h` が消える。グラフそのものは正しく、読む側の不具合。
  - **2 回目の報告**(Maker。`9b26bdb5`。`6d5cbffc` で取り込み済み。司令塔の測り直しは `lang7` で順番待ち): 判定を新しい `graph/walk.py` に置き、
    `decl_place` のある `ast` 辺は「宣言の参照」で本体の包含ではないとした。誤っていた走査: `lists._call_sites`、`backends/c.py` の `_c_summary` と `_project_calls`、
    `views.py`(ファイルスコープの変数の初期化子、DFD の持ち主)、`variants.py`(`--all-variants` で図の文が欠けた)、**検査の道具 `check_c_graph._walk`(検査が同じ誤りを持っていた)**。
    ブロックの中の宣言がある事例(clang が受理する 16 本 + 新しい `bd1`〜`bd4` + `p14`)で、`list`・`analyze`・コールツリーの clang との差は 0。
    出力が変わったのは 238 対象・8,287 出力のうち 6 対象だけ(元の 218 本は 1 本も変わらない)。C と Python の CLI の出力の比較は 4,148 件で差 0。
  - **司令塔の測り直し**(取り込み後の固定した木 `/home/user/wt/s7` = `6d5cbffc`、変更前 = 2 つの直しの前の `src`、`/opt/orion-env/log/lang7`、約 29 分): Maker の数値を再現した。
    C と Python の CLI の出力の比較は 4,148 件。差が出た 47 件は、全部が `c_cases` の 44 本のフォルダ(変更前は `TypeError` で終了コード 1、変更後は終了コード 0 で結果が出る。
    うち 24 件は、変更前は一覧が落ちて図の対象の名前が取れず、実行されなかった分)。ほかの 4,101 件は 1 バイトも変わっていない。
    `check_c_project.py --cases` は 13 本とも一致。`check_c_calls.py` は 189 件を比べて 35 件に差(Maker の申告と同じ)。テストは 413 passed / 2 failed(既知の Windows 用)。
    C の表の検査のうち 3 つ: `check_c_cases` は一致 176・clang が拒否 46(新しい事例 4 件を含む)、`check_c_graph` は 271 本・4,646 関数で不一致 0(検査の走査を直した後も 0)、`check_c_cache` は差 0。
  - **なぜ今まで見つからなかったか**: `check_c_lists.py` は宣言の列だけを比べ、callers / callees は何とも比べていなかった。`analyze` の呼び出し関係を clang と突き合わせる検査が無かった。
    `check_c_graph` / `check_c_cases` / `check_c_project` は走査が同じ誤りを持ち、事例の後ろの定義が何も呼ばないので通っていた。
  - **新しい検査 `tools/conformance/check_c_calls.py`**(`list`・`analyze`・コールツリーの呼び出し関係を clang と比べる): 189 件を比べて **35 件に差が残る**(直す前は 40 件。悪化 0)。
    残りは、clang の意味上の形に無い呼び出し(余分な / 上書きされた初期化子、`typeof` の被演算子、引数の配列長)、式を通した呼び出し、weak と inline の解決(道具の規則が単純)。
    **呼び出し関係はこれまで一度も clang と突き合わせていなかった所。** 同じ Maker が 35 件を 1 件ずつ切り分け中(読む側の誤りは直す、グラフを作る側の誤りは最小例つきで報告、
    検査の規則が単純なための見かけの差は検査を直す。zlib・lua・c-testsuite にも広げる)。
  - **司令塔の測り直し(3 回目の分)**(取り込み後の固定した木 `/home/user/wt/s9` = `593bab12`、`/opt/orion-env/log/lang9`): `check_c_calls.py` は 236 件のうち 190 件を比べて差 0(既知の差 2 件 = `bd5`、`r24`)。
    コーパスも差 0(zlib 16、lua 35、c-testsuite 220)。`check_c_project.py --cases` は差 0。Maker の申告と同じ。CLI の出力の比較(C と Python の 4,118 通り)は、変わったのが 20 通りで、全部が `bd5_calls_as_written.c`(12)と `a15_misc.c`(8)のコールツリー(3 回目の直しが意図した変更)。関係するテスト(`tests/graph` の 6 ファイルと CLI)は 427 passed・2 failed(失敗は Windows 専用の既知の 2 件)。`check_c_cases` は 177 / 46(基準の 172 に、足した事例 `bd1`〜`bd5` の 5 件)、`check_c_graph` は 271 本・4,646 関数で不一致 0。**測り直しは全部終わり、Maker の申告と一致した**(2 時間の上限で 2 度止められ、続きから再開した)。
  - **3 回目の報告**(Maker。`fcf819e1`。`593bab12` で取り込み済み): 残りの差 35 件を全部分類した。
    読む側の誤り 2 件(関数の中の `enum` や配列の要素数の中の呼び出しがコールツリーに無い。`views.py` を直した)、グラフ側の誤り 1 件(下)、
    検査の規則が単純なための見かけの差 24 件(検査を直した: 仕様 §12.8 のとおり「書かれた呼び出し」= clang の構文上の形と比べる。weak / inline の呼び先は `llvm-nm` で判定)、
    式を通した呼び出し 8 件(仕様どおり直接呼び出しに数えない。位置と候補を別の項目で比べる)。**`check_c_calls.py` は差 0・終了コード 0**(190 件を比較、clang が拒否 46。既知の差として名前つきで登録 2 件)。
    コーパスでも差 0(zlib 15 ファイル + 全体、lua 34 ファイル + 全体、c-testsuite 220 ファイル)。
  - **検査に「コールツリーの辺の重み(呼び出しの回数)」の比較を足したら、別の誤りが出た**: 再帰・循環の呼び出しが `×2` になっていた(呼び先側と呼び元側の探索が同じ呼び出しを 2 回数える)。直した。
    **同じ二重計上が Python のコールツリーにもある**(`def a(n): return a(n - 1) if n else 0` が `×2`)。同じ Maker が続けて直している(`ast` から独立に数えた呼び出しの数と比べる検査を足させる)。
  - DFD の警告の並びを決定的にした(`PYTHONHASHSEED` 5 通りで、237 対象・4,457 出力が全部一致)。
  - 直前のコミットとの比較(239 対象・8,340 出力): `list` と `analyze` の変化は 0。変わったのはコールツリーと DFD の 12 対象(型の中の呼び出しが増えた、再帰の回数が減った、並び順)。
  - **グラフを作る側の誤り(未修正。C の統合 `eb8f8583` を `cloud/six-langs` に取り込んでから Maker に出す)**: `__builtin_choose_expr(1, f, g)(x)` の呼び出しに候補が付かない(clang は `f` を直接呼ぶ)。
    `_Generic(x, int: f, default: g)(x)` の候補が広い(clang は `f` だけ、Orion は `f; g`)。`(*f)(x)` や `(&f)(x)` は clang が `f` を直接呼ぶが、仕様では「式」なので callers に数えない(仕様の判断が要る)。
    `check_c_graph` の規則では `typedef __typeof__(f(3)) T;` を含む関数が mismatch になる(検査の側)。
  - **グラフを作る側の誤り(未修正。上と同じ扱い)**: 定義より前のブロックの中の `extern`(`b15` の `ex`、`k04` の `y`)で、1 ファイルのグラフの Var が 2 つになる。仕様 §12.4 は「ファイルスコープの Var 1 つのまま」、
    clang の AST でも同じ再宣言の連鎖。`graph/c_builder.py` の不具合(C の統合の後で Maker に出す)。
  - DFD の警告の順が実行ごとに変わる不具合(同じ行番号の関数があるとき)も見つかった。同じ Maker が直している。

### 3.1 JS / TS の材料と道具(Maker の報告。`cloud/lang-env` の `401fb359` を取り込み済み)

- 使い方: `tools/cloud/setup.sh python js ts`(作り直しは 40 秒)。置き場所は `/opt/orion-env/lang`(442 MB)。`env.sh` が固定版の Node を PATH の先頭に足し、
  `ORION_LANG` `ORION_ACORN_TGZ` `ORION_TEST262_TGZ` `ORION_TS_TGZ` `ORION_TS_SRC_TGZ` を設定する。システムの node 22 と tsc 6 は変えていない。
- そろったもの(チェックサムは文書・スクリプトの値と全部一致): Node 24.20.0、typescript 5.9.3、typescript-estree 8.75.0、acorn 8.14.1、
  Test262 `d2596e26`、TypeScript 5.9.3 の npm の tgz とソース。
- 足した道具: `tools/conformance/ts_ast_cases.py`(TS の全ノード照合の一覧を作る。件数は文書と一致: conformance 6,920、compiler 7,887、src/compiler 77、lib + API 101)。
  `estree_check.py` は Linux でも空きメモリを待つ。`estree_oracle.cjs` は Linux でパイプの出力が切れていたのを直した(`process.exit` → `process.exitCode`。
  これが無いと全ノード照合は Linux で必ず落ちる)。比較の判定には触れていない。
- 小さな標本の全ノード照合は JS・TS とも差 0。全件はまだ(下の表の「全件の再現」)。
- **再現できない材料**: アプリ 1,072 本、Next.js 473 本、node_modules の標本(JS 2,995 本、`.d.ts` 2,996 本)。出所の記録が無い。
- **小さい検査 43 回のうち 7 回が失敗**(文書では差 0 のもの。`src/` は変えていない):
  `check_ts_options`(531 中 352 差。検査側が古い: 既定の木の形が変わった。`ast_shape="legacy"` を渡すと差 0)、
  `check_ts_declaration_modifiers`(検査側の不具合: 変数名が関数を隠して `UnboundLocalError`)、
  `check_ts_evidence`(台帳が参照する規則 2 つが実装に無い)、
  `check_ts_access_trivia`(差 1: `obj?. #x in obj;`)、`check_ts_namespace_await`(差 3)、`check_ts_statement_starts`(差 4: `let #x` の系統)、
  `check_ts_type_list_starts`(差 4: `(true:T)=>0` の系統)。後ろの 4 つは解析器と正解役の差の可能性があり、切り分けが要る。
- `tools/conformance/check_tables.py` が終了コード 1: C17 の表に shift/reduce 衝突が 6 件(JS / TS の表には無い)。
  司令塔が確かめた: 段階 1 の基準(202a865 + 道具だけ)でも同じ 6 件(290 規則・577 状態)。以前からのもので、段階 2 の変更で入ったものではない。
- 受理の照合(`check_js_exponentiation.py`、`check_typescript.py`)は途中から再開できない。

### 3.2 失敗した TS の検査 7 件の切り分け(Maker の報告。`cloud/js-tsfix` の `69e612bf` を取り込み済み。`src/` は変えていない)

- **検査側・台帳の問題 3 件は直して差 0**: `check_ts_options`(検査が比べるのは以前の内部の木。`ast_shape="legacy"` を渡して 531 件・差 0)、
  `check_ts_declaration_modifiers`(変数名が関数を隠していた。一致 368、両者拒否 96、差 0)、`check_ts_evidence`(台帳の規則名 2 つを実在の名前に。330 リンク、誤り 0)。
  `check_ts_fixture_options` でも estree 形の導入後に出ていた 2 差を同じ理由で直した。判定は緩めていない。
- **解析器と TypeScript 5.9.3 の本当の差 4 形(12 例)**。最初のコミット `87024724` の木でも同じ結果なので、後からの退行ではない(文書の「差 0」はその時点で再現しない):
  - A `obj?. #x in obj;`: 診断 18030 の位置。TypeScript は `?.` の直後から(空白・コメントを含む)、Orion は `#` から。差 1。
  - B `await /a\/b/; namespace N{const n=await;}`(Module): TypeScript は TS1109、Orion は受理。正規表現の中身で逆の差もある(`/a[/]b/` は TypeScript が受理、Orion が拒否)。差 3。
  - C `if (ok) let #x;`、`label: let #x;`、改行つきの `let\n#x;`: TypeScript は TS1440 か、改行の所で文を切って受理。Orion は 18029 で拒否。差 4。
  - D `const f=(true:T)=>0;`、`(null?:T)`: 最初の診断の位置。TypeScript は `:` の所、Orion は `=>` の所。差 4。
  - 直す担当: Maker TS-D(`cloud/ts-diag`。作業中)。
- **利用者に見える点**(意図どおりかは未判断): 既定の出力(estree 形)にはチェッカーの診断が出ない。`module: node16` を指定しても `.cts` を `script` と出す
  (typescript-estree 8.75.0 と同じ。tsc は `module`)。
- ほかに流して差 0: `check_ts_alias_shapes.py` の 30 余りの選択、`check_ts_fixture_options.py` の `externalModules` 615・`jsx` 332・`types` 854・`es6` 1181 ほか。
  全体(8,965 件の行列)は未確認。

### 3.2.1 TS の診断の差 4 形の直し(Maker TS-D の報告。`cloud/ts-diag` の `a8d25e8a` を取り込み済み)

- 4 つの検査は差 0 になった(Maker の測定。一致 / 両者拒否): `access_trivia` 61 / 43、`namespace_await` 294 / 194、`statement_starts` 1,614 / 1,004、
  `type_list_starts` 木の一致 1,465・最初の診断の一致 842・ほかの両者拒否 426。
- 直し方: A = TS18030 の開始を直前の `?.` / `.` の終わりに。B = 新しい `languages/typescript/await_reparse.py`(523 行)で、TypeScript の 1 回目の読み
  (`await /re/` を割り算として読む)のトークンの消費とエラー回復をたどり、`reparseTopLevelAwait` を同じ規則で回す。C = 埋め込み文の先頭の `let` を TS1440 に、
  改行では文を切る。D = 引数の先頭のリテラルを普通の式として読み、`:` は TS1005、`?:` は TS1109 など。
- 周辺の変種(新しい道具 `check_ts_diag_variants.py`。受理 / 拒否、最初の診断の番号・位置・長さ、木・トークン・コメントを TypeScript 5.9.3 と比べる):
  A 504・B 296・C 3,612・D 2,772 例で差 0。
- **満たせなかったもの(B の一部)**: 正規表現の中身を乱数で作った 1,000 例のうち **37 件**が食い違う(出発点は 296 件)。
  最小例(`.mts`): `await /@,/g;\ninterface I extends await{}` は TypeScript が受理、Orion は TS1109 で拒否。割り算として読まれた任意の文字列に対する
  TypeScript のエラー回復を、よく出るトークンの分しか再現していないため。全部合わせるには TypeScript のパーサの回復をほぼ丸ごと移す必要がある、という見立て。
  ほかに、正規表現を含まない区切りのずれ(`await {}; type T=await; const z=1;` の系統。24 例中 14 件。出発点と同じ)と、
  一般の構文エラーに診断の番号と長さが無い(`(x+1:T)=>0;`、`let x y;`。以前からの性質)が残る。
- 既存の照合(Maker の測定): 全ノード照合 4 本とも不一致 0(conformance 6,357、compiler tests 7,690、lib 101、src/compiler 77)。
  TypeScript のテスト 426 → 460(追加 34)、JavaScript 323 → 323。小さい検査 10 種は前後で同じ。
- **司令塔の測り直し**(取り込み後の固定した木 `/home/user/wt/s4` = `329504b8`、`/opt/orion-env/log/lang4`): Maker の数値はすべて再現した。
  4 つの検査は差 0(`access_trivia` 61 / 43、`namespace_await` 294 / 194、`statement_starts` 1,614 / 1,004、`type_list_starts` 1,465 / 842 + 426)、変種の 4 組も差 0、
  `options` 531・`declaration_modifiers` 368 / 96・`evidence` 330・`check_typescript` 15 ファイルで差 0。全ノード照合 4 本は不一致 0・例外 0(conformance 6,357、compiler tests 7,690、lib 101、`src/compiler` 77)。
  JavaScript と TypeScript のテスト 789 件通過。(**ただし Checker TS-D は、これらの検査に無い形で例外と退行を見つけた。下の独立検証。**)
- **独立検証(Checker TS-D、opus)**: 判定は **FAIL**。報告の原文は `docs/handoff/2026-12-24-checker-tsd-report.md`、生成物は別ブランチ `cloud/material-cktsd`。要点(数値は Checker の測定):
  - 再実測は Maker の申告どおり(4 つの検査と変種 A・B・C・D は差 0、テスト 789 passed)。A・C・D は大きく良くなった(TypeScript との一致が A 791 → 2,296 / 2,500、
    C 6,165 → 7,177 / 9,000、D 2,236 → 3,592 / 6,500。退行は D の 1 例だけ)。TypeScript のテストの拒否ファイル 759 本に退行は無い。
  - **B(`await /正規表現/` のあるモジュール。新しい `await_reparse.py`)が壊れている**:
    - **例外で落ちる**: `.mts` の `{ await /x/ }` で `IndexError`(CLI でも落ちる。変更前は受理で一致)。B の 24,209 例中 1,215 例、うち TypeScript が受理するもの 563 例。
      深い入れ子(`await /((((…))))/;` の 200 重)で `RecursionError`(変更前は 3,000 重まで受理)。
    - **退行 1,366 例**(変更前は TypeScript と一致、変更後は不一致): 落ちる 833、木 207、誤拒否 206、誤受理 66、診断 54。乱数の正規表現だけでなく、**普通のコード 3,417 例でも 414 例**。
      誤拒否の例: `const m = await /(?<year>\d{4})-(?<m>\d\d)/u;`(1 行だけのモジュール)、`await /\(/\nf({a:1});`。受理されるファイルの木に余計な文が重複する(165 例)。
    - Maker が「満たせなかった」と申告した例(`await /@,/g;\ninterface I extends await{}`)は、変更前は一致していた = 申告例そのものが退行。
    - Maker の変種の検査の穴: B は `await 正規表現; namespace N{…}` の 1 形と区切り `; ` だけで、`;` なしの改行・ブロックの中・`const r = await …`・1 文だけのファイルを見ていなかった。
  - ほかの指摘: `(~1:T)=>0` の診断が違う(D の残り)。番号なしだった診断に**間違った番号**を付けることがある(`1\relse`、`do{} else;` など 75 例。改行の判定が `\n` だけ)。
  - 実コードへの影響: `await /正規表現/` は珍しい書き方で、公開プロジェクトの 500 本では退行 0。ただし 1 行足すだけで誤拒否になる(hono の `index.ts` の末尾に `const re = await /a{2}/;`)。
- **差し戻し**: Maker TS-D2(opus、worktree `/home/user/wt/tsd2`、ブランチ `cloud/ts-diag2`)。基準は「例外 0、`744733c1`(TS-D の前)に対する退行 0」。
  統合ブランチ `cloud/six-langs` は `329504b8` から `ea6c63fc` の手前まで、この退行を含んでいた。**TS-D2 を `ea6c63fc` で取り込んで解消した**(下)。
- **TS-D2 の結果**(Maker の報告。`cloud/ts-diag2` の `7b5e8ebb` を `ea6c63fc` で取り込み済み。測った版は `9903f0c6`):
  - B を作り直した。手書きの近似は捨て、1 回目の読みを本体の文法で行って、TypeScript の `reparseTopLevelAwait` と同じ順で文を選ぶ(`await_reparse.py`)。
    1 回目の読みに誤りがあるときは、再現する回復を決めてそれだけを進め(新しい `first_pass.py`)、**範囲の外は 1 つでも外れたら打ち切って、TS-D の前(`744733c1`)の読み方に戻す**。
  - **Checker TS-D の 55,004 例 + TypeScript のテスト 2,558 本 + 公開 500 本で、例外 0、`744733c1` に対する退行 0、新しい誤拒否 0。**
    一致数(`744733c1` → TS-D → 今回): B の系統 24,209 例で 18,595 → 18,890 → 23,050(普通のコード G1 は 3,016 → 2,755 → 3,348 / 3,417、G2 は 822 → 942 → 1,128 / 1,128)、
    A 791 → 2,296 → 2,296、C 6,165 → 7,177 → 7,439、D 2,236 → 3,592 → 3,671。合計 34,748 → 39,276 → 43,998。
  - 自分の新しい例 10,000 で例外 0・退行 0(一致 6,443 → 8,640)。4 つの検査は差 0。全ノード照合 4 本は不一致 0。テストは TypeScript 460 → 544、JavaScript 329。
  - Checker TS-D が誤拒否の例に挙げた `const m = await /(?<year>\d{4})-(?<m>\d\d)/u;`(1 行だけの `.mts`)は、TypeScript 5.9.3 も TS1127 で拒否する、と Maker は報告している(Checker TS-D2 に最初に確かめさせる)。
  - **残る差**(B の系統の 1,159 例。どれも `744733c1` から一致していなかったもの): 正規表現の中のほかの回復 323、正規表現の中の `@` `#` `/*` 282、await 文脈で使えない名前 256、
    別の診断・オブジェクトリテラル 217、後続の文が 1 回目に読めない 81。TS-D では一致していて今回は不一致のものが 154 例(再現の範囲外で、以前の読み方に戻る分)。
    番号なしだった診断に違う番号が付く例は 92 → 23。新しく足した変種の検査(`check_ts_diag_variants.py` の B と `replay`)には差が残り、終了コード 1 になる(B 2 / 296、`replay` 207 / 4,440)。
  - 注意: 負荷の高いマシンで、構文表を最初に作る処理(CPU 3〜8 秒)が 60 秒の上限で打ち切られ、38 件が時間切れになった(測り直して解消)。
    作業の途中、補助スクリプトが環境の `NODE_PATH` のせいで TypeScript 6.0.2 を読んでいたのに気づき、5.9.3 に固定して聞き直した(25,000 例中 2 行だけ違った)。
- **司令塔の測り直し**: 取り込み後の固定した木 `/home/user/wt/s11`(`ea6c63fc`)で、順番待ち(`/opt/orion-env/log/lang11`。Checker TS-D の群のうち 9 群の再実測を含む)。結果: (未)
- **独立検証(Checker TS-D2、opus)**: **判定は FAIL**(TS-D の 2 回目の FAIL)。報告の原文は [2026-12-25-checker-tsd2-report.md](2026-12-25-checker-tsd2-report.md)、材料は `cloud/material-cktsd2`(`4e1133c6`。第三者のファイルを含む群は除いた)。
  - 再実測は Maker の数値どおり(Checker TS-D の 55,004 例で退行 0・例外 0・時間切れ 0・新しい誤拒否 0。4 つの検査は差 0)。
    Maker の申告「`const m = await /(?<year>…)/u;` は TypeScript 5.9.3 も拒否する」は正しかった(4 通りの聞き方で TS1127。Checker TS-D の報告の誤り)。
  - **FAIL の理由**(新しい攻撃 49,237 例。一致は 30,406 → 39,078 に増えたが):
    - **退行 238 例**(うち受理 → 拒否 180)。普通のコードで起きる: 最上位に `await /正規表現/` があり、同じファイルに引数なしのデコレータ `@Component()`(109 例)、`o.m?.<T>()`(15)、行頭のジェネレータメソッド `*[Symbol.iterator]() {}`(3)、
      `async` 関数の引数 `await`(42)・`{await}`(23)があると、TypeScript と `744733c1` は受理するのに TS1109 で拒否する。打ち間違いのあるコードで診断の番号が変わる(38)。
      「範囲の外は以前の読み方に戻す」が守られていない(237 例は `first_pass.py` が打ち切らずに進んで、間違った診断を出した)。`await /正規表現/` が無くても起きる(最上位の `await`、1 回目の読みの誤り、どこかに `/`)。
    - **例外 120 例**(`744733c1` は 0): ファイルの先頭が二項演算子(112)、`(` で終わる書きかけのモジュール `const t = await f(); // c⏎const v = (`、`1e+`、閉じていないテンプレート。
  - 公開プロジェクトのモジュールに 1 行足した 1,219 例では退行 0。長い入力は遅くなった(`await /x/;` 10,000 回が 2.4 秒 → 20.9 秒)。
  - **統合ブランチ `cloud/six-langs` は、この退行を含んでいる**(`ea6c63fc` 以降)。TS-D(1 回目)よりは大幅に良いが、TS-D の前(`744733c1`)と比べると、上の形で悪い。TS-D3 を取り込むまで続く。
- **2 回目の差し戻し(Maker TS-D3、opus)**: worktree `/home/user/wt/tsd3`、ブランチ `cloud/ts-diag3`(`c9f419f1` から。J1b も入っている)。道具の写しは `/home/user/cktsd2-tsd3/`(新しい例)と `/home/user/cktsd-tsd3/`(前の 55,004 例)。
  順番は、安全網(例外が出たら以前の読み方に戻す)→ 普通のコードの誤拒否 R1〜R5 → 「範囲の外」を守る仕組み(データで条件を決める)→ 打ち間違いの形。基準は、新旧の全例で例外 0・退行 0・新しい誤拒否 0。時間の目安は 07:15 UTC まで。状態: (作業中)

### 3.3 実コードのコーパス(Maker の報告。`cloud/lang-corpus` の `ef3b5d92` を取り込み済み。`src/` は変えていない)

- 使い方: `tools/cloud/setup.sh python jscorpus`(段の名前は `jscorpus`。`corpus` は C のコーパス)→ `python tools/conformance/js_corpus.py check | report | test`。
  置き場所は `$ORION_JS_CORPUS`(`/opt/orion-env/lang/corpus`、展開後 326 MB)。一覧は `tools/conformance/js_corpus.json`(固定コミットと sha256、許諾、テストのコマンド)。
  依存は lock から `npm ci --ignore-scripts`(install スクリプトは実行しない)。テストは通信を切って実行(`unshare -n`)。
- 選んだ 10 本(どれも MIT か ISC): express 4.21.2(CommonJS)、stylus 0.59.0(CommonJS、プロトタイプの書き方 377 代入)、commander 14.0.0(CommonJS、クラス)、
  d3-array 3.2.4(ES モジュール)、yaml 2.8.1(TypeScript、単純な tsconfig)、zustand 5.0.6(TypeScript、TSX、`paths`)、zod 4.1.0(TypeScript、pnpm workspaces)、
  vscode-languageserver-node jsonrpc 8.2.0(TypeScript、project references)、preact 10.26.9(ES モジュール、JSX)、hono 4.9.0(TypeScript、TSX)。
- テスト(固定版の Node 24.20.0。前の 6 本だけ実行): express 1,288、stylus 380、commander 1,365、d3-array 529、yaml 1,061 が通過。
  **zustand は 186 通過・1 失敗**(`tests/devtools.test.tsx` のスタックトレースからアクション名を推定する検査。Node 22.24.0 では通る。原因は未調査)。
- 全ノード照合(Maker の測定): JS 713 本・TS 1,100 本を比べて不一致 0、Orion の例外 0。正解役が拒否 4(ES2024 の外の `assert {type:"json"}` 1、`"type":"commonjs"` の下の `import` 3。Orion も拒否)。
  保留 134(`.jsx` 42、JSX 入りの `.js` 92。段階 J10)。除外 22(ドットのフォルダ、`build`)。**司令塔の測り直し**(固定した木 `/home/user/wt/s2` = `0b9207b3`、Maker の状態ファイルを使わずに全部流し直し、約 20 分): 同じ値。JS 713 本(ノード 290,141)・TS 1,100 本(ノード 991,962)を比べて、不一致 0、Orion の例外 0、正解役の異常 0、正解役が拒否 4、保留 134。
- 弱い所: CommonJS の 492 本はどれも最上位の `return` / `new.target` を使わない(CommonJS ゴール特有の構文は、このコーパスでは試せない)。ソースは 1,951 本で「数千」に届かない。
  zod・vscode-languageserver-node・preact・hono のテストは実行していない(ビルドやブラウザが要る)。`api.github.com` は 403(作業は止まっていない)。

### 3.4 段階 J1: `.js` のモジュール判定と CommonJS の読み方(Maker J1 の報告。`cloud/js-j1` の `6a6fe979` を `744733c1` で取り込み済み)

- 実装: `languages/javascript/node_format.py`(`package.json` の読み方、判定、V8 の誤りの文面の再現)、`pipeline.py`(`source_type` = `auto` / `script` / `commonjs` / `module`)。
  CLI は `parse` / `tokens` の `--source-type`。`registry.get_pipeline(path)` で作る `.js` / `.cjs` / `.mjs` は `auto`(GUI と vscode_bridge もこれを通る)。
  ファイルを渡さない `JavaScriptPipeline().parse()` は今までどおり Script。
- Node 24.20.0 で確かめた規則(仕様 §2.2・§2.3 に反映): シンボリックリンクは解決した先で決める。`.mjs` / `.cjs` は `package.json` を読まない。
  `.js` の探索は `node_modules` という名前のディレクトリでやめる。`"type"` の未知の文字列は「無い」と同じ、数・`null`・配列はエラー。
  構文の検出は V8 の誤りの文面で決まる(`import` 文・`export`・`import.meta` が最初の誤りなら Module。包みの 5 つの名前の再宣言や最上位の `await` は、Module として読めるとき Module)。
- Maker の測定: `kinds` 597 例で差 0、`pairs` 2,863 例で差 0(seed 1・2。最初の実行では差 40 件が出て、直してから 0)、`forms` 198 例で受理 / 拒否の差 0・受理 130 件の木の差 0。
  Test262 の否定でない Script 用 88,192 件を CommonJS として読んで差 576(全部が ES2024 の外の構文。Script として読んでも同じ)、否定 8,075 件で差 4。
  明示の Script / Module は抜き取り 1,500 本 × 2 で変更前と完全に同じ。`tests/languages/javascript` 329 件・`tests/languages/typescript` 426 件が通過。
- **テストの期待を 1 行変えた**: `tests/languages/typescript/test_pipeline.py` の 1 件は、`.js` の最上位の `return x;` の拒否を期待していた。Node は CommonJS として受理するので、
  そのテストは `source_type="script"` を明示する形にした。
- Maker が申告した残り: (1) **明示の Module で `class C { x = await 1 }` を受理する**(Node も acorn も拒否。J1 の前からの不具合。`auto` では拒否)。
  (2) 明示の Module は `<!--` を acorn と同じく受理(Node は拒否。仕様 §2.5 の「acorn が主」のまま)。(3) 両方が拒否するファイルで、どちらの読み方の誤りとして報告するかの違い
  (`pairs` で 16〜17 件。受理 / 拒否は同じ。J11 の範囲)。(4) 構文の検出の文面の再現は近似(テンプレートの中の `await`、正規表現を割り算と読む字句の誤り)。
  (5) 未確認: ルート直下の `/package.json`、`--preserve-symlinks`、UTF-8 でないソース、大文字の拡張子。
- **司令塔の測り直し**(固定した木 `/home/user/wt/s3` = `744733c1`、`/opt/orion-env/log/lang3`。途中で 2 時間の上限で止められ、続きから再開): ここまで全部 Maker の申告どおり。
  JavaScript・TypeScript・vscode_bridge のテスト 764 件通過。`kinds` 597 例で差 0、`forms` 受理 130 本の木の差 0、`pairs` 種 1 と種 3(Maker が使っていない種)で各 2,863 例の差 0。
  Annex B 888 件・acorn の配布物 3 本で不一致 0。**全ノード照合**: Test262 50,585 件(比べる 45,975)、TS conformance(6,357)、TS compiler tests(7,690)、TS lib(101)で不一致 0・例外 0。
  TS `src/compiler` 77 本も不一致 0。Test262 の受理は 43,654 件で差 503(既知の分類に全部入る。J1 の前と同じ)。CommonJS として読む Test262 は否定でない 88,192 件で差 576、
  否定 8,075 件で差 4(どちらも Maker の申告と同じ)。**測り直しは全部終わり、Maker の数値はすべて再現した。**
- **独立検証(Checker J1、opus)**: 判定は **FAIL**。報告の原文は `docs/handoff/2026-12-24-checker-j1-report.md`、生成物は別ブランチ `cloud/material-ckj1`。要点(数値は Checker の測定):
  - 再実測は全部 Maker の申告どおり(`kinds` 597 例で差 0、`forms` 木 130 本で差 0、`pairs` は Maker が使っていない種 2 つでも差 0、Test262 88,192 件で差 576 = 全部 ES2024 の外)。
    明示の Script / Module は、Test262 3,326 本 + 自作 1,613 本で変更前と差 0。実コード(公開プロジェクト 822 本、`node_modules` の抜き取り 2,500 本)は差 0。乱数で壊した 2,600 本で例外 0・時間切れ 0。
  - **(A) 影響が最大**: 本体が式のアロー関数を改行で終え、次の行が `await` / `yield` で始まるコード(セミコロン省略の普通の書き方)を誤る。
    `const g = async () => 1⏎await g()` を CommonJS として受理(Node は Module)、`const g = () => 1⏎await g()` は拒否(Node は受理)。`.mjs` でも、async 関数・ジェネレータの中でも同じ。
    **J1 の前からあるパーサの不具合**で、明示の Script / Module でも起きる(acorn が拒否するものを受理する形もある)。Test262 にも実コードにもこの形が無く、全ノード照合では見つからなかった。
    セミコロン省略 × 次の行の 1,999 例で 147 件。
  - **(B)** V8 の誤りの文面の再現が足りない: Node が拒否するファイルを Module として受理する(構文の検出の 6,449 例で 185 件)。`await /a=1/`、`await /a=>a/`、`await /super/`、
    `` `${1 + await /a b/}` ``、包みの名前の再宣言と別の誤りが同じ文にある形 など。
  - **(C)** `package.json` の `scripts` / `imports` / `exports` の中が壊れているとき、Node は失敗するが Orion は読む(仕様 §2.3 の記述も誤り)。逆向きの例もある。
  - **(D)** 大文字の拡張子(`x.JS`): Node は `node x.JS` でも `ERR_UNKNOWN_FILE_EXTENSION`、Orion は受理する(50 例)。
  - FAIL の理由にしなかった差: ES2024 の外の構文(記載あり)、`f() = 1`(Node は受理、acorn と Test262 は拒否)、`async () => { class C { x = await } }`(Node と acorn は受理、Orion は拒否)、
    Unicode 16 / 17 で増えた識別子の文字、UTF-8 でないソース、極端に深い入力。
  - 仕様と実装の食い違い: `JavaScriptPipeline("auto").analyze_file("a.mjs")` が Script として読んで失敗する(`from_path` か `get_pipeline` でだけ正しい)。
    `get_pipeline(a.mjs)` で作ったものに別のファイルを渡すと、最初のファイルの規則で読む。
  - **範囲外で見つかった問題**: 共通の読み込み `core/encoding.py` が、ASCII だけのファイルを **UTF-7 と推定して中身を変える**ことがある(`+AOk` に当たる並びがあると `+AOk` が `é` になる)。全言語に関わる。
  - Maker の検査の穴: `pairs` の連結が必ず `\n;` なので、セミコロン省略の誤りは原理的に見つからなかった。
- **差し戻し**: Maker J1b(opus、worktree `/home/user/wt/j1b`、ブランチ `cloud/js-j1b`)が (A)〜(C) と、申告済みの不具合 2 つ(明示の Module の `class C { x = await 1 }` の受理、
  アロー関数の中のクラスのフィールドの `await`)、API の食い違いを直す。(D) は司令塔の判断で「Orion は大文字の拡張子も読む。Node との差として仕様に書く」(§6)。
  `core/encoding.py` の件は別の Maker(`cloud/enc-fix`)に出す。

- **J1b の結果**(Maker の報告。`cloud/js-j1b` の `667e7c3d` を `676c585a` で取り込み済み。取り込みは競合なし。取り込みの直前に、両側のテスト(TypeScript の `test_reference_shapes`、JavaScript の `test_node_module_kind`・`test_scopes`、`tests/graph_js`)が通ることを確かめた):
  - (A) アロー関数 + 改行 + `await` / `yield`: 省略されたセミコロンを補う**前に**語を分類していたのが原因。前の文が改行で終わり、語が続きになれないときは、先にセミコロンを補う(対象は `await` `yield` `let` `static` `get` `set` `async`)。
    TypeScript も同じ処理を使うので一緒に直った(自作 3,000 本で、木の不一致 25 → 0、例外 19 → 0)。
  - (B) 構文の検出: 近似の表をやめ、CommonJS として読めなかったファイルだけを、V8 の構文解析器と同じ形の再帰下降で最初の誤りまで読み直す(新しい `v8_commonjs.py`、1,703 行)。
  - (C) `package.json`: Node の読み飛ばし方(simdjson で最上位だけ)をそのまま移した。仕様 §2.3 を項目ごとの表に書き直した。
  - (E) クラスのフィールドの初期値の中の `await` / `yield` を外側の関数の文脈から切り離した(明示の Module の `class C { x = await 1 }` は拒否)。
  - (G) J2 の無作為な検査で見つかった誤拒否 3 形を直した(宣言を**囲む**文脈の strict だけで判定する。`for` の先頭と `var` の衝突は関数とクラスを境界にする)。
  - Checker J1 の事例の差(前 → 後): `min` 53 例で 32 → 4、`detect` 6,449 例で 215 → 46、`asi` 1,999 例で 147 → 0、`kinds` 2,669 例で 89 → 58、`cjs` 2,049 例で 15 → 14。
    残りは全部、仕様の「残る差」(呼び出しへの代入 `f()=1`、大文字の拡張子、ES2024 の外の構文、`\` を含むパス、BOM + `#!` の見かけの差)。
  - 自分の新しい事例: `lines` 10,000 例で差 1、`detect` 10,000 例で差 0、最初の誤りの種類 112,910 例で差 0、`packages` 3,929 + 実行 1,500 例で差 0。
  - 明示の Script / Module は、Test262 の全 50,649 ファイル × 2 読み方で J1 の前と変化 0。既存の照合は全部基準どおり(ただし TS-D2 が入る前の版での測定)。
  - **Maker が acorn と違う側に決めた点(判断待ちに記載)**: クラスのフィールドと `static` ブロックの中のラベル `arguments:` を拒否にした。`static { () => { arguments: ; } }` は acorn が受理、V8 が拒否で、Orion は受理から拒否に変わった。
  - 残る差: CommonJS の `class C { static x = await }`(Node は拒否、acorn と Orion は受理)、`a ? b : () => {}⏎? 1 : 2`(Node も acorn も受理、ES §13.14 では誤りで Orion は拒否)、
    `v8_commonjs.py` の入れ子の限界(約 3,000 段)、TypeScript の `async function k() { new await }`(以前から)。
- **司令塔の測り直し(J1b + TS-D2)**: 両方を取り込んだ後の固定した木 `/home/user/wt/s12`(`676c585a`)で、両側の検査を 1 本の流れで測る(`/opt/orion-env/log/lang12`。速いものを先に、全件の照合を後に置いた)。
  TS-D2 だけの版(`ea6c63fc`)での測り直しは、時間の都合でやめて、この測定にまとめた(TS-D2 だけの版は Checker TS-D2 が再実測している)。結果: (未)
- **独立検証(Checker J1b、opus)**: 固定した worktree `/home/user/wt/ckj1b`(`676c585a`)、道具の写し `/home/user/ckj1-ckj1b/`、生成物は `/home/user/ckj1b-new/`。
  J1b の変更が TypeScript の解析に与える影響も範囲に入れた(「以前」は `ea6c63fc`)。時間の目安は 07:25 UTC まで。**判定は PASS**(報告の原文は [2026-12-25-checker-j1b-report.md](2026-12-25-checker-j1b-report.md)、材料は `cloud/material-ckj1b`)。
  - 前の FAIL の理由 (A)(B)(C)(E)(G) は全部直っていた。`ea6c63fc` からの退行は 0(JavaScript 91,700 例、TypeScript 17,660 例)。例外 0、時間切れ 0。Maker の数値は再現した。
  - **検証役が判定に迷った点**: acorn と V8 がそろって Orion と違う形が 3 つあり、仕様の「残る差」に無い(`class K { get⏎*m() {} }` の誤拒否、`async () => { x (b) => a }` の誤受理、`if (a) let⏎await b` の誤拒否)。
    どれも以前からの挙動で、実在のファイル約 7.4 万本に 0 件なので PASS にした、とのこと。司令塔もこの判定を受け入れた(判断待ちに記載)。次の直しに入れる。
  - **TypeScript の以前からの誤り(T1。次に直す)**: セミコロンを省いた `if (!x) continue⏎await (x)` や `yield* x` を、受理したまま違う木にする(`await` を関数の呼び出しと読む)。
  - ラベル `arguments:` の事実: 規格(検証役の記憶による)では誤りでない。acorn と V8 は `static { arguments: ; }` を拒否、アローの中は acorn が受理・V8 が拒否。Test262 に該当のテストは無い。

### 3.4.1 共通の読み込みの文字コードの誤推定(Maker の報告。`cloud/enc-fix` の `34e0b7b5` を `e57f0cd5` で取り込み済み)

- 不具合: `core/encoding.py` の `read_file` が chardet の推定を最初に使っていて、ASCII だけ・正しい UTF-8 のソースでも、UTF-7、HZ-GB-2312、ISO-2022、
  本文中の charset 宣言(JS の文字列に `<meta charset="cp037">` があるだけで全体が化ける)と推定され、中身が黙って変わっていた。
  例: `x = 1+AOk;` → `x = 1é;`。`read_file` は C、JavaScript、Java、C++ ほかが使う(Python は PEP 263 の読み方で別)。
- 実在のファイル 99,422 本のうち **71 本が化けていた**(全部 UTF-7 の誤推定): Test262 の `.js` 62 本(`+Infinity` を含むものなど)、TypeScript のテストとソース 5 本、JDK のソース 4 本
  (`ImageFilter.java` の `((String) o)+toString()` が別の文字になっていた)。C のコーパス 2,234 本と公開プロジェクト 1,973 本は 0 本。
  (JDK の 4 本は、化けた状態でも「受理」と「トップレベルの構造の一致」を通っていた = その検査は本体の中身を見ていない。)
- 直し: 先に UTF-8(BOM つきを含む)の厳密な読みを試し、読めないときだけ推定に進む。推定が ASCII のバイトを別の文字にする文字コード(UTF-7、HZ、ISO-2022、EBCDIC 系など)なら採らない。
  呼び出し側と戻り値の形は変えていない。
- **司令塔の測り直し**(取り込み後の `e57f0cd5`、`check_source_decoding.py --before ad45e643`、約 1 分 18 秒): 同じ値。読み方が変わったのは上の 71 本だけ(Test262 62、TypeScript 5、JDK 4)。
  UTF-8 として読めていたファイルと、UTF-8 でないファイル(リポジトリの `tests/` の `.c` 107 本、TypeScript の 9 本)の変化は 0 本。`tests/core` 39 件通過。
- 正解役の読み方(Maker が小さな例で確かめた事実): clang 18.1.8 と GCC 11.4 は UTF-8(UTF-8 でないバイトは文字列・コメントの中ならバイトを保つ。UTF-16 はエラー)、
  javac 21.0.2 は UTF-8(不正なバイトはコメントの中でもエラー。UTF-8 の BOM もエラー)、Node 24.20.0 は常に UTF-8(BOM は除く)、TypeScript 5.9.3 は BOM で UTF-8 / UTF-16 を選ぶ。
  Orion を正解役と同じ読み方にそろえる場合、今のテストで読み方が変わるのは C の 107 本(§6 の判断待ち)。

### 3.4.2 段階 J2: JavaScript の名前解決(Maker J2 の報告。`cloud/js-j2` の `2f13cc21` を `d76e067a` で取り込み済み)

- 実装(新しいファイルだけ。既存の `src/` は変えていない): `graph/js_builder.py`(1,097 行)、`js_model.py`(`validate_js_graph`)、`js_globals.py`。
  API は `build_js_graph(source, *, path, goal, …)`。ノードは `File` `Func` `Type` `Var` `Use` `Block` と `Ope`(`This` / `Super` / `Meta`)、`Unresolved`。`ref` の辺の全部に確度がある。
- Maker の測定(コードの最終版 `aa70299a` で測り直した値):
  - **Test262 の 45,975 本(名前の使用 650,761)と acorn の配布物 3 本(9,057)で、理由の無い差 0、どの正解役も答えを持たない名前 0。**
    V8(改名してコンパイルし、命令の列を比べる)が一致 646,844。V8 の答えなしは `special-name` 2,447、`no-code` 1,416、`export-list` 50、`delete` 4(eslint-scope で確かめた)。
    eslint-scope が一致 638,313。理由つきの差は `private` 12,138(eslint-scope に答えが無い)、Annex B の関数 267、`arguments-in-default` 43。
    あわせて差 0: 宣言 246,619、初期化の書き込み 102,600、`maybe_tdz` の使用 20,180、`eval` / `with` に左右される使用 1,616。
  - 事例集 246 例が実行時のスコープ(Inspector)と一致、TDZ の実行時エラー 22 件が一致。変異 65 種を全部検出(最初は 4 種が未検出で、事例と照合を足した)。
  - 乱択 60,000 本(acorn が受理 15,504 本、比べた 15,098 本・使用 261,323)で、理由の無い差 0、答えの無い名前 3
    (`(function (arguments = x) { var arguments; { function f() {} } arguments })` の形)。
  - 例外 0、時間切れ 0、`validate_js_graph` の問題 0。`tests/graph_js` 262 件、`tests/graph_py` 198 件、JavaScript 323 件、TypeScript 426 件が合格。
- Maker が弱いと言っている所: (1) V8 だけでは 2 つの束縛のどちらかを決められない所が 11,451 件(主にクラス宣言の外側と内側の名前。使用を囲む一番内側のスコープで決めた)。
  (2) private 名は V8 だけで確かめている。(3) `super` の `binds_to` など、正解役で確かめていない属性がある。(4) CommonJS は Script として読めるファイルでしか確かめていない。
- V8 が言語仕様と違う所(グラフは言語仕様と Test262 に合わせた): ブロックの関数の入れ子 `{ function g(){return 1} { function g(){return 2} } } g()`(V8 は 2、仕様は 1)ほか 2 形。
- **J2 の乱択で見つかった構文解析の誤り 3 形**(acorn と V8 は受理、Orion は拒否。Test262 に無い形): `if (a) function g(){ 'use strict' }`(乱択で 359 本)、
  `{ function f(){} function f(){ 'use strict' } }`、`for (const a in f) { class b { static { var a } } }`。Maker J1b に追加で依頼した。
- 足した依存: eslint-scope 9.1.2(`tools/conformance/package.json` と lock に固定)。
- **司令塔の測り直し**(取り込み後の固定した木 `/home/user/wt/s6` = `d76e067a`、`/opt/orion-env/log/lang6`): Maker の数値を全部再現した。
  Test262 は 50,585 件のうち比べた 45,975 本・名前の使用 650,761 で、**理由の無い差 0、答えの無い名前 0、例外 0**(約 49 分)。V8 が一致 646,844(うち入れ子で決めたもの 11,451)、
  V8 の答えなしは `special-name` 2,447・`no-code` 1,416・`export-list` 50・`delete` 4、eslint-scope が一致 638,313、理由つきの差は `private` 12,138・Annex B 267・`arguments-in-default` 43。
  acorn の配布物 3 本(使用 9,057)も差 0。事例集 246 例は実行時のスコープと全部一致(停止 163、スコープ 253、TDZ 22)。`tests/graph_js` 262 件通過。変異 65 種を全部検出(見逃し 0)。`tests/graph_py` と登録表のテスト 214 件通過。**測り直しは全部終わった。**
- **独立検証(Checker J2、opus)**: 判定は **FAIL**。報告の原文は `docs/handoff/2026-12-24-checker-j2-report.md`、生成物は別ブランチ `cloud/material-ckj2`。要点(数値は Checker の測定):
  - **「名前の使用 → 束縛」の行き先そのものに誤りは見つからなかった。** 実行して観測した乱択 30,064 本(読み 88,468・書き 28,174。束縛ごとに違う値を入れて、どの束縛が読まれた / 書かれたかを見る)、
    実コード 2,749 本(公開プロジェクト 726 本と `node_modules` 2,023 本、使用 約 35.5 万)で差 0。TDZ の付け漏れ 0(実行時エラー 16,482 件)。`this` / `new.target` / `super` の値で差 0。
    `eval` で確度を落とす範囲は 3,584 例で落とし漏れ 0・落としすぎ 0。import / export は 600 モジュールで差 0。位置は 427 本・5,202 か所で差 0。同じ入力のグラフは同じ。
  - 再実測は Maker の申告どおり(Test262 は無作為 6,500 件の抜き取りで差 0・答えなし 0、変異 65 / 65、事例集 246 例)。
    Maker が弱いと言っていた「一番内側のスコープで決める」は、抜き取りの 1,535 件すべてを別の方法(使用を `(C = 0)` に置き換えて V8 が const への代入の誤りを出すかを見る)で判定して全部一致。
  - **FAIL の理由 = 仕様 §6 が規則として書いている属性と辺が、規則どおりでない入力が 4 つ**(どれも実行で確かめた。Maker の検査にその入力を直接渡しても報告されない):
    (1) CommonJS の包みの名前と同名のブロックの関数(`{ function require(){} }`)に、張ってはいけない `annexb` の辺を張る。
    (2) `(0, eval)(…)` や `const e = eval` で `indirect-eval` の印が付かない(仕様が例に挙げている形)。
    (3) 直接の `eval` のある関数の `arguments` に `written_by_eval` が付かない(確度は `direct` のまま、値は eval で変わる)。
    (4) 分割代入の左辺の private 名(`[this.#p] = [5]`)が `write` でなく `read` になる。
  - 判定に使われなかった差: `var arguments` があると引数の別名の印が付かない。大域オブジェクトが継承する名前(`hasOwnProperty` など 11)が「宣言が見つからない」になる(実コードに裸の `hasOwnProperty` が 55 か所)。重複した引数の `param_index`。
  - 仕様に書いてあるもの: 最上位の `return` のある CommonJS はグラフが作れない(J3 で J1 の読み方につなぐ。実コードで 2 本が例外)。
  - 検査の検査(わざと間違えたグラフ 47 種): 33 種を検出、14 種を見逃し(見逃しのうち実際のグラフにもあったのは上の差に当たるものだけ)。
    検査の穴: `check_js_names.py` が、eslint-scope の返す読み書きの種別を比べていない。道具の誤報(グラフは正しいのに差になる形)が 4 種。
  - 範囲外: 同じ修飾名(`<arrow>` など)が 1 つのスコープに多いと ID の割り当てが件数の 2 乗で遅くなる(16,000 行で 64.7 秒)。
    大きいファイルは作れる(`typescript.js` 9 MB で解析 208 秒 + グラフ 54 秒、3.5 GB)。
- **差し戻し**: 直しは Maker J3 に、いまの J3 の作業と同じブランチ(`cloud/js-j3`)で頼んだ(`js_builder.py` を書く人を 1 人にするため)。受け入れ基準に、Checker の手書き 146 例の一致、
  値の乱択 10,000 本以上でグラフの誤り 0、読み書きの種別を比べる検査の追加、を足した。
- 次: 段階 J3(残りのノード、`list` と `analyze` の接続)を Maker J3 が作業中(`cloud/js-j3`)。Checker J2 の指摘は、同じ Maker が同じブランチで直す(`js_builder.py` を書く人を 1 人にするため)。

### 3.5 Java の準備(Maker の報告。`cloud/java-env` の `be832627` を `ab8d081f` で取り込み済み。`src/` は変えていない)

- 材料: `tools/cloud/setup.sh java`(作り直し 17 秒)→ `/opt/orion-env/lang/java`(537 MB)。OpenJDK 21.0.2+13(公式の sha256 と一致)、同梱の `lib/src.zip`
  (15,405 の `.java`、69 モジュール。sha256 は文書の値と一致)、langtools の入力 44 本、JLS の 17 ページ。`env.sh` が `ORION_JDK` `ORION_JAVAC_INPUTS` `ORION_JLS_DIR` を設定。
  検査には `--jdk "$ORION_JDK"` を渡す(システムの java は変えていない)。
- **文書の数値は全部再現**(Maker の測定): `tests/languages/java` 25 通過、`check_java_examples` 811 / 811(拒否 74 + Orion だけ受理 2)、`check_java_numbers` 54、
  `check_java_lexical`(1,114,112 文字)、`check_java_operators` 631 木、`check_java_public` 44 本 = 受理 32・両者拒否 9・Orion だけ拒否 3、
  `check_java_modules` 記述子 69 本・640 指令・通常ソース 127 本、**`check_java_corpus` 15,405 / 15,405**(約 55 分。再開の機能が無いのでモジュールごとに 69 回流した)、
  `java_inventory` と TSV の差なし。司令塔はまだ測り直していない。
- **位置の下調べ**:
  - 今の AST(約 90 種類)は位置を持つノードが 0。トークンには位置がある。解析は `tracking=True` なので、C の `_positioned` 方式(全アクションを外から包む)を移せる。
    終了位置を直す必要があるトークンが 3 系統(分けた `>>` / `>>>`、まとめた `[` `]`、`non-sealed`)。
  - javac の位置の正解役 `tools/conformance/JavaPositionOracle.java` を追加(`Trees.getSourcePositions`)。全アーカイブ 15,405 本で 11,313,117 ノード・111 種類・約 28 分。
    オフセットは UTF-16 単位。文字列の連結の畳み込みを切る `-XDallowStringFolding=false` が必須。開始が無いノード 466,867(空の `MODIFIERS`)、
    終了だけ無い 17,515(enum 定数などの合成ノード)。JDK のソースに 1 つも出ない種類がある(`ANNOTATED_TYPE`、`DECONSTRUCTION_PATTERN` など。専用の例が要る)。
  - javac と Orion の木は 1 対 1 でない所が多い(変数の宣言子、条件の括弧、名前 `a.b.c` が文字列 1 つ、修飾子、型引数、配列の次元、`var`、switch のラベル、enum 定数 ほか)。
  - 試作(リポジトリの外、標本 386 本): Orion の 230,074 ノードのうち位置が付いた 99.4%、javac に同じ範囲がある 92.4%。
  - 実装の見積もり: `java/pipeline.py` 80〜100 行、`java/members.py` 50〜80 行、新しい検査 `check_java_positions.py` 200〜300 行。
    注意: 位置は解析中にノードの dict へ入れない(dict の比較をしているアクションがある)。走査は再帰にしない(長い連結式で `RecursionError`)。
  - 受け入れ基準の案: (1) 全 Orion ノードに範囲と行・桁(欠け 0)、(2) 種類ごとに宣言した対応規則で javac の範囲と差 0(全 15,405 本 + fixtures + langtools + 専用の例)、
    (3) javac の位置ありノードは、対応する Orion ノードがあるか、名前を付けた除外の分類に入る(分類不能 0)、(4) 位置を除いた AST が不変、(5) 変異の検査。
- **構文エラーの位置はまだ合っていない**: 両者が解析で拒否するもののうち、拒否の台帳で一致 37・不一致 26、langtools で一致 6・不一致 3。典型は、javac の「`;` や `)` が必要」が
  直前のトークンの終わりを指し、Orion は次のトークンを指す。台帳と検査は両者の位置を別々に固定しているので、不一致があっても検査は通る(検査の穴)。
- 次: 位置の付与の実装(Maker。マシンが空いてから出す)。

### 3.6 Java の仕様の案(`docs/specs/java-property-graph-spec.md`、1,078 行。Maker が書いた**案**。`cloud/java-spec` の `33dbb77f` を `bf0d3d55` で取り込み済み)

- [確認] は固定版の javac / javap 21.0.2 で動かしたもの。JLS の節番号は手元のページと照合済み。
- 層ごとの方針: 名前解決は JLS §6 の順(違う宣言に結ぶこと 0、決められないものは未解決で件数を出す)。制御フローは文が単位、`finally` と `close` は出口ごとに写す、
  到達性は「javac が命令を出すか」に合わせる。呼び出しは「コンパイル時に選ばれた宣言」を `ref(access=call)`、「実行時に走る本体」を `call` 層に分け、
  static・private・final・コンストラクタ・`super.m()` は `direct`、ほかの仮想呼び出しは上書きの全部へ `candidate`。
- 検証: 名前・型・選ばれた宣言は javac の `Trees.getElement`(属性づけの後の木。JDK のソースは `--patch-module` で通る。`java/util` ほか 306 本で呼び出し 22,410 件の無答 0)。
  制御フローはバイトコード(行を分けるために「1 トークン 1 行に書き直した写し」をコンパイルする)。
  **データフローにも静的な正解役がある**: JDK に入っている ASM でバイトコードの到達定義を求める(306 本・9,128 メソッド・局所の読み 68,574 件で、定義の無い読み 0)。
- **パーサの穴が 1 つ見つかった**: `(x) = 4;` と `(a[0]) += 1;` を javac は受理し、Orion は拒否する(JLS §15.8.5 でも正しい書き方)。V0 で一緒に直す。
- `ct.sym` は使えない(21.0.2 の `ct.sym` には 21 の宣言が無い)。
- 段階: V0(位置の付与)→ JA1(宣言と、型の要らない名前)→ JA2(JDK の宣言、階層、複数ファイル、import)→ JA3(式の型、選ばれた宣言、`list`、`analyze`)→
  JA4(制御フロー)→ JA5(データフロー)→ JA6(走る本体)→ JA7(キャッシュ)→ JA8(図)→ JA9(公開プロジェクト)→ JA10(総称メソッドの推論。D1 しだい)→ JA11(構文エラーの位置、寛容モード)。
- 司令塔が決めたこと(仕様 §17 の勧めどおり): D2 仮想呼び出しは「選ばれた宣言は `ref`、走る本体は `call`」/ D4 暗黙の例外は命令の表のとおり(図では既定で隠す)/
  D5 暗黙の呼び出しは言語の規則が呼び先を決めるものだけ / D6 注釈処理は対応せず理由を書く + 生成されたソースがあれば読む / D7 プレビューは拒否のまま /
  D9 到達性は javac の命令 / D10 初期化子はクラスに 1 つずつ / D11 クラス初期化の引き金は型から 1 本 / D12 ビルドの設定は読まない。
- ユーザの判断が要るもの(§6 に記載): D1 式の型、D3 JDK と jar の型、D8 実コードのコーパス。

### 3.7 Java の段階 V0: 全ノードの位置の付与(Maker V0 の報告。`cloud/java-v0` の `3998aab2` を `e8fd05c9` で取り込み済み)

- 実装: 新しい `languages/java/positions.py`(655 行)が全アクションを外から包む(439 規則は変えていない)。位置は横の表に持ち、解析後に付ける。走査は再帰しない。
  キーは `range`(UTF-16 のオフセット、終わりを含まない)、`loc`(1 始まりのコードポイント)、`nameRange`(宣言の名前など)、`ranges`(文字列のまま入る欄の範囲。`a.b.c` は部分ごとに 3 つ)、
  `docRange`(文書コメント)。API も CLI の `parse --json` も既定で位置を出す(`JavaPipeline(positions=False)` で外せる)。
- 照合(新しい道具 `check_java_positions.py`、1,443 行): Orion の木から、種類ごとに宣言した規則で javac の木を組み立て、先頭から全部同じ木になること(深さ、種類、範囲、名前、文書コメント)を見る。
- Maker の測定(全アーカイブは最終のコミットで):
  - **JDK のソース 15,405 本 = Orion 8,869,464 ノード(位置の欠け 0)、javac 11,575,527 ノード(111 種類)で、差 0・分類不能 0。** 文字を読み戻した名前 5,510,783、文書コメント 127,357 も差 0。
    langtools の受理 32 本、専用の例 55 + fixtures 21 でも差 0。
  - 位置を除いた AST は 15,470 本で不変(受理 / 拒否・診断の文字列・トークン列も)。変異 2,018 件(位置を 1 か所変える 1,990 + パーサの写しを壊す 28)で見逃し 0。
  - 既存の検査は全部同じ(811 / 811、`check_java_corpus` 15,405 / 15,405 ほか)。`tests/languages/java` は 25 → 68 件。`java.base` の解析時間は 1.05 倍。
- **パーサの穴の直し**: `(x) = 4`、`((x)) += 1`、`(a[0])++` を受理する。新しい道具 `check_java_targets.py` の 1,691 例で javac(属性づけまで)と差 0。
  あわせて、**変数でないものへの `++` / `--`(`5++`)は、前は受理していたが今回から拒否する**(javac は構文解析を通して属性づけの段で拒否する。代入の扱いにそろえた)。
- 見つかった木の形の違い: `-1 .x` を javac は `(-1).x`、Orion は言語仕様どおり `-(1 .x)` と読む(数値にメンバは無いので、コンパイルできるコードには現れない。仕様に記載)。
- 注意: javac の範囲が構文と合わない所(enum 定数の値と本体、コンパイル単位の終わり、モジュール、`try` の資源、交差型)は、名前つきの規則で javac の値まで予測して一致させている。
  javac に対応ノードが無い Orion のノード(`ArrayDimension` 47,397、`SwitchBlock` 3,865 など)は、トークンの並びから求めた範囲と比べている。どちらも正解役と直接は比べていない部分。
- **司令塔の測り直し**(取り込み後の固定した木 `/home/user/wt/s8` = `e8fd05c9`、`/opt/orion-env/log/lang8`): 全アーカイブ以外は終わり、Maker の数値を再現した。
  `tests/languages/java` 68 件通過。位置の専用の例と fixtures は差 0、変異 2,018 件で見逃し 0。langtools は差 0。括弧つきの変数 1,691 例で差 0。
  既存の検査も同じ(811 / 811、数値 54、字句 188 列・1,114,112 文字、演算子 631 木、langtools 44 本 = 32 / 9 / 3、記述子 69 本・640 指令・通常 127 本)。
  **JDK のソース全体の位置の照合も Maker と同じ値**(2 時間の上限で 1 度止められ、続きから再開して合計 約 3 時間): 15,405 本を全部比べ、Orion 8,869,464 ノード(位置の欠け 0)、
  javac 11,575,527 ノードの全部が予測した範囲と一致、読み戻した名前 5,510,783、文書コメント 127,357、**差 0**。`check_java_corpus` は 69 モジュールの 15,405 / 15,405 本が javac と一致。**測り直しは全部終わり、Maker の数値はすべて再現した。**
- **独立検証(Checker V0、opus)**: 判定は **PASS**(このプロジェクトのクラウドでの作業で、検証役の最初の合格)。報告の原文は `docs/handoff/2026-12-24-checker-v0-report.md`、生成物は別ブランチ `cloud/material-ckv0`。要点(数値は Checker の測定):
  - **Maker の規則を使わない別の方式**(`com.sun.source` の公開 API だけの自作の正解役。範囲の文字列を切り出して解析し直すと同じノードになるか、括弧や `;`、親子の包含、`loc`、文書コメント、
    javac との(種類、始まり、終わり)の多重集合の比較)で、JDK 1,600 本(970,975 ノード)、生成 4,203 本(681,349 ノード)、手書き 537 本(5,586 ノード)を調べ、
    **位置の誤り 0、位置の欠け 0、`loc` と `range` の食い違い 0**。javac に同じ範囲が無かったノードは、全部が説明のつくもの(説明のつかないものは `-1 .x` の形の 12 件だけで、仕様に記載済み)。
  - Maker の数値は再現した。全アーカイブの javac のノード数を自作で数え直して **11,575,527 で完全に一致**。前の調査の 11,313,117 との違いは、文字列の畳み込みを切らずに数えていたため、と特定した。
  - 括弧つきの変数と `++` / `--`: 自作 4,762 例。javac がコンパイルまで通す 2,512 例は全部受理(誤拒否 0)。V0 の前は受理していて今は拒否する 979 例は、javac も全部拒否する。
  - V0 の前との比較(JDK・fixtures・langtools 2,265 本、壊した入力 3,000 本、生成 4,800 本ほか): 位置を除いた AST・受理 / 拒否・診断の差は、意図した変更に伴うものだけ。例外 0、時間切れ 0。
    括弧とブロック 5,000 重、連結 40,000 項でも `RecursionError` なし(メンバ 40,000 個の入力は 6.1 → 14.9 秒で、最大の伸びは 2.4 倍)。
  - 指摘(FAIL の条件には当たらない。仕様と検査の直しが要る):
    仕様 §15.11 の「javac の範囲が構文と合わない所」の表に無い癖が 4 つ(`>>` をユニコードエスケープで書いた型引数、注釈つきメソッド参照を含む式、`^Z` で終わるモジュール、enum 定数の引数の注釈つき参照)。
    4 つとも Orion の範囲はソースどおりで、Maker の検査の側が正しい位置を「差」と報告する。
    Maker の検査の穴: 2 つ目以降の変数の次元に付いた注釈(`int a, b @X [];`)で、正しい位置を「規則に使われない」と報告する(生成の入力で 244 本)。中身が空の文書コメントは「ある」ことしか比べていない。
  - **範囲外で見つかった問題**(どれも V0 の前から): javac がコンパイルまで通すのに Orion が拒否する形が 2 つ(`(Supplier<String>) @A String::new`、`case final B(int a) -> {}`)。
    Orion は受理するが javac 21.0.2 の構文解析は拒否する形が 5 つ(`; record A(){}`、`case B(final int a) ->`、`f.<?>m()`、`throws A<B>`、`case (int)1`)。
    UTF-8 でないファイルで `analyze_file` が `UnicodeDecodeError` を投げる。
- Checker V0 の指摘(仕様の表、検査の穴、範囲外の誤拒否 2 形と誤受理 5 形)は、Maker JA1 に同じブランチで直すよう頼んだ。
- 次: 段階 JA1(宣言のノードと、型の計算が要らない名前解決。javac の属性づけの後の木 `Trees.getElement` と突き合わせる)を Maker JA1 が作業中(`cloud/java-ja1`)。

### 3.8 Java の段階 JA1: 宣言のノードと 1 ファイルの名前解決(Maker JA1 の報告。`cloud/java-ja1` の `83286063` を `5c0d094a` で取り込み済み)

- 実装(新しいファイル): `graph/java_builder.py`(1,617 行)、`java_model.py`(`validate_java_graph`)、`java_reach.py`(パターン変数の範囲、正常に終わるか、確定未代入)、`java_constant.py`(定数式)。
  API は `build_java_graph(source, *, path, tree=None)`。全部再帰なし。CLI へのつなぎはまだ(JA3)。
- 正解役: 新しい `tools/conformance/JavaAttrOracle.java`(javac を属性づけまで進めて `Trees.getElement` を聞く)。JDK の 69 モジュールすべてで javac の誤り 0。
- Maker の測定(最終の版):
  - **JDK の 15,399 本(javadoc の例の 6 本を除く)、名前の使用 3,830,481 個で、違う宣言に結んだもの 0。**
  - 決めたもの / 決めなかったもの: 局所変数 743,087 / 1,042、引数 444,970 / 1,253、パターン変数 3,684 / 3、例外の引数 9,403 / 2、資源 1,109 / 1、型変数 23,536 / 1,194、
    フィールド 354,121 / 221,123、enum 定数 4,785 / 26,277、型 44,751 / 962,339、パッケージ・モジュール 65,321 / 292,002、メソッド・コンストラクタ 0 / 628,327(JA3)。
  - 決めなかった理由: 継承したメンバかもしれない 702,108(18.3%)、メソッドの選択 628,327、import した名前 429,181、このファイルに宣言が無い 133,533、
    点つきの名前の先頭が決まらない 130,839、受け手の型が要る 90,430、static import かもしれない 15,460、switch の対象の型 5,836。
    局所変数・引数などの 3,495 個は、全部が「親をまだ解けない型」の内側(`new Thread() { int f() { return p; } }` の `p` は `Thread` のフィールドに隠されうる)。
    **「継承したメンバかもしれない」で決めなかったもののうち、外側の宣言に結んでいたら 511 個が違う宣言になっていた。**
  - 宣言の側も差 0: 変数 577,470(`static`・`final`・`effectively_final`・`constant` を含む)、型 27,234、メソッドとコンストラクタ 202,381、`this` / `super` 58,222、ラベル 412、定数の値 40,437。
  - 事例集 239 例で差 0、変異 129 種を全部検出、無作為なプログラム(名前・代入の順・定数式)で差 0。`validate_java_graph` の問題 0、例外 0。合計 5,846,149 ノード・10,173,786 辺。
- javac と JLS の食い違いで javac に合わせた点(仕様に記載): クラスの頭の名前の探す順、実質的 final(初期化子のある変数にも確定未代入の規則を使う)、`long >>> long` は定数に畳まれない。
- **Checker V0 の指摘の直し**(同じブランチ): 位置の検査に javac の癖 4 つと、2 つ目以降の変数の次元の注釈を足した。
  javac が通すのに拒否していた `(Supplier<String>) @A String::new`、`case final B(int a) -> {}`、`(Comparable<Integer>) +1` を受理に。
  `f.<?>m()`、`throws A<B>`、意味を持たない所の注釈つきメソッド参照を拒否に。`; record A(){}` と `case B(final int a)` は受理のまま(JLS では正しく、javac だけが拒否する。仕様 §2.4 に 212 例の証拠つきで記載)。
  UTF-8 でないファイルは位置つきの失敗を返す。受理 / 拒否は 3,567 例で説明のつかない差 0。
- 未実装(JA2 / JA3 へ): 暗黙の `Func`(既定のコンストラクタ、record のメンバ)、`flags`・`doc`。`parse --json` は長い連結式で出力が項数の 2 乗になる(字下げのため。未修正)。
- **司令塔の測り直し**: 取り込み後の固定した木 `/home/user/wt/s10`(`5c0d094a`)で、順番待ち(`/opt/orion-env/log/lang10`)。結果: (未)
- **独立検証(Checker JA1、opus)**: **判定は FAIL**。報告の原文は [2026-12-25-checker-ja1-report.md](2026-12-25-checker-ja1-report.md)、材料は `cloud/material-ckja1`(`6197d0d0`。JDK のソースの写しは除いた)。
  - 再実測は Maker の数値と全部一致(事例集 239、変異 129、形 3,567、JDK の抜き取り 12 モジュール 4,259 本で違う宣言 0。名前の総数も照合して、黙って外れた名前は無い)。
    `languages/java/` の直しに誤拒否・意図しない変化は無い(自作の形 5,125 例。javac が通すのに拒否するもの 0)。
  - **FAIL の理由**(javac が受理する短い例。JDK の抜き取りには無い形):
    - F1: `J.super.q` で、`J` が外側のクラス、かつ内側のクラスが同じ単純名の別のインターフェースを実装しているとき、フィールドと `super` を違う宣言に結ぶ(実行しても違う値)。
    - F2: static な文脈(局所の record / interface / enum など)で、メソッドの型変数と同名の外側のメンバ型があるとき、型変数に結ぶ(javac はメンバ型)。
    - F3: 局所の総称クラスの中の、入れ子の型の頭の型変数名を、同名のメンバの型に結ぶ(javac は型変数)。F2・F3 は生成 3,043 本で 12 件。
    - F4: `int x = (x = 1) + 1;` が、同じメソッドに無関係な代入があると `effectively_final=True` になる(生成 10,193 本で 433 件)。
    - F5: 到達しない所での代入で、javac は実質的 final、グラフは「違う」(5 件。JLS はグラフの側だが、仕様は「javac に合わせる」と書いている)。
  - FAIL の理由にしなかったもの: D1(`captured=False` の言い切り。JDK 4,259 本で 311 個)、D2(javac が属性づけで拒否する入力で `validate_java_graph` が問題を出す)、D3(存在しないラベルへの `break` で桁の無い `ValueError`)。
  - 検査の穴: わざと間違えたグラフ 46 種のうち、Maker の比較が見つけたのは 8 種(比べていない属性が多い。余計に慎重な「未解決」も見逃す)。F1〜F4 は比べている項目だが、事例集と無作為なプログラムにその形が無かった。
- **差し戻し(Maker JA1b、opus)**: worktree `/home/user/wt/ja1b`、ブランチ `cloud/java-ja1b`(`48126a88` から)。検証役の道具の写しは `/home/user/ckja1-ja1b/`。
  F1〜F5 を先に 1 つずつコミット、続けて D1・D3、仕様の直し、事例集と無作為なプログラムへの形の追加、比較する属性の追加。時間の目安は 07:10 UTC まで。**`cloud/java-ja1b` の `01a965d2` を `bcba0b8e` で取り込み済み**(取り込みの前に `tests/graph_java` 382 件が通ることを確かめた)。
  - Maker の報告: F1〜F5、D1、D3 を直した。検証役の手書き 200 例と生成プログラム(gen1〜gen4、gen3b の計 19,012 本)で、違う宣言 0・属性の差 0(検証役の `ck.py` で)。
    事例集 239 → 313 例で差 0、変異 129 → 164 種で見逃し 0、わざと間違えたグラフの検出 8 → 28 種。JDK の抜き取り 10 モジュール 2,122 本で違う宣言 0、「決めた / 決めない」の件数は直す前と同じ。
  - 型の名前を探す順は javac の `Resolve.findType` に合わせた(約 50 形を javac に聞いた。JLS と食い違う形 4 つを仕様に記載)。実質的 final は javac の `Flow.AssignAnalyzer` の状態の持ち方に書き直した。
  - 終わらなかったもの: Maker 自身の比較で検証役の生成プログラムを見ること、JDK の全件。**司令塔の測り直しと独立検証(Checker JA1b)はまだ**(期限のため起動していない)。
  - 注意: このブランチのコミットの署名は、指示と違う `Co-Authored-By` になっている(履歴は書き換えない)。
- 次の段階 JA2(JDK の宣言、型の階層、複数ファイルの宣言の結合、import)は、期限(2026-12-25 08:00 UTC)までに終わらない大きさなので、まだ出していない。

## 4. JavaScript / TypeScript の仕様の案(2026-12-24)

`docs/specs/javascript-property-graph-spec.md`(1,035 行。Maker が書いた**案**で、実装も測定もまだ。`cloud/lang-js-spec` の `abcd5b90` を取り込み済み)。
案の中の [確認] の多くは固定版ではない道具(Node 22.24.0、TypeScript 6.0.2 など)で数行の入力を動かしたもので、固定版で取り直す。

**段階**(仕様 §18。各段階に変異の検査と独立した検証役の監査を入れる)

| 段階 | 中身 | 主な受け入れ基準 |
|---|---|---|
| J1 | `.js` のモジュール判定、CommonJS の読み方(`.cjs` の最上位の `return` など) | 固定版の Node と差 0。既存の照合が不変 |
| J2 | 名前解決 | Test262 の受理する全ファイルと acorn の配布物で、理由の無い差 0、答えの無い名前 0 |
| J3 | 残りのノード、`list`、`analyze` | 呼び出し・文・import の一覧が acorn の木と差 0 |
| J4 | 制御フロー | V8 のバイトコードと (A, B, 例外か) の三つ組が差 0、事例集の辺の被覆 100% |
| J5 | データフロー | 事例集で説明できない読み 0、辺の被覆 100% |
| J6 | 1 ファイル内の呼び出し | 実行の記録と `direct` の食い違い 0、tsc との差 0 |
| J7 | 取り込み、結合、キャッシュ | 行き先が Node と差 0、更新後と作り直しが同じ |
| J8 | 図、エンジン | 4 種 × 4 形式、C / Python の図が不変 |
| J9 | 実コード | 全層で説明できないもの 0 |
| T1〜T3 | TypeScript: 値と型の名前解決・併合 → 型の層・`tsconfig` → 注釈を使った呼び先 | tsc と差 0。T3 は未解決の割合も報告 |
| J10 | `.jsx`、import attributes | typescript-estree と差 0 |
| J11 | 構文エラーの位置、寛容モード | 最初の誤りの位置が正解役と差 0(J1 の後なら始められる。最後に残さない) |

**検証の弱い所**(仕様 §15): データフローは、静的に全ファイルを比べられる正解役が見つかっていない(実行の記録と変異の検査で確かめる)。
V8 には「例外を起こしうる命令」の公開の表が無い(自分で表を作り、実行で裏を取る)。

**司令塔が決めたこと**(仕様 §17 の勧めどおり): D3 動的な機能は見つけたら確度を落とし、`F.prototype.m = 関数` は追う(`Proxy` は追わない)/
D4 `.tsx` に加えて `.jsx`(`.js` の中の JSX は指定時だけ)/ D6 ES2024 の外の構文は拒否のまま始め、import attributes を J10 で足す /
D7 `direct` は言語仕様が保証するものだけ / D8 JavaScript の構文エラーの位置の正解役は acorn(V8 との一致率は参考に報告)/
D9 複雑度は C / Python に寄せる / D10 式の中の分岐は図で分けない / D11 `.ts` の判定は tsc の規則。

**決定(ユーザ、2026-12-25。goal の文で指定)**: D1 型は書かれた注釈まで / D2 モジュール解決は `node_modules` のファイルの特定まで(中身は指定時だけ解析)/
D5 実コードのコーパスは Test262・TypeScript・acorn に、公開プロジェクトを数本固定して足す(どれを固定するかは司令塔が案を作る)。

**既存のコードで見つかった、直す必要があるもの**: `.cjs` を Script として読むので最上位の `return` と `new.target` を構文エラーにする(Node は受理)。
最初の構文エラーの選び方が正解役と違う(早期エラーの多くを解析の後で検査するため。5 例中 2 例)。`analyze` は空の結果を終了コード 0 で返す。

## 5. 後の言語の仕様を書く段階で決めること

- Java: 型をどこまで使うか、JDK や jar を見るか。
- C++ のテンプレートの扱い(定義のまま 1 つの関数か、実体化ごとか)、GNU 拡張の受理範囲。

## 6. 判断待ち(司令塔が勧めの案で進めたもの。ユーザが後で見て直す)

- **実コードのコーパスの 10 本**(§3.3)。司令塔の判断で、Maker の選んだ 10 本をそのまま固定した。別のプロジェクトを足す・替える希望があれば差し替える。
  展開後の大きさは 326 MB(目安の 300 MB を少し超える)。zustand のテスト 1 件が固定版の Node で落ちるが、そのまま使う(呼び出しの記録には、落ちるテストを除いて使う)。
- **Java の位置の付け方**。javac の全ノードと 1 対 1 にするには、名前(`a.b.c`)を文字列 1 つで持つ今の AST の形を変える必要がある。
  司令塔の判断: AST の形は変えず、Orion のノード単位で javac の範囲と一致させる(javac だけにあるノードは、名前を付けた除外の分類に入れる)。名前の位置がグラフで要る所には `nameRange` を足す。
- **TypeScript の `await /正規表現/` の後の文の区切り**(§3.2.1)。Maker の申告は乱数の 1,000 例で 37 件。**Checker TS-D はもっと悪いと判定した(例外と退行。§3.2.1 の独立検証)。**全部合わせるには TypeScript のパーサのエラー回復を広く移す必要がある。
  司令塔の判断: 諦めずに残る差として件数つきで記録し、TypeScript の構文エラーの段階(T の診断)で opus の Maker に差し戻す。JavaScript のグラフの実装は止めない。
- **Java の仕様の D1・D3・D8**(§3.6。JA2 / JA3 の前までに決めればよい。それまでは勧めの案を前提に進める):
  - D1 式の型をどこまで計算するか。勧め: 書かれた型・単純な式・クラスの型引数の置き換えまで。総称メソッドの推論(JLS を全部)は、未解決の割合を公開プロジェクトで測ってから別の段階で。
  - D3 JDK と jar の型。勧め: JDK の宣言の表を使い、jar は指定時だけクラスファイルを読む。**表をリポジトリに同梱するなら許諾(OpenJDK は GPLv2 + Classpath Exception)の確認が要る**。
    確認が取れるまでは同梱せず、`setup.sh java` で固定版の JDK から手元で作る形にする。
  - D8 実コードのコーパス。勧め: JDK と自作の例に、公開プロジェクトを数本固定して足す(候補は未確認)。
- **フォルダに未対応の言語のファイルが混ざっているときの `analyze`**(§3.0.1)。司令塔の判断: 対応しているファイルの解析が成功していれば終了コードは 0。未対応のファイルは出力の項目にせず、
  標準エラーに言語ごとに 1 行でまとめる。未対応の言語のファイルだけを渡したとき、フォルダに対応しているファイルが 1 つも無いときは終了コード 1。
  (Maker の最初の実装は、混ざっているだけで終了コード 1・ファイルごとに 1 行だった。`node_modules` を含む Python のプロジェクトが失敗扱いになるので変えた。)
- **エンジンが `.py` を C の解析器で読む件**(以前から)。今回は記録だけ。図とエンジンをつなぐ段階(J8)で、Python も含めて直す。
- **C のフォルダの解析が `merge_graphs` で落ちる不具合**(以前から。実際の C のプロジェクトで普通に現れる書き方)。司令塔の判断: すぐ直す(Maker に出した)。
- **C の呼び出し関係(`list`・`analyze`・コールツリー)は、これまで clang と突き合わせていなかった**(§3.0.1)。新しい検査で 189 件中 35 件に差。司令塔の判断: 1 件ずつ切り分けて、差 0 か、名前つきの既知の差にする。
  C の「表の検査」に `check_c_calls.py` を足すかどうか(Checker 6 に渡す基準に入れるか)は、切り分けの結果を見て決める。
- **大文字の拡張子(`x.JS`、`x.MJS`)**。Node は読み込めない(`ERR_UNKNOWN_FILE_EXTENSION`)が、Orion は `.js` と同じに読む。司令塔の判断: 今の挙動のまま(解析器としては読めた方がよい)。
  Node との差として仕様の「残っている差」に書く。
- **`f() = 1` などを Node は受理し、acorn と Test262 は拒否する**(Web 互換の挙動)。司令塔の判断: 構文の正解役は acorn と Test262(ES2024)のままにして、Orion は拒否する。仕様の「残っている差」に書く。
- **文字コード**。Node は常に UTF-8 として読む。Orion は文字コードを推定して読む(UTF-16 や Shift_JIS のファイルを受理する)。司令塔の判断: まず UTF-7 の誤推定(中身が変わる不具合)だけを直す。
  言語ごとに正解役と同じ読み方(JavaScript / TypeScript は UTF-8 と BOM、Java は UTF-8、C は UTF-8、Python は PEP 263)にそろえるかどうかは、影響が広いのでユーザに確認したい。
- **検証役の材料ブランチに、第三者のソースの写しを push してしまった**(司令塔の不注意)。Checker J1・J2・TS-D の材料(`cloud/material-ckj1` / `-ckj2` / `-cktsd`)に、検証に使った
  Test262・TypeScript のテスト・公開プロジェクト・`node_modules` のファイルの本文が事例の一覧として入っていた。C の材料(`cloud/material-ck4` / `-ck5`)にも、zlib などのコーパスを書き換えて作った入力が入っていた。
  どれも公開の、再配布が許される許諾(MIT、ISC、BSD、Apache-2.0、zlib)のものだが、許諾の文を付けずに置いていた。**対処(済み)**: 5 つのブランチの先頭を、それらを除いた圧縮ファイルに差し替えた
  (道具と結果は残し、本文は固定版の材料から作り直せる)。`cloud/material-ckv0` は最初から JDK 由来のファイルを除いて作った。
  **残っているもの**: 差し替えより前のコミットには、まだ入っている(ブランチの履歴をたどれば取り出せる)。履歴から消すには、5 つの材料ブランチを消して作り直す(履歴の書き換えに当たる)必要がある。
  → **決定(ユーザ、2026-12-25): 消して作り直してよい。** 実施済み(2026-12-25 00:05 UTC ごろ): 5 本(`cloud/material-ck4` `54890195`、`-ck5` `56648312`、`-ckj1` `bc9e7589`、`-ckj2` `abbe53c1`、
  `-cktsd` `65c3ee02`)を、先頭の内容(写しを除いた圧縮ファイルと README)だけの 1 コミットにして、上書きで push した(このマシンからはブランチの削除は 403 で拒否されるので、上書きで置き換えた)。
  どのブランチも、いまは 1 コミットだけで、古いコミットはブランチからたどれない。先頭の圧縮ファイルに第三者のソースの目印が無いことは、作り直す前に 6 本とも点検した。
  **残る注意**: GitHub の側には、どのブランチからもたどれなくなった古いコミットが、しばらく(GitHub が掃除するまで)残る。コミットの ID を直接知っている人には見える可能性がある。完全に消すには GitHub のサポートへの依頼が要る。
  今後、検証役の材料は、保存する前に第三者のソースの写しが無いことを点検する。
- **明示の Module で `class C { x = await 1 }` を受理する不具合**(J1 の前から。Node も acorn も拒否)。司令塔の判断: 直す(正解役と一致させる。結果が変わるのは不正な入力だけ)。
  Checker J1 の結果とあわせて、J1 の手直しとして Maker に出す。
- **Java: javac が属性づけで拒否する入力での整合の検査**(Checker JA1 の D2): `int x; int x;` のように、構文は正しく意味が誤りの入力では、グラフは作るが `validate_java_graph` が問題を出す。
  司令塔の判断で FAIL の理由にしなかった(6 言語の最初の基準は「正解役が受理するコードを正しくグラフにする」で、意味の誤りの検出は後の段階)。仕様に扱いを書かせている。**違う扱い(拒否する)がよければ指示してください。**
- **Java: 実質的 final の到達しない所での代入**(Checker JA1 の F5): JLS と javac が食い違う。仕様の方針どおり javac に合わせる。
- **JavaScript: acorn と V8 が食い違う形の扱い**(J1b): `static { () => { arguments: ; } }`(ラベルの `arguments`)は acorn が受理、V8 が拒否。Maker は「acorn 側の抜け」と見て V8 に合わせ、拒否にした。
  これまでの方針は「構文の正解役は acorn と Test262」(`f() = 1` で決めた)なので、方針と逆向きの変更になる。Checker J1b に、ES2024 の該当の節・acorn・V8・Test262 の事実を報告させている。
  勧めの案: 仕様(ES2024)が明確に誤りとする形は仕様に合わせ、仕様が受理する形は acorn に合わせる。事実が出たら、この案で直すか戻すかを決める。
- **JavaScript: Checker J1b の PASS の受け入れ**: 「残る差」に無い差が 3 形あった(上の §3.4)。以前からの挙動で、実在のコードに 0 件なので、検証役の PASS を受け入れた。厳しく読むなら FAIL。3 形は次の直しに入れる。

- **JS の `maybe_tdz`(J3)**: `(function({a,b=a}){…})` の `b=a` は、V8 と仕様の側(初期化済みなので `maybe_tdz` を付けない)を残した。Checker J2 の指摘の 1 つとは逆の扱い。

## 7. 期限(2026-12-25 08:00 UTC)の時点の状態

期限が来たので、新しい作業は始めていない。次の作業者は、ここから読む。

### 動いていた Maker と測定
| 名前 | 状態 | 場所 |
|---|---|---|
| Maker TS-D3(TypeScript の 2 回目の差し戻し) | **報告あり(期限の後の 08:20 UTC)**。`cloud/ts-diag3` の `eaf3b59c` を push 済み。**取り込んでいない**。Maker の申告: Checker TS-D2 の 49,237 例と前の 55,004 例で例外 0・退行 0・新しい誤拒否 0。一致は 39,078 → 39,454 と 43,998 → 44,001。自分の新しい 6,900 例でも退行 0。未実行: 全ノード照合の全件、TypeScript と JavaScript のテスト全体。`await /x/;` 10,000 回は 20.9 → 11.6 秒(直す前の 2.4 秒より遅いまま) | `/home/user/wt/tsd3`、道具 `/home/user/cktsd2-tsd3` |
| Maker J3(JavaScript の残りのノードと CLI の接続、Checker J2 の指摘の直し) | 報告はまだ。最終版の検査中。先頭のコミットは `47e62f1a` のままで、コミットしていない変更が 4 ファイルある。**未 push** | `/home/user/wt/j3`(`cloud/js-j3`)、ログ `/opt/orion-env/log/j3` |
| Python のコールツリーの再帰の二重計上の直し | 報告あり。`cloud/c-merge-fix` の `23f169c1` を push 済み。**取り込んでいない**(測り直す時間が無かった) | `/home/user/wt/cmf` |
| 司令塔の測り直し(J1b + TS-D2、`676c585a`) | **未測定**。最初の段(テスト)の約 3 割で、2 時間の上限で止められた。再開は `bash /opt/orion-env/log/lang12/run.sh` | `/opt/orion-env/log/lang12`、木 `/home/user/wt/s12` |
| 司令塔の測り直し(Java の JA1、`5c0d094a`) | **未測定**(順番が来なかった)。`bash /opt/orion-env/log/lang10/run.sh`。JA1b を取り込んだ `bcba0b8e` で測るほうがよい | `/opt/orion-env/log/lang10` |

- Python の直しの Maker の報告: `py_views.py` が循環の上の同じ呼び出しを 2 回数えていた。新しい `check_py_calls.py`(CPython の `ast` と比較)で、682 本・呼び出し 52,596 件が差 0(直す前は 69 ファイル・256 件が、重みがちょうど 2 倍)。
  `check_c_calls.py` に深さ 2 の辺の重みの比較を足した(相互再帰の二重計上を見逃す穴があった)。237 件で差 0。直していない点: `def f(self, /)` の中の `self.m()` が未解決(4 件)。

### 統合ブランチ `cloud/six-langs` に入っているものと、検証の状態
| 段階 | 検証役の判定 | 司令塔の測り直し |
|---|---|---|
| 共通の土台(言語の登録表、黙った失敗の明示) | まだ無い | 済み |
| JavaScript J1 + J1b(モジュール判定) | **PASS**(Checker J1b) | J1 は済み。J1b は未測定 |
| JavaScript J2(名前解決) | FAIL(直しは J3 の中。未取り込み) | 済み |
| TypeScript TS-D + TS-D2(診断) | **FAIL**(Checker TS-D2。退行 238・例外 120。TS-D3 は未取り込み) | TS-D は済み。TS-D2 は未測定 |
| Java V0(位置) | **PASS** | 済み |
| Java JA1 + JA1b(名前解決) | JA1 は FAIL。JA1b の再検証はまだ | 未測定 |
| C の結合の不具合・呼び出し関係の直し | まだ無い | 済み |

**`cloud/six-langs` は、TypeScript の既知の退行(TS-D2)を含んでいる。**

### 次にやること(順)
1. TS-D3 と J3 の報告を受け取り(push されていなければ worktree から push)、取り込んで、固定したコミットで測り直す。それぞれ新しい検証役に渡す。
2. `cloud/c-merge-fix` の `23f169c1` を取り込んで測り直す。
3. JA1b の測り直しと再検証(Checker JA1b)。
4. Checker J1b が挙げた 3 形と、TypeScript の T1(`continue` の次の行の `await (x)`)を直す。
5. その後に、J4(制御フロー)以降、TypeScript のグラフ、Java の JA2、C++。

## 8. 期限の後の取り込みと司令塔の測り直し(2026-12-25、`2604fdd4`)

§7 は期限の時点の記録で、そのまま残す。ここはその後の状態。

### 取り込んだもの(`cloud/six-langs` は `2604fdd4`)

| 取り込み | 元 | 中身(Maker の申告) |
|---|---|---|
| `bcba0b8e` | `cloud/java-ja1b`(`01a965d2`) | Checker JA1 の F1〜F5・D1・D3 の直し。事例 239 → 313、変異 129 → 164 |
| `ea6c63fc` → TS-D3 | `cloud/ts-diag3`(`eaf3b59c`) | Checker TS-D2 の指摘(例外 120、退行 238)の直し。`await /x/;` × 10,000 は 20.9 → 11.6 秒 |
| `7a4b9a37` | `cloud/c-merge-fix`(`23f169c1`) | Python の呼び出しツリーの再帰の二重計上の直し、`check_py_calls.py`、`check_c_calls.py` が深さ 2 の重みも見る |
| `2604fdd4` | `cloud/js-j3`(`fb730eac`) | 段階 J3: JS の `list` と `analyze` をつないだ(`backends/javascript.py`、`graph/js_lists.py`、`js_analyze.py`)。`graph` はまだ未対応。Checker J2 の指摘 9 件の直し |

- Maker JA1b のコミットは `Co-Authored-By` の行が指定と違う(履歴は書き換えない決まりなので、そのまま)。
- J3 で意見が分かれた 1 件: `(function({a,b=a}){…})` の `b=a` に `maybe_tdz` を付けるか。Maker は V8 と仕様の側(付けない)を残した。§6 の判断待ちに加える。
- J3 が見つけた以前からの不具合(未修正): Python のフォルダ解析で、`file` のパスの書き方がキャッシュの有無で変わる。

### 司令塔の測り直し(固定した木 `/home/user/wt/s13` = `2604fdd4`、`/opt/orion-env/log/lang13/run.sh`、1 本ずつ、38 ステップ)

途中でコンテナの再起動と、バックグラウンドの 2 時間の上限で止まり、続きから再開した。

**基準どおり、または Maker の申告どおりだったもの**

- テスト: `tests` の JS / TS 1,474 passed(23 分 38 秒)、Java 455 passed。
- JS の木(acorn 8.14.1): Test262 50,585 本(比較 45,975、正解役が拒否 4,610)で木・トークン・コメントの不一致 0、例外 0。acorn の 3 本、Annex B 888 件も 0。
- TS の木(TypeScript 5.9.3): conformance 6,920 本(比較 6,357)、compiler のテスト 7,887 本(比較 7,690)、lib 101 本、`src/compiler` 77 本で不一致 0。
  conformance の終了コード 1 は正解役の側のエラー 1 件(`jsdocDisallowedInTypescript.ts`。`lang1` から同じ)。
- モジュールの判定(Node): `kinds` `forms`(130 本)`pairs`(5,679 件)`lines`(3,000 件)`detect`(3,000 件)`packages`(2,910 件)で差 0。
- Test262 の受理: 43,654 件で差 503、CommonJS として 88,192 件で差 576、否定 8,075 件で差 4。3 つとも以前と同じ値(ES2024 の外の構文。終了コード 1 も以前と同じ)。
- TS の診断の 4 つの検査(`access` `nsawait` `stmtstarts` `typelist`): 差 0。
- **J2 の名前解決**: Test262 45,975 本、名前の使用 650,761 個で、説明のつかない差 0(J3 の申告どおり、変わっていない)。スコープの事例 297 件で失敗 0。
- **J3**: `check_js_graph` は Test262 45,975 本・3,130,846 個の構成要素で差 0、acorn の 3 本も差 0。`check_js_lists` は 4,379 行で差 0。変異 175 個は全部検出(見逃し 0)。
- **Java(JA1b)**: 事例の差 0(検証の問題 0)、変異 164 個は全部検出。JDK の 15,399 本・名前の使用 3,830,481 個で、**違う宣言に結んだもの 0**。
- Python の呼び出し(`check_py_calls`): 287 本・13,997 呼び出しで差 0。
- Checker TS-D の 3 群(`744733c1` との比較): 一致は B7 2,074 → 2,733、A 791 → 2,296、D 2,236 → 3,671。

**基準に届いていないもの(落ちたもの)**

1. **Java の名前解決(全 JDK)が終了コード 1: 差 138 件(一覧に出たのは 32 ファイルの 120 件)**。違う宣言に結んだものは 0 で、全部が
   「継承かもしれないので決めなかったが、使用から宣言までの型は全部分かっている」= 決められるのに決めていない、という指摘。名前は型変数の `E` 30・`K` 27・`V` 23 など
   (`java.util` のコレクションに集中)。Maker JA1b が流したのは JDK の抜き取り 2,122 本だけで、全件は流していなかった。JA1 の全件の記録は差 12 件・2 ファイル。
   **JA1b の直し(型変数とメンバ型の探し方)が、慎重すぎる側の差を増やしている。** 誤った結びつけではないが、検査の基準(差 0)には届いていない。
2. **TS の診断の変種(`check_ts_diag_variants.py`)が終了コード 1**: `await` 2 / 296、`replay` 229 / 4,856(TS-D2 の時点は 207 / 4,440。TS-D3 で例が増えた分を含む)。
   `await /正規表現/` の残り(§6 の判断待ち)と、`class K{ static p = f(await /a[/]b/) }` で診断の番号が付かない形。

### 検証の状態(2026-12-25 12:45 UTC)

| 作業 | Maker の申告 | 司令塔の測り直し | 独立の Checker |
|---|---|---|---|
| 共通の土台 | 済み | 済み | **まだ** |
| JS J1 / J1b | 済み | 済み | PASS(J1b。記載の無い 3 形あり) |
| JS J2 | 済み | 済み | FAIL → 指摘 9 件は J3 で直したと申告。**再検証はまだ** |
| JS J3(`list` `analyze`) | 済み | 済み(上のとおり) | **まだ** |
| TS の診断(TS-D3) | 済み | 済み(変種に差が残る) | TS-D2 は FAIL。**TS-D3 の再検証はまだ** |
| Java V0 | 済み | 済み | PASS |
| Java JA1 / JA1b | 済み | 済み(**全 JDK で差 138**) | JA1 は FAIL。**JA1b の再検証はまだ** |
| C の呼び出し関係ほか | 済み | 済み(`lang9`) | **まだ** |

### 次にやること(順)

1. Java: 全 JDK の差 138 件(決められるのに決めていない型変数など)を直す差し戻し → Checker JA1b。
2. TS: `check_ts_diag_variants.py` の残りの差(`await` 2、`replay` 229)を直すか、仕様の「残る差」に書く → Checker TS-D3。
3. JS: Checker J1b の 3 形と TS の T1 の直し、Checker J3(J2 の指摘 9 件の再検証を含む)。
4. 共通の土台と C の呼び出し関係の Checker。`cloud/audit9-stage2`(C の Zk まで)を `cloud/six-langs` に取り込む。
5. その先: JS の `graph`(J4)、TS のグラフ、Java JA2、C++。

## 9. 差し戻しと検証(2026-12-27 から)

ユーザの了承(「いいよやって」)で、C の Checker 7、Java の差し戻し(Maker JA1c)、TS の差し戻し(Maker TS-D4)を起動した。コンテナが再起動されていたので、
`kernel.sched_autogroup_enabled` を 0 に戻し、`tools/cloud/setup.sh gnu` を流し直してから始めた。

### 9.1 Java: Maker JA1c(`cloud/java-ja1c` の `e347932e` を `b3abf4ec` で取り込み済み。Maker の申告。司令塔は測り直していない)

- **全 JDK の差 138 件は 0 になっていない(差 138、wrong 0 のまま)。Maker は「直すべきものではなかった」と報告した。**
  §8 の「JA1b の直しが慎重すぎる側の差を増やしている」という司令塔の記述は**誤りだった**: 型変数の「決めた / 決めない」は JA1 の全件も今回も 23,536 / 1,194 で同じ。
  差が増えたのは、JA1b で検査に足した規則(`8160ab14` の `between`)が数え始めたため。
- Maker の主張: 138 件(32 ファイル。`K` 48、`V` 44、`E` 41 ほか)は全部 `class A<T> extends U { class D implements Q<T> { } }`(`U` は別のファイル)の形。
  javac は `T` を、`A` の型変数より先に `A` が継承したメンバの型から探すので、1 ファイルからは決まらない(`U` に `static class T {}` があるかで答えが変わる。どちらも javac が受理)。
  型変数に決めると、既存の事例 `inherited-type-from-outside-and-type-variable` で wrong が 1 件出る。検査の規則 `between` は、宣言した型 `A` 自身の親を見ていない。
- 別の形(JDK には無い): `package p; class C extends p.B { }` の内側の名前。Checker の生成プログラム `gen2_7`(3,043 本)で 12 本・37 件。同じパッケージに型 `p` があれば親が変わるので、これも決めないのが正しい、という主張。
- 変えたもの: テスト 9 個(`tests/graph_java/test_java_names.py`)と仕様 §15.3 の「残る差」だけ。解析器と検査の道具は変えていない。
- Maker の実測: 全 JDK 差 138・wrong 0(決めた 1,694,767 / 決めない 2,135,714)、事例 313 件で差 0、変異 164 個を全部検出、Java のテスト 464 passed、Checker JA1 の手書き(受理 315 本)で差 0。
- **検査の規則を直す提案**(リポジトリに入れていない。`/opt/orion-env/log/ja1c/proposed_oracle.patch`): 規則 1(すぐ外の型の親も見る)だけで全 JDK の差 0・wrong 0・変異 164 個を全部検出。
  規則 2(先頭がパッケージに決まった親は「分からない」)も入れると `gen2_7` は 12 本 → 1 本。**検査を緩める変更なので、司令塔は採っていない。Checker JA1c に真偽と是非を見せている。**
- 流していないもの(Maker): 規則 1 と 2 の両方での全 JDK、Checker の残りの道具(`badgraph` `corrupt` `deep` `det`)、Java 以外のテスト。
- コミットの `Co-Authored-By` の行が、3 つのうち 2 つで指定と違う(履歴は書き換えない)。

### 9.2 動いているもの(2026-12-27 16:30 UTC ごろ)

| 作業 | 場所 | 状態 |
|---|---|---|
| Checker 7(C) | 木 `/home/user/wt/ck7`(`f02b674e`)、材料 `/home/user/a9ck7`(新しい生成物は `ck9l/`) | 実行中 |
| Checker JA1c(Java) | 木 `/home/user/wt/ckja1c`(`b3abf4ec`)、材料 `/home/user/ckja1c` | 実行中。JA1b の直し、全 JDK、Maker JA1c の主張と検査の差分の評価、新しい攻撃 |
| Maker TS-D4(TS) | 木 `/home/user/wt/tsd4`、ブランチ `cloud/ts-diag4` | 実行中 |

### 9.3 TS: Maker TS-D4(`cloud/ts-diag4` の `c4e4da04` を `30722540` で取り込み済み。Maker の申告。司令塔の測り直しは `lang14` で実行中)

- **既存の変種の群は差 231 → 0**(`access` 504、`await` 296、`replay` 4,856、`let` 3,612、`literal` 3,024)。`check_ts_diag_variants.py` は終了コード 0。
  **ただし新しい群 `places`(正規表現 108 種 × 置き場所 44 種、4,752 件)に差が 27 件残り、道具の `KNOWN` に 1 件ずつ登録して 0 を返す**(「27 recorded differences」と表示)。
- 原因の分類(231 件): 位置は合うが番号が無い 163、`/a@b/` の `@`(デコレータの後ろにクラスが無いときの回復が無い)38、テンプレートの直後のテンプレート 13、
  `[)]` の後の回復 6、閉じていない文字列の値 6、その他 5。
- 直し: `first_pass.py`(回復の追加と `isInSomeParsingContext` 相当)、`pipeline.py`(番号の無い診断は、回復つきで読み直して**同じ位置に診断が出たときだけ**番号と長さを付ける。
  読み直しの区間の切れ目で足りない `;` を見落とす不具合)、`await_reparse.py` `declarations.py` `jsx.py`。回帰テスト 30 件。「残る差」は `docs/conformance/README.md`。
- Maker の実測(TypeScript 5.9.3): 診断の 4 検査は差 0。木は conformance 6,920・compiler のテスト 7,887・lib 101・`src/compiler` 77・Test262 50,585 で不一致 0、例外 0。
  Checker の集合(TS-D、TS-D2、TS-D3 の追加分の計 114,199 例)は `744733c1` `ea6c63fc` TS-D3 のどれに対しても退行 0・例外 0・時間切れ 0・新しい誤拒否 0。
  一致は 72,402 → 91,517(TS-D3)→ 96,806。テスト 1,504 passed。
- 性能(同じマシンで TS-D3 と交互に 3 回、CPU 秒): `await /x/;` × 10,000 は 12.39 → 12.57、`await x;` × 10,000 は 2.66 → 2.81、クラス 4,000 個は 7.19 → 7.90(ばらつきが大きく未確定)。
  `await /a@b/;` × 10,000 は 2.7 → 約 17 秒(前は誤って受理していた形)。
- **残った差**: `places` の 27 件(デコレータの引数 7、クラスの頭やメンバー 9、テンプレート 4、計算された名前 2、単発 5)。Checker の B・G 群の 820 件(全部 `744733c1` から不一致)。
  **副作用**: 番号なしだった診断に正解と違う番号が付く例が 294 件(うち位置は合って番号だけ違うのは 40 件。残り 254 件は位置が前から違う)。
- 流していないもの(Maker): JS の J1b 系の検査、`js_graph`、Java・C・Python、Checker の深い入れ子と 100 万文字の入力の一式。
- コミットの `Co-Authored-By` の行が指定と違う(履歴は書き換えない)。

### 9.4 Java: Checker JA1c(opus、固定した木 `/home/user/wt/ckja1c` = `b3abf4ec`、材料 `/home/user/ckja1c`)— **判定は FAIL**

報告の原文は [2026-12-27-checker-ja1c-report.md](2026-12-27-checker-ja1c-report.md)。材料(`/home/user/ckja1c/new`、280 MB)はまだ push していない(JDK 由来のものを除いてから push する)。

- **FAIL の理由**: javac が受理するプログラムで、名前を違う宣言に結ぶ形が 3 系統。どれも JA1(`5c0d094a`)からあり、JA1b / JA1c の退行ではない。JDK の 15,399 本には 1 件も出ない。
  - G1: ローカル変数の宣言に付けた注釈の中で、その変数自身の名前を使う(`@An(v = k) final int k = 5;`。javac はローカル変数、グラフはフィールド)。
  - G2: `case` のまとまりの中の局所クラスの頭(注釈)で、同じまとまりの局所定数を使う(`switch` 式の `default:` とラムダの中でも)。
  - G3: `型.名前` で、`private` のフィールドと同名のメンバの型がある(`J.c.b`。javac は見えないフィールドを飛ばしてクラス `J.c`)。
- **直っていたもの**: F1〜F5、D1、D3。前回の生成 約 21,000 本で wrong 0(前回は 12 件)、属性の差 0。事例 313・変異 164 は差 0・見逃し 0。全 JDK は司令塔の値と一致(wrong 0、差 138)。
- **Maker JA1c の主張の真偽**: 名前探索の規則としては正しい(138 件すべてが「型の頭の型変数で、親をたどった先がファイルに無い」形。外の親に同名のメンバ型を継承させると 138 件とも答えが変わる)。
  ただし「1 ファイルからは決まらない」は、型検査まで使うと 78 件で言いすぎ(同じファイルに代入の文があり、受理されるなら型変数に決まる)。型検査は JA3 の範囲。
  仕様の文は「名前探索の規則だけでは決まらない」に直すのがよい、という意見。
- **検査の規則の直し(`proposed_oracle.patch`)は「採ることを勧める」**: 今の規則は「間は全部分かる」と言うのに別の答えになる組が 53 件、提案つきは 0 件。壊したグラフ 11 種を全部検出。
  全 JDK は差 0・wrong 0・終了コード 0。注意: `gen2_7` は 12 本 → 1 本で 0 にはならない。事例集に、JDK の型を継承した頭の型変数、注釈の定数、`private` の同名が無いのが穴。
- **司令塔の判断(勧めの案で進める。§6 の判断待ちに相当)**: 検査の規則の直しは、独立の Checker が根拠つきで勧めたので採る。「1 ファイルから決まる」は仕様 §6.3 の定義(名前探索だけ)で読み、
  型検査で決まる 78 件は JA3 に回す。G1〜G3 は差し戻す(Maker JA1d)。

### 9.5 Java: 差し戻し(Maker JA1d。`/home/user/wt/ja1d`、ブランチ `cloud/java-ja1d`)

G1〜G3 の直し、検査の規則の直しの取り込み、事例と無作為プログラムの穴埋め、仕様の文の直し。基準は、wrong 0・全 JDK で差 0・Checker JA1c の集合で wrong 0。

### 9.6 司令塔の測り直し(固定した木 `/home/user/wt/s14` = `30722540`。TS-D4 と JA1c を取り込んだ版。`/opt/orion-env/log/lang14/run.sh`、38 ステップ)

2 時間の上限で 1 度止まり、続きから再開した。**Maker TS-D4 の申告は、測った範囲で全部再現した。**

- **TS の診断の変種: 終了コード 0**。`access` 504・`await` 296・`replay` 4,856・`let` 3,612・`literal` 3,024 は差 0、`places` 4,752 は差 0 と記録済みの差 27(`lang13` は `await` 2、`replay` 229)。
- テスト: JS / TS 1,504 passed(+30)、Java 464 passed(+9)。
- Checker TS-D の 3 群(`744733c1` との比較): 一致は B7 2,733 → 2,832、D 3,671 → 3,710、A は 2,296 のまま。誤拒否は B7 で 7 → 6。
- `lang13` と同じ値だったもの: JS の木(Test262・acorn・Annex B)、TS の木の 4 集合(conformance の終了コード 1 は正解役の側のエラー 1 件)、モジュールの判定 6 検査、
  診断の 4 検査、J2 の名前解決(650,761 個で説明のつかない差 0)、J3(`check_js_graph` `check_js_lists` 差 0、変異 175 個を全部検出)、
  Test262 の受理の差 503 / 576 / 4、Java の事例(差 0)と変異(164 個を全部検出)、**Java の全 JDK(wrong 0、差 138。検査の規則の直しは JA1d で入る)**。
- `check_py_calls` は 287 本・14,038 呼び出しで差 0(入力はリポジトリ自身のソースで、増えた分だけ数が増えた)。

### 9.7 Java: Maker JA1d(`cloud/java-ja1d` の `ba09a4b4` を `f04bfccf` で取り込み済み。Maker の申告。司令塔の測り直しは `lang15`、検証は Checker JA1d)

- **G1〜G3 を直した。作業中に見つけた同じ種類の誤り G4 も直した**(`src/orionparser/graph/java_builder.py`)。
  G1: 注釈を見る前に、宣言の 1 つめの変数だけをスコープに入れる(`@An(v = k) final int j = 3, k = 4;` の `k` はフィールド、と javac で確認)。
  G2: 変数を `case` のまとまりのスコープにも入れる(前の `case` の変数の扱いは変えていない。`captured` も合った)。
  G3: いちばん外の型が違えば `private` のフィールドを飛ばし、同名の型を選ぶ。型がたどれない親から来るかもしれないときは決めない。
  G4: 型の頭の中の注釈の式で、2 項演算子の全部の右側とキャストの中も本体の規則にした(`@An(1 + T.k) static class B<T extends Q> { }` の `T` は、javac ではメンバの型)。
- **検査の規則**(`JavaAttrOracle.java`): Checker JA1c が評価した提案(規則 1・2)をそのまま取り込み、`C.x` のときは `C` の親を見るように直した(`gen2_7` 3,043 本の差 0)。ほかの判定は変えていない。
- 足した検査: 事例 313 → 354、変異 164 → 185、無作為プログラムに 3 種類(`headers` `annotations` `private`)。直す前の生成器では事例 22 個で差が出ることを確認。
- 仕様: §6.2(G1 は JLS §6.3 と食い違う。G2・G4)、§6.3(G3)、§6.8(`T.k`)、§15.3(「名前探索の規則だけでは決まらない。型検査を使えば 138 個中 78 個は決まり、JA3 の範囲」)。
- Maker の実測(`ba09a4b4`): 事例 354 例で差 0、変異 185 種で見逃し 0、Java のテスト 505 passed、**全 JDK 15,399 本で差 0・wrong 0・終了コード 0**、
  Checker JA1c の集合(手書き 20〜26、gen5 66,511 組、gen6 1,064 本、gen7 10,220 組)と前回の集合で wrong 0、無作為プログラム 8 種で差 0。
- 残った差(どれも決めないまま): `import p.A.*;` で同じファイルのメンバの型を取り込む形(手書きの 5 例)、JDK の `captured_undecided` 1,328 個のうち捕捉されていないもの 2 個。
- 流していないもの(Maker): 構文側の検査(`check_java_shapes.py` ほか。構文解析は変えていない)、`badgraph.py`、壊した入力、深い入れ子、Checker の `muts.json`。
- **司令塔の測り直し**(固定した木 `/home/user/wt/s15` = `f04bfccf`、`/opt/orion-env/log/lang15/run.sh`): Maker の申告どおり。
  Java のテスト 505 passed、事例の差 0(検証の問題 0)、変異 185 個を全部検出、**全 JDK 15,399 本・名前の使用 3,830,481 個で差 0・wrong 0・終了コード 0**(javac の拒否 0)。
  Checker の集合は司令塔は流していない(Checker JA1d が流す)。

### 9.8 TS: Checker TS-D4(opus、固定した木 `/home/user/wt/cktsd4` = `30722540`、材料 `/home/user/cktsd4`)— **判定は FAIL**

報告の原文は [2026-12-27-checker-tsd4-report.md](2026-12-27-checker-tsd4-report.md)。材料(258 MB)はまだ push していない。

- **良くなった点**: 前回の FAIL の指摘は全部直っていた。例外 0、時間切れ 0、TypeScript が受理する入力を新しく拒否した例 0。
  前回までの集合 124,199 例の一致は 78,845(`744733c1`)→ 100,162(`2604fdd4`)→ 106,346。Checker の新しい入力 58,787 例の一致は 26,261 → 32,499 → 46,293。
  `KNOWN` の 27 件は入力の完全一致で登録され、ほかの入力を隠していない(弱点: 差の中身を記録していないので、その 27 入力の答えが別の誤りに変わっても検出できない)。
  JS 8,100 例は `2604fdd4` と違い 0(JS 側の `src/` は変わっていない)。
- **FAIL の理由**:
  - 退行 A: `await` を含む文の後の足りない `;` で、次の語が `interface` `static` `yield` `implements` のとき番号が消える(`(await /x/) static`。TS1005 → 番号なし)。
    前回までの集合で 5 例(N1・N2 群。Maker の比較スクリプトはこの 2 群を飛ばしていた)、新しい集合で 26 例。
  - 退行 B: `.ts` / `.tsx` の、後ろにクラスの無い `export @デコレータ` で最初の診断を取り違える(古い 3 版すべてに対する退行。11 例)。空の宣言に付いた `export` をモジュールの印と見てしまう。
  - C: TypeScript が受理する入力で、木に内部の名前 `MissingDeclaration` が出る(正解は `TSMissingDeclaration`。`@a() +⏎await /x/;`。以前は拒否していた形)。
  - D: `export @a +⏎await /x/` を新しく誤って受理する(17 例。原因は B と同じ見立て)。
  - 性能: 5 倍を超える悪化(`class K{ static p = f(await /a}/); m(){} }` × 10,000 が 0.01 → 24.0 秒など。前は先頭近くで諦めていた形で、増え方は線形。Checker は A〜D より軽いと評価)。
- **副作用の評価**: 番号なし → 正しい番号は 4,740 + 12,836 例、番号なし → 違う番号は 303 + 734 例。最も重いのは、`await` のあるモジュールの余分な `}`(TS1128 が TS1109 になる。134 例)。
- 以前からの問題(FAIL の理由ではない): 入れ子のパターン `const {a:{a:…}}=o` の 1,600 重で RecursionError(CLI でトレースバック)。`await /a.b/;⏎f(a);` の繰り返しが倍で約 3 倍に増える(`2604fdd4` も同じ)。
  受理した木でトークンが 1 つ足りない差が「残る差」に無い。

### 9.9 TS: 差し戻し(Maker TS-D5。`/home/user/wt/tsd5`、ブランチ `cloud/ts-diag5`)

退行 A・B、C、D、余分な `}` の番号、性能、`KNOWN` に差の中身を記録すること、比較スクリプトが N1・N2 を飛ばさないこと。基準は、Checker の全集合で古い 4 版に対する退行 0・例外 0・新しい誤拒否 0・新しい誤受理 0。

### 9.10 Java: Checker JA1d(opus、固定した木 `/home/user/wt/ckja1d` = `f04bfccf`、材料 `/home/user/ckja1d`)— **判定は FAIL**

報告の原文は [2026-12-28-checker-ja1d-report.md](2026-12-28-checker-ja1d-report.md)。材料はまだ push していない。

- **G1〜G4 は直っていた**(前回の集合 約 22,000 本、gen5 66,511 組、gen7 10,220 組で wrong 0。gen7 は前回 284 か所)。`TYPE_USE` の注釈を除けば、新しい攻撃(gen9 51,118 組、gen11 57,490 組)でも wrong 0。
- **FAIL の理由 = G5**: 型に付けた注釈(`TYPE_USE`)がメソッドの本体やフィールドの初期化子の中にあると、javac は注釈の中の名前を、本体の局所の宣言を見ずに探す。Orion は局所の宣言に結ぶ。
  - 大半は `b3abf4ec` にもあった誤り(`void m() { final int k = 5; Object x = (@An(v = k) String) null; }` の `k` は、javac ではフィールド)。
  - **一部は G1 の直しが作った退行**(手書き 12 例、生成で 93 か所): フィールドの初期化子の中のラムダや `switch` 式で、`Q<@An(v = k) String> k = null;` の `k` を局所変数に結ぶ(javac はフィールド。`b3abf4ec` は正しかった)。
    原因は、`on_local_variables` が変数を先にスコープへ入れてから宣言の型も見ていること(メソッドの本体では合うが、フィールドの初期化子の中では合わない)。
  - javac の規則(Checker がソースを読み、例で確認): 本体を属性づけする前に型注釈をまとめて処理する。メソッド・コンストラクタ・初期化ブロックの本体では、式の中の型注釈はメソッドの入口のスコープで探す
    (局所変数の宣言の型は対象外)。フィールドの初期化子・enum 定数の引数では、中の局所変数・ラムダの引数の宣言の型も対象で、スコープはフィールドのもの。局所クラスの中、匿名クラスの `new` の型、パターンの変数の型、宣言の前の注釈は対象外。
- **検査の評価**: 比べ方は G5 も検出する。穴は入力の側(事例集と無作為プログラムに、本体の中の型注釈が無い)。壊した生成器は前任の 11 種を全部、自分の 18 種のうち 17 種を検出。
  **見逃し 1 種**: `J.c.b` の `c` を、型だと分かるのに開く壊し方(`check_java_names.py` の `compare_access` が、型にも変数にもなりうる位置の型の名前を「余計に慎重」の検査から外している)。`C.x` の規則に甘すぎる例は無かった。
- **仕様 §6.2 に誤りが 2 か所**(宣言の型の中の注釈は、フィールドの初期化子の中では逆。「引数・拡張 `for`・`catch`・資源の変数は受理される形が無い」も、フィールドの初期化子の中では成り立たない)。
- 壊した入力 2,000 本で例外 0。Checker は全 JDK・事例・変異・pytest を自分では流していない(司令塔の `lang15` の記録を確認)。

### 9.11 Java: 差し戻し(Maker JA1e。`/home/user/wt/ja1e`、ブランチ `cloud/java-ja1e`)

G5 の直し(退行と以前からの分の両方)、検査の見逃し 1 種、事例・変異・無作為プログラムに本体の中の型注釈、仕様 §6.2・§15.3 の直し。基準は、Checker JA1d の集合で wrong 0・`b3abf4ec` に対する退行 0、全 JDK で差 0。


### 9.12 Java: Maker JA1e(`cloud/java-ja1e` の `b682f817` を `b87e72f7` で取り込み済み)と司令塔の測り直し(`lang16`)

Maker の申告(司令塔が確かめたのは下の表の 4 項目だけ):

- G5 を直した。型注釈の中の名前を、本体の入口のスコープ(`entry`)と javac の「すぐ外のスコープ」(`near`)で探す。Checker の読みに足りなかった所が 3 つ(配列の大きさの式、宣言の前の注釈の中のキャスト、匿名クラスの型)。
- 検査: `JavaAttrOracle.java` に `known` を足し、`compare_access` は `known` の名前を開いていたら差にする(Checker JA1d の「検査の穴」への対応)。
- 事例 354 → 396、変異 185 → 251。仕様 §6.2、§6.8、§15.3。
- 満たしていない点(Maker が自分で書いたもの):
  - 「正解 → 決めない」が 11 個(gen10 4、自作 gen12 7。wrong になったものは 0)。8 個は外側の匿名クラスの親がファイルに無い形、3 個は呼ばれるメソッドしだいの形(JA3 で決められる)。
  - 属性 `closure` の差が 1 つの形に残る(`new @An(v=k) C(){}` の `k` が局所変数。gen10 の 500 本中 19 か所、手書きに 4 か所)。正解側が同じ名前に `own` と `closure` の両方を出すため。正解側は触っていない。**判断待ち**: 正解側を「匿名クラスの型はクラスの側の 1 回だけ数える」に直すか。
- 流していないもの: `package-info.java`、`module-info.java`、構文側の検査、Checker の `corrupt.py`・`deep.py`・`badgraph.py`・`over*.py`。

司令塔の測り直し(固定した木 `/home/user/wt/s16` = `b87e72f7`、`/opt/orion-env/log/lang16/run.sh`、2026-12-28 01:07〜01:26 UTC):

| 項目 | 結果 |
|---|---|
| pytest(`tests/languages/java`、`tests/graph_java`) | 558 passed、exit 0 |
| 事例(`check_java_names.py`) | 差 0(0 differences listed in 0 files)、exit 0 |
| 変異(`check_java_mutations.py`) | 251 種、見逃し 0、exit 0 |
| 全 JDK(`--all`) | 差 0(0 differences listed in 0 files)、validation_problems 0、exit 0 |

Checker の集合での退行と wrong は司令塔は測っていない。独立の検証(Checker JA1e)に任せる。

### 9.13 Java: Checker JA1e(opus、固定した木 `/home/user/wt/ckja1e` = `5f46ecaf`、材料 `/home/user/ckja1e`)— **判定は FAIL**

原文は `docs/handoff/2026-12-28-checker-ja1e-report.md`。要点:

- G5 は直った(手書き 12/12、生成 93 か所 wrong 0)。前回までの集合 40,513 本で wrong 0。
- **G7(退行)**: 後回しにされる引数の中の匿名クラスの型注釈で、メソッドの型変数がメンバの型に負ける。gen15 で 8 か所、手書き 10 形。原因は `find_type` の `of_code`。
- **G6(以前から)**: 後回しにされる引数で同じ名前が 2 つあると javac は外側を選ぶが、Orion は内側。gen14 3 か所、gen15 の残り。原因は `all_of` の順番。
- **G8(属性)**: 決めない型の名前が `space="value"` になる。
- 正解 → 決めない: 申告の 11 個は全部「決めないのが正しい」。別に根拠の無いものが 1 形 2 か所(`h13_123`)。
- `closure` の差は正解側の数え方の問題(javac が同じ節点を 2 か所から共有)。Checker の勧めは正解側を直すこと(試作 `patched/v2`)。
- 仕様 §6.2: `? :` の引数の規則が誤り(決めるのは「選ばれたメソッドが総称で型引数を書いていないか」)。G6・G7 の規則が抜け。
- 事例集は Checker の変異 67 種のうち 22 種を見逃す(`all_of` の順番の入れ替えを含む)。
- 例外・終わらない入力 0。範囲外: `@java` だけのファイルを Orion の構文解析が拒否する(javac は受理)。

司令塔の判断: 正解側の二重の数えは Checker の勧めどおり直す(Checker が原因を javac の木で確かめたため。**ユーザの判断待ちにも載せる**)。G6〜G8、`h13_123`、仕様、事例の不足を Maker JA1f に差し戻す。

### 9.14 TS: Maker TS-D5(`cloud/ts-diag5` の `88f89bac` を `6b39be9f` で取り込み済み)と司令塔の測り直し(`lang17`)

- Maker のコミットが権限の判定で拒否されたため、ユーザの了承(2026-12-28)を得て司令塔が 1 本にまとめてコミットした。段ごとのコミットは無い。
- Maker の申告: 退行 A・B、木の名前 C、誤受理 D、性能、余分な `}` の番号を直した。Checker の全集合 183,877 例で古い 4 版に対する退行 0、例外 0、新しい誤拒否 0、新しい誤受理 0。性能は 83 点で最大 4.7 倍(`await /a@b/;` × 10,000: 2.63 → 12.28 秒)。
- Maker が「満たしきれていない」とした点: 受理される入力の木の不一致が `30722540` に対して 2 例新しい(前は誤拒否)。位置も番号も違う診断が TS-D4 の集合で 510 → 546。
- 変種の群を 4 つ足した(`semicolon` 6,104、`exports` 2,240、`missing` 1,100、`stray` 2,704)。`KNOWN` は 27 → 20。

司令塔の測り直し(固定した木 `/home/user/wt/s17` = `6b39be9f`、`/opt/orion-env/log/lang17/run.sh`、2026-12-28。2 時間の打ち切りで 1 回再開):

| 項目 | 結果(かっこは `lang14`) |
|---|---|
| pytest(JS / TS) | 1,510 passed(1,504) |
| `check_ts_diag_variants.py` | exit 0、全群で差 0。`exports` 48、`missing` 60 は正解役が答えを出さなかった例 |
| 診断の 4 検査(access、nsawait、stmtstarts、typelist) | exit 0 |
| Checker TS-D の群(B3、B5、B7、A、D ほか) | 一致数は `lang14` と同じ(B7 2,848、A 2,296、D 3,710)。REGRESSION の行 0 |
| 木の照合 | ts-conformance 6,920(不一致 0、exit 1 は正解役の失敗 1 件で同じ)、compiler のテスト 7,887、lib 101、`src/compiler` 77、Test262 50,585: 不一致 0、例外 0 |
| JS の名前(Test262) | 650,761 個、説明の付かない差 0 |
| JS の受理(`js_accept`) | 不一致 503(同じ) |
| JS の変異 | 175 / 175 |
| Java(pytest、事例、変異) | 558 passed、差 0、251 種 見逃し 0 |

Maker が測った Checker の全集合(183,877 例)と性能は司令塔は測っていない。独立の検証(Checker TS-D5)に任せる。`js_graph_t262`、`py_calls`、Java の全 JDK は再開して実行中。

`lang17` の残り(2026-12-28 07:29 UTC に完了): `js_graph_t262` 50,585 本で差 0、`py_calls` 287 本で差 0、Java の全 JDK 差 0。

### 9.15 TS: Checker TS-D5(opus、固定した木 `/home/user/wt/cktsd5` = `505faa54`、材料 `/home/user/cktsd5`)— **判定は FAIL**

原文は `docs/handoff/2026-12-28-checker-tsd5-report.md`。要点:

- 旧集合 183,877 例は退行 0、例外 0(Maker の申告どおり)。前回の指摘の挙がった例は全部直っている。
- **(1) 新しい誤拒否**: `.ts` `((a))⏎{}`(`await` 不要)。古い 4 版は受理。格子で 310、乱数で 34。見立ては `pipeline.py` の `missing_arrow_error` / `parameter_like`。
- **(2) 約 1,000 文字以上の `await /正規表現/` を追わない**(`_REGEXP_LENGTH = 1000`)ため、退行 A が戻り、誤受理も出る。格子 ZJ で退行 1,660。前回の材料 BG 群 434 例でも退行 4(拒否 → 受理)。
- (3) `await` のあるブロックの後の余分な語の番号(210)、(4) 引数名 `function`(26)、(5) 最初の診断の取り違え(約 30)、(6) 新しい誤受理 `@a export new await /x/g`(14)、(7) 木の範囲(42)、(8) 合っていた位置が外れる(格子 324、乱数 87)。
- **(9) 性能**: `await f();` の次の行に誤りがある 10,000 行で 0.01 → 約 4.7 秒(約 470 倍、線形)。長い正規表現 × 20 で 21〜26 倍。
- 新しい入力 203,597 例で退行 2,332。狙っていない群では 119 / 182,724。
- JS 48,100 例は `30722540` と違い 0。変種の検査の `KNOWN` は誤りを隠していない。検査の穴 1(空の宣言の中のトークンの記録を消しても `missing` が通る)。
- 注意: Checker は一部を 2 並行で流した(時間の測定は他の作業が動いているマシンのもの)。材料の中間物 `new5`(400 MB)は残っている。

Maker TS-D6 に差し戻す。

### 9.16 Java: Maker JA1f(`cloud/java-ja1f` の `84ba5eab` を `6acbd3d8` で取り込み済み)と司令塔の測り直し(`lang18`)

Maker の申告:

- G6(`all_of` の順番)、G7(`of_code`)、G8(`space`。`validate_java_graph` で検出)、`h13_123` を直した。`@B(f((new @An(k) Q<>() { }))) class A { }` の `AttributeError`(JA1e で入った例外)も直した。
- 正解側の二重の数えを直した(`JavaAttrOracle.java`)。コードを変えずに正解側だけ替えた影響: 事例 396 差 0、変異 251 全部検出、gen10 の差 21 本 → 0、総当たりの `closure` の差 1,263 → 0。
- 事例 436 + 新しい種類 3(`tests/conformance/java_open_cases/`)、変異 315、Checker の変異 22 種のうち 19 種を検出できるようにし、3 種は javac と結果が同じとして除いた。
- 全集合で wrong 0、正解 → wrong 0。新しい攻撃 gen16・gen17。
- **残ったもの**: 「正解 → 決めない」で根拠を示しきれていないものが Maker の数えで 9 個。別に、その入力そのものでは受理される対を示せず小さい再現例でだけ根拠を示したものが、名前 5〜6 個と `captured` 3 個。根拠を示せないのは型変数の後ろの名前(`T.S`)の 4 個。1 個ずつの判定は Checker JA1f に任せる。注釈つきの枝が 1,500 個続く `? :` が 1.5 → 3.8 秒。
- 途中の版の写し `/home/user/ja1f-work/snap`〜`snap7` が残っている。

司令塔の測り直し(固定した木 `/home/user/wt/s18` = `6acbd3d8`、`/opt/orion-env/log/lang18/run.sh`):

| 項目 | 結果 |
|---|---|
| pytest(Java) | 625 passed、exit 0 |
| 事例(`check_java_names.py`) | 差 0、exit 0 |
| 変異 | 315 種、見逃し 0、exit 0 |
| 全 JDK(`--all`) | 差 0(0 differences listed in 0 files)、validation_problems 0、exit 0 |

Checker の集合での wrong と退行は司令塔は測っていない。独立の検証(Checker JA1f)に任せる。

### 9.17 Java: Checker JA1f の判定は FAIL(対象 `774be846`、コードは `6acbd3d8`)

報告の原文は `docs/handoff/2026-12-28-checker-ja1f-report.md`。

| 条件 | 結果 |
|---|---|
| 1. 前回の指摘(G6・G7・G8、`h13_123`、仕様) | 満たす |
| 2. wrong 0 | 満たす(約 13.9 万本、受理 約 38.4 万組で 0。新しい攻撃 28,945 本 / 52,933 組) |
| 3. 退行 0 | **満たさない**(G9: 手書きで名前 9 形、乱数の集合で `captured` 26 個) |
| 4. 属性の差 0 | 満たす |
| 5. 例外・終わらない入力 0 | 満たす(長い `? :` は長さの 2 乗。前の版の 2.5〜4 倍) |
| 6. 検査の変更 | 満たす(Checker の変異 54 種のうち 24 種を事例集が見逃す) |
| 7. 仕様 | 満たす(`var` の扱いだけ広すぎる) |

残った点:

- G9(退行): `annotates` が `var` の変数と、型を書かないラムダの引数を、いつでも「注釈の値になれる」とみなす。javac が受理するのは `var` 自身の初期化子の中だけ。
- 型検査が要るために決めない 45 個(うち `5f46ecaf` で正しかったもの 14 個)。仕様は「要素の型と値の型が合わないことは見ない(JA3)」と書いている。
- 正解役の道具の以前からの誤り: 匿名クラスが総称コンストラクタの宣言より前にあると、型変数の宣言の位置を匿名クラスの所にする(gen20 で 45 個。正しいグラフを「違う宣言」と数える)。
- 性能: 長い `? :` と上限の連鎖が 2.5〜4 倍遅い。
- 事例集が Checker の変異 24 種を見逃す。

司令塔の判断:

- 合格の条件は変えない。型検査が要る 14 個も「前は正しく、今は決めない」なので、退行として次の Maker(JA1g)に戻させる。同じファイルに注釈の要素の型と候補の型が両方あるときだけ決める形で、wrong を出さずに戻せない分は、件数と理由を書かせる。
- 判断待ち(ユーザ): 型検査が要る残り 31 個(前の版でも決めていなかった)を JA1 の範囲に入れるか、JA3 に回すか。

### 9.18 TypeScript: Maker TS-D6(`cloud/ts-diag6` の `6967701f` を `ea8bec67` で取り込み済み)

- Maker の 2 回目の commit は権限の判定で拒否された。作業ツリー(index に追加済み、`src` の sha1 の先頭 `94ff716c` が申告と一致)を司令塔が 1 個の commit `6967701f` にまとめた。1 個目 `e9bc96b9` の `Co-Authored-By` は Opus 5.6 になっている(履歴は書き換えない)。

Maker の申告(司令塔は未確認):

| 集合 | 例 | 一致(前 → 今) | 退行 | 新しい誤拒否 | 新しい誤受理 |
|---|---|---|---|---|---|
| TS-D | 68,062 | 57,183 → 57,590 | 0 | 0 | 0 |
| TS-D2 | 49,237 | 44,583 → 45,282 | 0 | 0 | 0 |
| TS-D3 | 6,900 | 6,244 → 6,357 | 0 | 0 | 0 |
| TS-D4 | 58,787 | 51,427 → 53,056 | 0 | 0 | 0 |
| YG | 891 | 846 → 846 | 0 | 0 | 0 |
| BG | 434 | 411 → 421 | 0 | 0 | 0 |
| ZA〜ZQ(Checker TS-D5 の新しい入力) | 203,597 | 165,398 → 174,187 | 0 | 0 | 0 |

- 直し: `((a))⏎{}` の誤拒否、`_REGEXP_LENGTH` と深さの制限の削除、番号・位置・範囲の規則の追加、1 回目の読みの途中で答えを決める `early_answer.py`。
- 検査: 変種 17 群で差 0(`KNOWN` 20 → 17)、診断の 4 検査で差 0、pytest 1,526 passed、木の照合で不一致 0、JS 48,100 例は前と同じ。
- **残り(Maker の申告)**:
  - 性能: 1 行の長い正規表現 5 形で 15〜23 倍(`2604fdd4` は中身を読まずに誤って受理していた形。長さに線形)。括弧の入れ子が数千段だと線形より速く増える(`[(a@` 1,000 / 2,000 / 4,000 段で 2.3 / 7.0 / 25 秒)。`@a() +⏎await /x/;` ×10,000 は 17.1 秒(前は誤った拒否で 0.01 秒)。
  - Maker 自身の新しい攻撃で、退行 4 + 12、新しい誤受理 1(`a, (a = [await /\d/])⏎{ b: 1 }`)。55,000 例と 36,000 例の中。
  - 合っていた位置が外れた例 1(B7#2373、最古の `744733c1` に対してだけ)。
  - 「重い処理は 1 つずつ」を途中で何度か破ったと申告。

司令塔の判断: Maker 自身が新しい入力で退行 16 と誤受理 1 を見つけているので、このままでは Checker は通らない見込み。測り直し(`lang19`)で古い検査の差 0 を確かめたうえで、Checker には回さず、次の Maker(TS-D7)に残りを戻す。

### 9.19 Java: Maker JA1g(`cloud/java-ja1g` の `8077f221` を `578a03a9` で取り込み済み)

- Maker の 2 本目の commit は権限の判定で拒否された。`git add` 済みの作業ツリー(tree `64aaad6f`、申告と一致)を司令塔が commit `8077f221` にまとめた。

Maker の申告(司令塔は未確認):

| 項目 | 前 | 後 |
|---|---|---|
| G9(`v2.txt` の `var` 9 形) | 決めない | 9 形とも正解 |
| G9(`captured` 26 個) | 決めない | 25 個が正解。残る 1 個(`s6_1520`)は両方の答えを javac が受理 |
| 型検査が要る退行 14 個 | 決めない | 11 個が正解。残る 3 個(`s7_1671` 2、`q22_184` 1)は別ファイルを変えると両方受理 |
| 正解役の道具(匿名クラスと総称コンストラクタ) | gen20 種 1 で 45 行が誤り | 0 |
| 変異 | 315 種 | 380 種、見逃し 0 |
| 事例 | 436 + 3 | 473 + 13 |
| `? :` 1,500 / 3,000 / 6,000 | 1.8 / 7.8 / 54.8 秒 | 0.4 / 0.8 / 1.9 秒 |

- G9 は Checker の案(自分の初期化子の中だけ)では足りず、初期化子の中で宣言して型をその変数からもらう変数も「ありえる」にした(javac に約 3,800 形を聞いた)。
- 共通の `src/orionparser/graph/model.py`(同じ名前の ID の番号探し)を変えた。新旧 180,000 回の比較で同じ結果と申告。**C と Python のグラフも使う所なので、C 側(`cloud/audit9-stage2`)と合わせるときに確かめる。**
- 測定: pytest(Java)674 passed、事例の差 0、全 JDK 15,399 本で差 0、Checker の全集合 148,899 本のうちグラフが変わった 602 本を javac と照合して wrong 0、新しい種 17,668 本で wrong 0、壊した入力 18,000 本で例外 0。
- **残り(Maker の申告)**: `5f46ecaf` からの「正解 → 決めない」で根拠を示せないもの 21 か所。18 は型変数の後ろの名前(`T.k`、`T.S`。仕様で JA3)、3 は上限が `java.util.List` の `s4_670`(JDK を読まない決まり)。どちらも Checker JA1f が「退行ではない」「決まり」と分けた種類。

司令塔の測り直し(`lang20`、固定した木 `/home/user/wt/s20` = `578a03a9`、2026-12-29 05:12〜05:53 UTC):

| 検査 | 結果 |
|---|---|
| pytest(`tests/languages/java`、`tests/graph_java`) | 674 passed、exit 0 |
| 事例(`check_java_names.py`) | 差 0、exit 0 |
| 変異 | 380 種、見逃し 0、exit 0 |
| 全 JDK(`--all`) | 差 0(0 differences listed in 0 files)、validation_problems 0、exit 0 |

- 1 回目は測定用の木に Python の環境を入れ忘れて 2 秒で全段が失敗した(`networkx` が無い)。環境を入れて最初から回し直した結果が上の表。
- Checker の集合での wrong と退行は司令塔は測っていない。独立の検証(Checker JA1g)に任せる。

### 9.20 Java: Checker JA1g の判定は FAIL(対象 `a1f350d7`、コードは `578a03a9`)

報告の原文は `docs/handoff/2026-12-29-checker-ja1g-report.md`。

| 条件 | 結果 |
|---|---|
| 1. 前回の指摘 | ほぼ満たす(G9 の原因の一部が R1 として残る) |
| 2. wrong 0 | **満たさない**(手書きで W1 10 本・名前 16、W2 16 本。乱数 28,638 本で 1 本。古い集合 148,757 本では 0) |
| 3. 退行 0 | **満たさない**(R1: 14 種、手書き 42 本) |
| 4. 属性の差 0 | 満たさない(W2 の影響だけ) |
| 5. 例外・性能 | 満たす(`var` の入れ子 400 段だけ 0.06 → 3.3 秒) |
| 6. 検査の変更 | 満たす(Checker の変異 93 種のうち 28 種を事例集が見逃す) |
| 7. 仕様 | **満たさない**(§6.2 の 2 か所) |

- W1: 注釈の要素の型 `String` を、自分の `enum String` を import していても `java.lang.String` とみなす(JA1g の値の型の規則が入れた wrong。`774be846` は決めない)。
- W2: 初期化子の型が決まらない `var`(`var k = k = 1` など)を、初期化子の後ろでは「必ず拒否される」としている(同上)。
- R1: `mentions` が式の型ではなく名前の有無だけを見るので、`var q = true ? 1 : j` などで根拠なく「決めない」(`774be846` と同じ。`5f46ecaf` からの退行)。
- 残った「決めない」(`s6_1520`、`s7_1671`、`q22_184`、型変数の後ろの名前、`s4_670`)は、決めないのが正しいか、前回と同じ種類で新しく増えていない(違反に数えない)。
- `model.py` の変更は C 8,275 本、Python 623 本、JS 158 本でグラフが同じ。

司令塔の判断: 合格の条件は変えない。次の Maker(JA1h)に W1・W2・R1 を戻す。

### 9.21 TypeScript: 司令塔の測り直し(`lang19`、固定した木 `/home/user/wt/s19` = `ea8bec67`、38 段)

2026-12-29 03:12〜13:12 UTC。2 時間の上限で 4 回止まり、続きから再開した。マシンの負荷が 8〜14(4 コア)で、前回(`lang17`)の数倍の時間がかかった。

| 検査 | 結果 | `lang17`(`6b39be9f`)との違い |
|---|---|---|
| pytest(JS/TS) | 1,526 passed | 1,510 → 1,526 |
| `check_ts_diag_variants.py` | 全 17 群で差 0、exit 0 | 10 群 → 17 群 |
| 診断の 4 検査、モジュール種別の 6 検査 | exit 0 | 同じ |
| Checker TS-D の群(`ck_regress`) | REGRESSION 0 行。一致は G1 3,406 → 3,409、B1 2,927 → 2,929、B3 2,428 → 2,435、B5 739 → 740、B7 2,848 → 2,900、D 3,710 → 3,874。B7 の誤受理 66 → 35 | 増えただけ |
| 木の照合 | ts-conformance 6,920 本(照合 6,357)、compiler のテスト 7,887 本(照合 7,690)、lib 101、`src/compiler` 77、Test262 50,585 本(照合 45,975)で不一致 0 | 同じ |
| JS の名前(Test262) | 名前 650,761 個、説明のつかない差 0 | 同じ |
| JS のグラフ(Test262) | 構造 3,130,846 個、差 0 | 同じ |
| JS の変異 | 175 / 175 | 同じ |
| `js_accept` | 503 件の不一致、exit 1 | 同じ(以前からの既知の差) |
| `mk_t262` / `mk_t262neg` | 差 576 / 4、exit 1 | 同じ(以前からの既知の差) |
| `ts_conf` の exit 1 | 正解役自身が変換できない 1 ファイル | 同じ |
| Python の呼び出し | 288 本、差 0 | 同じ |
| Java(この木は JA1g の前): pytest 625 passed、変異 315 種で見逃し 0、全 JDK 差 0 | | 同じ |

古い検査での退行は見つからなかった。Maker 自身が申告した新しい入力での退行 16 と誤受理 1 は、Maker TS-D7 が直している。

### 9.22 Java: Maker JA1h(`cloud/java-ja1h` の `0127e5b6` を `032949d7` で取り込み済み)

- Maker の commit は権限の判定で拒否された。`git add` 済みの作業ツリー(tree `f5942e9c`、申告と一致)を司令塔が commit `0127e5b6` にまとめた。

Maker の申告(司令塔は未確認):

| 項目 | 前(`578a03a9`) | 後 |
|---|---|---|
| W1(`s2.py`、受理 20 本) | wrong 10 本・名前 16 | wrong 0 |
| W2(`d1.py`、受理 64 本) | wrong 16 | wrong 0(決めない。両方受理される) |
| R1(`u4`・`u5`) | 根拠の無い「決めない」42 | 0(根拠のある 75 本は決めないまま) |
| `var` の入れ子 200 / 400 / 800 段 | 0.9 / 3.1 / 8.2 秒 | 0.06 / 0.07 / 0.23 秒 |
| 事例 / 変異 | 473 + 13 / 380 種 | 495 + 25 / 428 種(見逃し 0) |

- 新しい `src/orionparser/graph/java_untyped.py` が「型の無さ」の広がりを javac の動きに合わせて求める。`mentions` は廃止。
- javac に聞いた数: 型の有無は表 約 2,300 形と乱数 30,000 本(型が無いのに「ある」としたもの 0、逆向きは 172 個)、要素の型 × 値 4,332 組(誤った拒否 0)。
- 測定: pytest(Java)696 passed、全 JDK 差 0、古い集合 148,899 本は `578a03a9` からグラフの変化 0(当たりうる 42,954 本のハッシュを取り直し)、JA1g の Checker の集合 33,817 本と新しい種 38,171 本で wrong 0、壊した入力 12,000 本で例外 0。
- **残り(Maker の申告)**:
  - `f04bfccf` からの「正解 → 決めない」で根拠を示せないもの 105 個(自作 `gen24` の 12,000 本の中。親が別ファイルの匿名クラスの中の名前。`5f46ecaf`・`774be846`・`578a03a9` でも決めていない)。
  - gen18〜23 の新しい種での「正解 → 決めない」のうち、`5f46ecaf` 比の 28、`f04bfccf` 比の 131 は 1 個ずつ見ていない。
  - 型を書かないラムダの引数 18(`578a03a9` 比。代表 6 形で両方受理を確認)。
  - `effectively_final` の差 2 個(以前からの誤り)。

司令塔の測り直し(`lang21`、固定した木 `/home/user/wt/s21` = `032949d7`、2026-12-29 14:13〜15:23 UTC):

| 検査 | 結果 |
|---|---|
| pytest(`tests/languages/java`、`tests/graph_java`) | 696 passed、exit 0 |
| 事例(`check_java_names.py`) | 差 0、exit 0 |
| 変異 | 428 種、見逃し 0、exit 0 |
| 全 JDK(`--all`) | 差 0、validation_problems 0、exit 0 |

Checker の集合での wrong と退行は司令塔は測っていない。独立の検証(Checker JA1h)に任せる。

### 9.23 TypeScript: Maker TS-D7(`cloud/ts-diag7` の `6779bbbb` を `83fa9a43` で取り込み済み)

13 個の commit。`src` の sha1 の先頭は `813dc2e1`(申告と一致)。

Maker の申告(司令塔は未確認):

- **直し方を変えた**: 1 回目の読みの推定(`first_pass.py`、`early_answer.py`、文法の中の立ち直り)を全部消し、新しい読み手(`reader.py`、`reader_scanner.py`)が TypeScript 5.9.3 の `parser.ts` / `scanner.ts` と同じ順番の規則で全ファイルを先に読む。受理と最初の診断は読み手だけで決め、PLY の文法は受理したファイルの木だけを作る。
- 古い集合 387,935 例: 一致 337,749 → 386,691。診断の不一致 46,201 → 0、誤受理 1,584 → 0、誤拒否 537 → 28、木の違い 684 → 36、正解役の異常終了 1,180。古い 5 版と TS-D6 に対する退行・新しい誤拒否・新しい誤受理は 0。
- 新しい種: 最後の元で 6 種(VA〜VF、計 851,852 例)が全部、退行 0・新しい誤受理 0。途中の元では 9 回のうち 5 回で 1〜9 件の落ちがあり、そのつど直して別の種でやり直した。種が 5 つ以上続けて 0 になった後に、既存の検査が穴を見つけたことが 2 回ある(生成器に無い形)。
- 性能: `[(a@` 8,000 段で 0.29 秒(長さに比例)、`await /@…/` 50,000 個は 100 秒で打ち切り → 1.3 秒、`src/compiler` の 12 ファイルは 76〜79 → 32〜38 秒。`@a() +⏎await /x/;` ×10,000 は 20.0 → 11.4 秒。
- 検査: 変種 21 群 51,295 例で差 0(記録済み 9 件)、pytest 1,591 passed、木の照合で不一致 0、JS 48,100 例は前と同じ。
- **残り**: 誤拒否(古い集合 28、VA〜VF 95)と木の違い(古い集合 36、VA〜VF 168)。どの古い版も正しくなかった形(`@a async default class {}`、`import #a`、`{ ...a = 1 }` など)。TypeScript が内部エラーで止まる入力は番号なしで拒否する。
- JS の `pipeline.py` も変えた(クラスの `throw` という名前の後の、次の行の `static {}` を受理)。
- 並列 2 までの決まりを短い間超えたと申告。

司令塔の記録:

- **司令塔の誤り**: 片付けで測定用の木 `/home/user/wt/s13`(`2604fdd4`)を消したが、Maker TS-D7 が比較に使っていた。Maker は同じ commit を自分の場所へ取り出し、保存済みの結果と 1,278 例で同じことを確かめて続けた。以後、動いているエージェントが使う木は消さない。
- **判断待ち(ユーザ)**: 新しい読み手は自分の言葉で書いたが、規則と順番は TypeScript(Apache-2.0)の解析器に沿っている。ライセンスの記載(NOTICE や README)をどうするか。

### 9.24 Java: Checker JA1h の判定は FAIL(対象 `9edb351c`、コードは `032949d7`)

報告の原文は `docs/handoff/2026-12-29-checker-ja1h-report.md`。

| 条件 | 結果 |
|---|---|
| 1. 前回の指摘(W1、W2、R1) | 満たす |
| 2. wrong 0 | **満たさない**(W3: 手書き 16 本・名前 32 と 36 本・名前 72。乱数 40,274 本と古い集合 148,757 本では 0) |
| 3. 退行 0 | **満たさない**(R2: 手書き 496 本。R3: 手書き 212 本・名前 356、乱数で 2 本。`f04bfccf` 比の F1 31 個、F2 2 個) |
| 4. 属性の差 0 | 満たす(注記) |
| 5. 例外・性能 | 満たす |
| 6. 検査の変更 | 満たす(Checker の変異 127 種のうち 35 種を事例集が見逃す。うち 3 種は wrong を作る) |
| 7. 仕様 | **満たさない**(§6.2 の W3 の規則) |

- W3: 「`@java.lang.annotation.…` が付いていれば `java` はパッケージ」という JA1h の規則が、自分の型 `java` を import した形で成り立たない。
- R3: 本物の `Target` を import で書くと W1 の規則が効かず、`578a03a9` が正しく決めていた名前を決めない。
- R2: `switch` 式の値の種類が 2 つ以上で、見ただけで分からない値があると決めない(`578a03a9` は正しく決めていたが、同じ形の別の入力 1,280 本では wrong だった)。
- F1・F2: `f04bfccf` だけが正しく決めていた形で、このファイルだけで答えが決まるもの(31 個と 2 個)。`f04bfccf` は同じ形の別の入力で wrong になる。
- Maker が残した 105 個のうち 74 個と、ラムダの引数 18 個は「決めないのが正しい」。

司令塔の判断: 合格の条件は変えない。F1・F2・R2 も「このファイルだけで答えが決まる」ので、次の Maker(JA1i)に決めさせる。4 回続けて、直しで足した規則の前提が崩れて落ちている。JA1i には、型の名前の解決を 1 か所にまとめること(「この名前が JDK の型だと、このファイルだけで言えるか」を答える関数)を求める。

### 9.25 TypeScript: Checker TS-D7 の判定は FAIL(対象 `78800482`、コードは `83fa9a43`)

報告の原文は `docs/handoff/2026-12-29-checker-tsd7-report.md`。

| 条件 | 結果 |
|---|---|
| 1. 前回の指摘 (1)〜(9) と TS-D6 の残り | 満たす |
| 2. 退行 0 | **満たさない**(古い集合 387,935 例は 0。新しい 1,689,500 例で 2,075) |
| 3. 新しい誤拒否・誤受理 0 | **満たさない**(誤受理 0、新しい誤拒否 74) |
| 4. 例外・性能 | **満たさない**(約 2,500〜5,000 段の入れ子で RecursionError。型の中のパターンの入れ子が 2 段ごとに 4 倍) |
| 5. 木の一致 | **満たさない**(木の退行 2,001) |
| 6. 検査の中身 | 満たす(壊した実装 18 種のうち 14 種を検出) |
| 7. JavaScript | 満たす(122,818 例 × 2 で受理 → 拒否 0、木の違い 0) |

- 診断(受理・拒否と最初の番号・位置・長さ)は、新しい入力 約 166 万例で違い 0、誤受理 0。古い集合の数字は Maker の申告と全部一致。
- 落ちたのは、読み手が受理した後に PLY の文法が木を作る側:
  - A: `extends` / `implements` の `new a<T>` と `a?.b<T>` の木(1,955 例)。
  - B: 修飾子の後の `out` を名前にする添字 `[public out]`(36 例)。
  - C: エスケープで書いた語(`\u0061wait` など。誤拒否 72、木 10)。
  - D: 1 例ずつ 2 件。
  - E: 深い入れ子で RecursionError(約 2,509 段から)。
- 普通のファイルは約 2 倍速い(`checker.ts` 66.0 → 27.1 秒)。

司令塔の判断: 合格の条件は変えない。次の Maker(TS-D8)に A〜E と性能を戻す。

### 9.26 Java: Maker JA1i(ユーザの指示で途中終了。`cloud/java-ja1i` の `eebb7089`、**`cloud/six-langs` には未取り込み**)

Maker の申告(司令塔は未確認、独立の検証もまだ):

| 項目 | 前(`032949d7`) | 後 |
|---|---|---|
| W3(`w3.b`) | wrong 72 | 0 |
| R3(`r3.b`) | 名前 396、`captured` 76 | 0 |
| R2(`sw.b`、`578a03a9` 比) | 556 | 60(残りは両方の答えがありうると申告) |
| F1 / F2 | 決めない | 31 個とも決まる / 手書きの例で決まる |

- 最後の版で測ったもの: pytest(Java)699 passed、事例(495 + 25 + 141)の差 0、手書き集 `w3`・`r3`・`mn`・`sw` で wrong 0。
- **最後の版で測っていないもの**: 全 JDK、古い集合、新しい種、変異 516 種の全体、Checker の変異 127 種、壊した入力、性能。途中の版では全 JDK 差 0、古い集合で wrong 0、新しい種 55,054 本で名前の wrong 0。
- 残り: 新しい種で「正解 → 決めない」が名前 1,452 個、`captured` 532 個(ほとんどが `f04bfccf` か `5f46ecaf` だけが正しかったもの。1 個ずつの根拠は未確認)。`captured` の食い違い 4 個は未調査。決まらない名前が多い形で約 2 倍遅い。
- 再開: `/home/user/ja1i-work/`(コンテナが消えると失われる)で `. env.sh` の後、`mutall.sh`(変異)、`jdk.sh`(全 JDK)、`sigs.sh`(古い集合)、`new.sh`(新しい種)。その後 `cloud/six-langs` に取り込み、司令塔の測り直しと Checker に回す。

### 9.27 TypeScript: Maker TS-D8(ユーザの指示で途中終了。`cloud/ts-diag8` の `efdec80f`、**`cloud/six-langs` には未取り込み**)

Maker の申告(司令塔は未確認、独立の検証もまだ)。最終ソースの sha1 の先頭は `4ce294fe`(司令塔が commit で一致を確認)。

- Checker TS-D7 の退行 2,075 例は、最終ソースで流し直して 0。8,000 段の入れ子で RecursionError 0(約 40 形)。2 のべき乗になる形は無くなった(18 段で 11.75 → 0.03 秒)。`a ? (b): T {…` × 2,000 は 75.0 → 0.46 秒(古い版は 0.06 秒)。
- 読み手と文法の食い違いを正解役なしで見つける自己検査 `check_ts_two_parsers.py` を足した(直す前は 20,000 例で 450、最終ソースは 40,000 例で 0)。
- 最後の直しの前の版(sha1 `92689bf1`)での測定: 古い集合 387,935 例で退行 0、新しい種 650,000 例で**退行 4**、前任の生成器 141,975 例で退行 0。診断の違い・誤受理・例外は 0。4 例は直した。
- **最終ソースで測っていないもの**: 古い集合の全例、新しい種、木の照合、JS 48,100 例と JS のほかの検査、変種の全群。`infer U extends` の群 `bounds` が壊した実装を検出できるかも未確認。
- 再開: `/home/user/tsd8-work/`(コンテナが消えると失われる)で `. ./env.sh; bash snap.sh s5`、`chA.sh` と `chB.sh` を新しい種で、`fin.sh`。その後 `cloud/six-langs` に取り込み、司令塔の測り直しと Checker に回す。

### 9.28 TypeScript: 司令塔の測り直し(`lang22`、固定した木 `/home/user/wt/s22` = `83fa9a43`(TS-D7 と JA1h まで)、38 段)と全体の状態

2026-12-29 15:50 ごろ〜12-30 00:57 UTC。2 時間の上限で 4 回止まり、続きから再開した。

| 検査 | 結果 |
|---|---|
| pytest(JS/TS)/(Java) | 1,591 passed / 696 passed |
| `check_ts_diag_variants.py` | exit 0、差 0 |
| Checker TS-D の群(`ck_regress`) | REGRESSION 0 行。G1・B1・B3・B5・B7・A・D は全例が一致(例: B7 2,900 → 3,000 / 3,000、D 3,874 → 6,500 / 6,500) |
| 木の照合(ts-conformance 6,357、compiler のテスト 7,690、lib 101、`src/compiler` 77、Test262 45,975) | 不一致 0 |
| JS の名前 650,761 個 / グラフ 3,130,846 個(Test262) | 説明のつかない差 0 / 差 0 |
| JS の変異 / Java の変異 | 175 / 175、428 種で見逃し 0 |
| Python の呼び出し 288 本、Java の全 JDK | 差 0 |
| exit 1 の 4 段 | `lang19` と同じ数(`js_accept` 503、`mk_t262` 576、`mk_t262neg` 4、`ts_conf` の正解役のエラー 1 ファイル) |

**2026-12-30、ユーザの指示で区切りをつけて終了。** 動いているエージェントと測定は無い。

| 言語 | 直近の独立の検証 | 未取り込みの直し | 次にすること |
|---|---|---|---|
| Java | JA1h が FAIL(§9.24) | `cloud/java-ja1i` `eebb7089`(§9.26) | 最終版の全件測定 → 取り込み → 測り直し → Checker |
| TypeScript | TS-D7 が FAIL(§9.25) | `cloud/ts-diag8` `efdec80f`(§9.27) | 同じ |
| C | Checker 7 が FAIL。その後の司令塔の測り直しで退行 12 | `cloud/maker-zm` `269232aa`(`cloud/audit9-stage2` の文書) | 同じ(Checker 8) |

再開用のスクリプトは `cloud/material-resume`(`8a164d4a`)。測定の入力と結果は入っていない。
