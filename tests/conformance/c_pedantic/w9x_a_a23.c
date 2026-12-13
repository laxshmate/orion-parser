typedef int V __attribute__((vector_size(16)));
V a;
int x = sizeof(a == a) + _Generic(a < 1, V: 1);
void f(void) { V b = (a == a) & (a > 0); (void)b; }
