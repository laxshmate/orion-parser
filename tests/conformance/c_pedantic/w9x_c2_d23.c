typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
void f15(void) { int x = sizeof(__attribute__((vector_size(16))) int); _Static_assert(sizeof(x) == 4, ""); }
