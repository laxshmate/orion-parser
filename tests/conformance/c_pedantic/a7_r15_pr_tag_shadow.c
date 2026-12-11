struct S { int y; };
void f(int a[sizeof(struct S { int x; })]);
struct S s2;
int g(void) { return sizeof s2; }
