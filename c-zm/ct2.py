"""ct2.py TREE MODE TEXT: ct.py + what stops each pass"""
import sys
sys.path.insert(0,sys.argv[1]+"/src")
import orionparser.languages.c.source_map as S
B=S._analyze_c_unit
def b(*a,**k):
    try: return B(*a,**k)
    except Exception as e:
        c=e.__cause__; print("STOP",type(c).__name__,getattr(c,"offset",0),str(e)[:130].split(":",1)[-1], {x:v for x,v in vars(c).items() if x in("cut","completion","pedantic","pending_flush")} if c else ""); raise
S._analyze_c_unit=b
exec(open("ct.py").read())
