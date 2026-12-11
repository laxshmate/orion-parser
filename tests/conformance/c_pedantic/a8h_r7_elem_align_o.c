typedef char C8 __attribute__((aligned(8)));
void f(void) { (C8 *)0; (void)(C8 (*)[3])0; }
