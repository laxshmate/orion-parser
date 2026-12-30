import sys,logging,io; sys.path.insert(0,"/home/user/wt/tsd8/src")
from ply import yacc
import orionparser.languages.typescript.pipeline as P
for c in (P.TypeScriptGrammar,P.TsxGrammar):
    g=c("","script"); s=io.StringIO(); lg=yacc.PlyLogger(s); yacc.yacc(module=g,write_tables=False,debug=False,errorlog=lg); print(c.__name__,[l for l in s.getvalue().splitlines() if "onflict" in l][:5],len(s.getvalue()))
