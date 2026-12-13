typedef long long V __attribute__((vector_size(16)));
struct S { __attribute__((vector_size(16))) long long *m; }; V *h(struct S s) { return s.m; }
