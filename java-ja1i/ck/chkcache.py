import gzip,glob,os,sys,json
sys.argv=["me.py"]; import me
for f in sorted(glob.glob("/home/user/ja1i-work/b/*.b")):
    k=me.key(f); o=k+".o.gz"
    if not os.path.exists(o): continue
    t=open(f,encoding="utf-8",newline="").read(); n=t.count("\1"); w=t.count("\2") or n
    try: h=sum(l[0]=="#" for l in gzip.open(o,"rt",newline="\n"))
    except Exception as x: h=repr(x)
    bad=[] if h==w else [("oracle",h,w)]
    for q in me.OLD:
        d=k+"."+q+".gz"
        if os.path.exists(d):
            try: c=sum(1 for l in gzip.open(d,"rt"))
            except Exception as x: c=repr(x)
            if c!=n: bad.append((q,c,n)); os.remove(d)
    if bad: print(os.path.basename(f),bad); (h!=w and os.remove(o))
