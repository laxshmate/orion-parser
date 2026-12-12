typedef int v4 __attribute__((vector_size(16)));
typedef float f4 __attribute__((vector_size(16)));
v4 *p; f4 *q;
void g(void) { p = q; }
