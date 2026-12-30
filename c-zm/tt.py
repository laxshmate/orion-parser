import sys; sys.path.insert(0,"/home/user/wt/zm/tests/graph")
from pathlib import Path; import tempfile
from test_c_audit9_zd import verdicts,TARGETS
from test_c_audit9_zm import CASES
from test_c_audit9_zj import alike
f=verdicts(Path(tempfile.mkdtemp()),[r[0] for r in CASES],"strict",TARGETS[0])
for r,o in zip(CASES,f):
    if not alike(r[2],o): print(r[0],r[2],"|",o)
