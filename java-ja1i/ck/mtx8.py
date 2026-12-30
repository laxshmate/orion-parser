import sys,os,shutil; from mymut8 import N as N8,B; import mymut2,mymut7; N=N8+mymut7.N
n=sys.argv[1]; m,a,b=next((m,a,b) for k,m,a,b in N+[(k,B,a,b) for k,a,b in mymut2.M] if k==n); d="m/x"; shutil.rmtree(d,ignore_errors=True); shutil.copytree("/home/user/wt/ckja1h/src",d+"/src",ignore=shutil.ignore_patterns("__pycache__"))
p=d+"/src/orionparser/graph/%s.py"%m; s=open(p).read(); assert s.count(a)==1; open(p,"w").write(s.replace(a,b)); print(os.path.abspath(d))
