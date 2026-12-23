# 引き継ぎ書: クラウドでの段階 2(監査9回目の続き)の途中経過(2026-12-23)

`docs/handoff/2026-12-23-cloud.md` の「段階 2」を、クラウド(Ubuntu 24.04)で進めている途中の記録です。
段階 1 の結果は `docs/handoff/2026-12-23-cloud-stage1.md`、解析器の状況は `docs/handoff/2026-12-13-c-audit9.md` にあります。
**この文書は途中経過です。下の「まだ終わっていないこと」を先に読んでください。**

## 1. ブランチ

| ブランチ | 中身 |
|---|---|
| `cloud/env-setup` | 段階 1 の成果(環境の道具、`gnu_env.py`、POSIX のパスの 1 行)。`maker-z-audit9` から作成 |
| `cloud/audit9-stage2` | **段階 2 の統合ブランチ。** `cloud/env-setup` + `tools/cloud/remeasure.py`。Maker の成果はまだ統合していない |
| `cloud/maker-za` | Maker Za(構文側)の作業ブランチ |
| `cloud/maker-zb` | Maker Zb(ターゲット側)の作業ブランチ |

`main` と `feat/c-property-graph` には触れていません。

## 2. 基準の確認(Maker の変更が入る前)

| 対象 | 表の検査 9 項目 | 再測定(153 組・62,876 判定) | テスト全体 |
|---|---|---|---|
| 202a865 + 1 行 | 手元と一致(段階 1) | 一致 62,607。Checker 3 の結果と比べて退行 0・改善 0・clang の判定の違い 0 | 5211 passed, 147 skipped, 56 failed, 59 errors |
| `cloud/audit9-stage2`(= 前回の Z の修正 18577fe + 1 行) | 202a865 と同じ値(159 本は 158 / 1、tgt は px の 4 本) | 一致 62,607。退行 0・改善 0 | 5211 passed, 147 skipped, 58 failed, 59 errors(202a865 より失敗が 2 件多い。下記) |

- 再測定は `tools/cloud/remeasure.py`(材料の `ck9h/vr2.py` を、Checker 3 の一覧 `ck9h/re/list.txt` に沿って回す)。
  比べる相手は材料に入っている Checker 3 の結果(`ck9h/re/*.jsonl`、202a865 時点)です。
  **Windows 版と Linux 版の clang 18.1.8 の判定は、62,876 判定すべてで同じでした。**
- 一覧の 156 組のうち 3 組(`ck2vr__CK_*`、1,512 本)は、元ファイル(PC の `C:/tmp/ck9`、`C:/tmp/ck9lm`)が材料に無く、測れていません。
- 前回の Z の修正(18577fe)は、既存の変種の判定を 1 つも変えていません(退行 0・改善 0)。手元では全体の検査を通していなかった分の確認です。
- ただしテスト全体では、**18577fe 由来の退行が 1 件**見つかりました: `tests/graph/test_c_audit6_pp.py::test_strict_mode_defines_what_clang_defines`
  (前の宣言の未宣言の名前より、後ろの `_Static_assert` の条件の未宣言の名前を先に報告する。202a865 では通る)。Maker Za に差し戻し中です。
  もう 1 件の `tests/languages/python/test_scaling.py`(処理時間の比を測るテスト)は、Maker と並行で負荷が高かった回だけの失敗と見ています(未確認。統合後の全体確認で見ます)。

## 3. Maker の作業(報告は Maker 自身の測定。統合後に司令塔と Checker 4 が測り直す)

### Maker Za(`cloud/maker-za`): 回帰 B、xk の既存の差、vf10 / vf11

- 規則: K&R の引数の宣言は関数自身の Sema より先に、書かれた順に処理する。暗黙の int は宣言子の中の誤りの後、その宣言子の Sema の前。
  定数式の中の ext ベクトルの成分(左辺値の土台は失敗、位置は定数式の始まり)。仕様 §12.22.14(Z1 は前回の 18577fe の規則)。
- Maker の測定(3 ターゲット × 2 モードとも同じ数): xk 18 / 19 → **25 / 25**、vf 29 → **31 / 31**、ty 36、ty2 30、xa 24、pw 27(残りは `pw22.c`。昇格した `-Wsign-conversion`)。
- `check_c_cases` は 172 / 46、`check_c_pedantic` は 4920 本(w9z が 728 本増)で差 0。
- 自作の変種 1,045 本のうち 22 本は clang と合わないまま(仕様 §12.22.14 の「残る差」に記載)。
- **差し戻して作業中**: `int f(const char *); int f(a) char *a; {…}` を clang(GNU)は受理し Orion は拒否する件(誤拒否)。

