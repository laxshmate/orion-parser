struct S; extern struct S s;
void f(void) { __atomic_load(&s, &s, 0); }
