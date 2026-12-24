# 引き継ぎ書: 6 言語を全段階までにする作業の経過(2026-12-24〜)

ユーザの方針「6 言語(Python、C、Java、C++、JavaScript、TypeScript)を、すべての段階までできるようにする」の作業の記録です。
調査の報告(原文)は `docs/handoff/2026-12-24-six-languages-survey.md`、C の監査の経過は `docs/handoff/2026-12-23-cloud-stage2.md` にあります。

## 1. 決まっていること(ユーザ、2026-12-24)

- **順番**: 共通の土台 → JavaScript + TypeScript → Java → C++。
- **「完成」の基準**: まず 6 言語すべてを「正解役が受理するコードを正しくグラフと図にし、構文エラーの位置を正解役と合わせる」までそろえる。
  意味の誤り(型の不一致など)の拒否の一致は、言語ごとに後から足す。
- **正解役の版**: 文書の数値を取った固定版のまま(Java 21.0.2、TypeScript 5.9.3、ES2024、C++20 / clang 18.1.8)。材料を取り寄せて数値を再現してから先へ進む。
- C の差し戻し(監査9回目)は止めずに並行して続ける。

## 2. ブランチ

| ブランチ | 中身 |
|---|---|
| `cloud/six-langs` | 6 言語の作業の統合ブランチ(`cloud/audit9-stage2` から作成。C の統合が進んだら取り込む) |
| `cloud/lang-env` | JavaScript / TypeScript の正解役と材料をクラウドにそろえる道具(取り込み済み) |
| `cloud/lang-js-spec` | JavaScript / TypeScript の統合グラフの仕様の案(取り込み済み) |
| `cloud/js-j1` | 段階 J1: `.js` のモジュール判定と CommonJS の読み方(Maker J1、sonnet、worktree `/home/user/wt/j1`。作業中) |
| `cloud/js-tsfix` | クラウドで失敗した TS の小さい検査 7 件の切り分け(Maker、sonnet、worktree `/home/user/wt/tsfix`。作業中。`src/` は変えない) |

`main` と `feat/c-property-graph` には、ユーザの了承なしにマージも push もしません。

## 3. 作業の単位と状況

| 順 | 単位 | 受け入れ基準 | 状況 |
|---|---|---|---|
| 0 | JS / TS の材料(固定版の Node・TypeScript・typescript-estree・acorn、Test262、TypeScript のソース)と、照合を再現する道具 | 文書の数値(Test262 の受理、全ノード照合の差 0)をクラウドで再現 | 材料はそろった(§3.1)。全件の再現: 司令塔が測定中 |
| 1 | 共通の土台: CLI とエンジンの言語の分岐を登録表にする。未対応の言語の `analyze` を明示のエラーにする | C と Python の出力が不変。4 言語で空の成功を返さない | C の統合の測定が終わってから |
| 2 | JavaScript: `.js` のモジュール判定(`package.json` の `"type"`、`.mjs` / `.cjs`)と CommonJS の読み方(段階 J1) | Node 24.20.0 と同じ判定 | Maker J1 が作業中 |
| 3 | JavaScript / TypeScript の統合グラフの仕様 | 司令塔とユーザの確認 | 案ができた(§4)。D1・D2・D5 はユーザの判断待ち |
| 4 | JavaScript のグラフ(名前解決 → 制御フロー → データフロー → 呼び出し → 取り込み)、図、プロジェクト結合 | 層ごとに正解役と差 0、独立検証 | 未着手 |
| 5 | TypeScript の追補(型、宣言ファイル、`tsconfig`) | 同上 | 未着手 |
| 6 | Java(位置の付与 → 仕様 → グラフ → 図) | 同上 | 未着手 |
| 7 | C++(位置、標準ヘッダ、起動の速さ → 仕様 → グラフ → 図) | 同上 | 未着手 |

全件の再現(司令塔): 固定した木 `/home/user/wt/s1`(`36d6bc46`)で、`/opt/orion-env/log/lang1/run.sh` を 1 本ずつ・`nice 19`・再開できる形で流している
(Annex B → acorn → Test262 の全ノード照合 → TS の conformance / compiler tests / lib / src/compiler → Test262 の受理と差の監査)。結果はここに書く。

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
- `tools/conformance/check_tables.py` が終了コード 1: C17 の表に shift/reduce 衝突が 6 件(JS / TS の表には無い)。C 側の確認が要る。
- 受理の照合(`check_js_exponentiation.py`、`check_typescript.py`)は途中から再開できない。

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

**ユーザの判断待ち**: D1 型をどこまで使って呼び先を決めるか(勧め: 書かれた注釈まで)/ D2 モジュール解決の範囲(勧め: `node_modules` のファイルの特定まで。
中身は指定時だけ解析)/ D5 実コードのコーパス(勧め: Test262・TypeScript・acorn に、公開プロジェクトを数本固定)。

**既存のコードで見つかった、直す必要があるもの**: `.cjs` を Script として読むので最上位の `return` と `new.target` を構文エラーにする(Node は受理)。
最初の構文エラーの選び方が正解役と違う(早期エラーの多くを解析の後で検査するため。5 例中 2 例)。`analyze` は空の結果を終了コード 0 で返す。

## 5. 後の言語の仕様を書く段階で決めること

- Java: 型をどこまで使うか、JDK や jar を見るか。
- C++ のテンプレートの扱い(定義のまま 1 つの関数か、実体化ごとか)、GNU 拡張の受理範囲。