### Maker Zb(`cloud/maker-zb`): ARM の三つ組、`--target` のヘルプ

- 規則: 組込みの設定が三つ組の代わりに立つのは、clang の定義済みマクロ(11 個の `-std` すべて)と基本の型の配置がその設定のものと同じときだけ。
  表は `tools/conformance/gen_c_builtin_triples.py` が clang 18.1.8 から作る(`src/orionparser/languages/c/builtin_triples.py`。実行時に clang は不要)。
  `__NO_MATH_ERRNO__` だけが違う三つ組(glibc 系など)は、その差分を当てて clang と同じにする。仕様 §12.22.15。
- Maker の測定: `arm-none-eabi`、`arm-linux-androideabi`、`*-apple-*`、`*-w64-mingw32` などは TargetMismatch に。`x86_64-linux-gnu`、`aarch64-linux-gnu`、
  `arm-linux-gnueabi`、`arm-linux-musleabihf` は GNU・厳密とも clang との差 0。`check_c_target_builtins` 0、`tgt.py` は 3 ターゲットとも 155 OK。
- `--target` のヘルプは同梱の一覧から作る(`builtin:arm-hf` も出る)。
- **追加で作業中**: 厳密モードが使う `__has_*` の表(clang_predefined)に名前が欠けていて、`#if __has_builtin(acosf)` などを clang は受理し Orion は拒否する件(誤拒否。
  Zb が発見。builtin 198 個ほか)。

## 4. ユーザの判断が要ること(Maker Zb の報告から)

1. **構成名だけの三つ組**(`ORION_CLANG_TARGET=arm` / `aarch64` / `x86_64`)。clang のマクロは組込みの設定と 13〜15 個違いますが、既存のテスト
   (`test_c_audit9_l`、`test_c_audit8_h`、`test_c_audit7_constants`)が使っているので、今は以前どおり組込みで受けています。
   規則どおり TargetMismatch にする(テストは正式な三つ組に書き換える)か、このまま例外として残すか。
2. **名前で指定した組込みの意味が、構成で違う**(以前から)。ARM は三つ組のマクロまで見る、x86-64 / AArch64 は構成しか見ない。
3. **置き場所にある利用者の設定は、三つ組の OS と libc を見ない**(以前から)。x86-64 Linux の GCC の設定があると、`x86_64-apple-darwin` でも
   `x86_64-linux-musl` でも黙ってそれを使います。
4. 段階 1 から残っているもの: PC にしか無いファイル(テスト 176 件分、再測定 3 組分、`check_c_graph` の 2 コーパス分)、Windows 専用のテスト 9 件の扱い。

## 5. まだ終わっていないこと(この順で)

1. Maker Za / Zb の追加作業の完了。
2. `cloud/audit9-stage2` への統合(競合は片側に寄せない。統合後に両方の Maker の変種を流し直す)。
3. 統合後の全体確認(1 つずつ): 表の検査 9 項目(`tools/cloud/baseline_chain.sh`)、テスト全体(`tools/cloud/pytest_chunks.py`)、
   再測定(`tools/cloud/remeasure.py`)、Checker 3 の攻撃(`ck9h/att`)。`check_c_variants` は手元でも終わっていません(316 構成まで差 0)。
4. Checker 4(opus。固定した detached worktree を新しく作って渡す): Checker 3 の攻撃と再測定の流し直し、新しい攻撃。
5. 合格したら、ユーザの了承を得て `feat/c-property-graph` に統合。そのあと監査10回目。

## 6. クラウドでの進め方の覚え書き

- マシンが再起動されると Docker デーモンとコンテナが止まります。`tools/cloud/setup.sh llvm gnu python target` で元に戻ります(確認済み)。
- Maker / Checker ごとに worktree と材料の写しを作ります(材料の道具は worktree の場所を直に書いているため):
  `git worktree add -b <ブランチ> /home/user/wt/<名前> <出発点>`、`(cd /home/user/wt/<名前> && tools/cloud/setup.sh python)`、
  `ORION_MATERIAL=/home/user/a9<名前> ORION_TEST_TREE=/home/user/wt/<名前> tools/cloud/setup.sh material`。
- 所要時間の目安(4 コア、他の作業と並行): 表の検査約 30 分、テスト全体 70〜90 分、再測定は初回約 70 分(clang の結果がキャッシュされた後は約 40 分)。
