"""texts.py: the hand-written texts of this round, and the regressions the random ones showed -> all.txt"""
from pathlib import Path
import re
S=[]
for f in "a b c d e f g1 i j1 k l m1 n o1 q1 r s t u v x y z aa bb cc dd ee ff gg hh ii jj kk ll nn oo pp qq rr rs r2 tt uu vv ww xx yy zz ab ac ad ae af ag ah ai aj ak al am an ao ap aq at av aw ax ay az ba bc bd be bf bg bh bi bj bk bl bm bn bo bp bq br bs bt bu bv bw bx by bz ca cc1 cd1 ce1 cf1 cg1".split():
    p=Path(f+".txt")
    if p.exists(): S+=[l for l in p.read_text().split("\n") if l.strip()]
for f in ("p11a.out","p12a.out","p13a.out","g21.out","g22.out","s31.out","g23.out","p14.out","s32.out","s33.out","g24.out","p15.out","s33.out","s34.out","g25.out","p16.out","s35.out","g25.out","g26.out","g27.out","p17.out","p18.out","s36.out","g28.out","g29.out","g30.out","g31.out","g32.out","g33.out","p21.out","p22.out","p23.out","p24.out","g34.out","g35.out","g36.out","s40.out","s41.out","s42.out","s43.out","s44.out","s45.out","s46.out","s47.out","s48.out","s49.out","s50.out","s51.out","s53.out","s54.out","s56.out","g40.out","g43.out","g44.out","g45.out","g47.out","p26.out","p27.out","p28.out","p29.out","p30.out","p32.out","p33.out","p34.out","p36.out","p37.out","p38.out","p39.out","p41.out","p42.out","s60.out","s61.out","s64.out","s65.out","s66.out","s67.out","s69.out","s73.out","s74.out","s75.out","s76.out","s77.out","s78.out","s79.out","s80.out","s81.out","s57.out","s58.out","s37.out","s38.out","n77.out"):
    p=Path(f)
    if not p.exists(): continue
    T=[l for l in Path(re.sub(r"a?\.out","",f)+".txt").read_text().split("\n") if l]
    R={l.rstrip()[-150:] for l in p.read_text().split("\n") if l.startswith("X  ") and "REG" in l[:60]}
    S+=[t for t in T if t.rstrip()[-150:] in R]
S=list(dict.fromkeys(S)); Path("all.txt").write_text("\n".join(S)+"\n"); print(len(S))
