struct S { int x; } s;
void f(void) { struct S t; __atomic_load(&s, &t, 0); }
