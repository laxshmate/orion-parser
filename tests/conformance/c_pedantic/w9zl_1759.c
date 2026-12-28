enum t { A0 = 8 }; typedef int t; struct z { int x __attribute__((aligned(sizeof("enum t"[0]) * 8), unused)); };
