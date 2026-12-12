// A vector attribute on one declarator of several, a parameter, a member and a type name (audit9 T).
int a __attribute__((vector_size(16))), b;
struct S { int m __attribute__((vector_size(16))), n; };
int f(int p __attribute__((vector_size(16)))) { return p[0] + sizeof(a) + sizeof(struct S); }
_Static_assert(sizeof(__attribute__((vector_size(8))) int) == 8, "");
_Static_assert(__builtin_vectorelements(__attribute__((vector_size(16))) float) == 4, "");
