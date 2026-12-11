struct S { int a; };
void release(struct S *p);
void f(void) { struct T { int a; } x __attribute__((cleanup(release))); }
