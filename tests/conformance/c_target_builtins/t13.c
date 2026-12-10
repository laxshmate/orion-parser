struct S{int a;}; int f(struct S *p){ return __builtin_arm_ldrex(p).a; }
