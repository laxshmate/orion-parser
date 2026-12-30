# Checker JA1h(対象 9edb351c = コード 032949d7。比べる古い版 578a03a9(ckja1g)・774be846(1f)・5f46ecaf(1e)・f04bfccf(1d)・b3abf4ec(1c))
- `. env.sh` / `. lib.sh`。`bash w8.sh BUNDLE` = 小さい束を javac と 5 つの木で比べる。`python uniq.py BUNDLE [N]` = 全部の「ほかのファイル」で javac の答えが 1 つだけの名前と、6 つの木の答え
- wrong(W3): ja.py・out/w3.b、sx/w3/p/A.java(`python off.py sx/w3/p/A.java` = 公式の比較)
- 根拠の無い「決めない」: r3.py(R3・R4)、sw.py(R2。Object.java などを足した版は README の手順)、mn.py(最小例)、mn2.py(親が別ファイルの匿名クラス)
- 生成器: gen25(型の無い変数からもらう式)、gen26(java.lang と同名の型の全部の道)。prb.py + src8/Pr.java = 型の有無を javac に聞く。lp.py・lp2.py・lp3.py・vq.py = ラムダの引数
- 根拠さがし: ground2.py(値の型を変える)、ground3.py(String/Class の出どころ)、ground5.py(乱数)、ground6.py(親のメンバの型と注釈も変える。一番強い)
- mymut8.py = 変異、perf8.py = 性能、sweep.sh = 古い集合のグラフ、cmpo8.py = 正解役の新旧
- 記録: log/
