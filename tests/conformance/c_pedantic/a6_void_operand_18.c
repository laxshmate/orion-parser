void f(void); int x; int *p;
void g17(void) { (void)(x ? f() : f()); }
