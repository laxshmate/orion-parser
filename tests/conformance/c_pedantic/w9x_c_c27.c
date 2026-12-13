typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
void h(void) { __attribute__((vector_size(16))) long long *p, q; V *p2 = p; V q2 = q; (void)p2; (void)q2; }
