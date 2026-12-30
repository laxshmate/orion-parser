import sqlite3,sys
S=[l.rstrip("\n") for l in open(sys.argv[1]) if l.strip()]
d=sqlite3.connect("clang.db"); print(sum(d.execute("select 1 from c where k=?",(f"x86_64-linux-gnu|strict|{s}",)).fetchone() is not None for s in S),len(S))
