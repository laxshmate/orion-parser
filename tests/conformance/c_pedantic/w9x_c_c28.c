typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
struct S { __attribute__((vector_size(16))) long long a, *b; int c; }; void h(struct S s) { V x = s.a; V *y = s.b; int z = s.c; (void)x; (void)y; (void)z; }
