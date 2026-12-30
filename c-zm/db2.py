import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.languages.c.pipeline as P
K=next(c for c in vars(P).values() if isinstance(c,type) and "act_on_type_name" in vars(c)); O=K.act_on_type_name
def e(self,parser):
    print("AT",[s.type for s in parser.symstack],self.parameter_arrays,self.type_name_chunk_read(parser)); return O(self,parser)
K.act_on_type_name=e
sys.argv.insert(1,"x"); exec(open("tb.py").read())
