typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
void f16(void) { for (__attribute__((vector_size(16))) int *p = 0, q = {0}; p; ) { VI *r = p; VI s = q; (void)r; (void)s; } }
