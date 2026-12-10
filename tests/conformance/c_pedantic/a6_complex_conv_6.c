_Complex double z; void *p; struct S { int a; } s; _Complex float zf;
void g(void *); void f5(void) { g(zf); }
