typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
_Static_assert(sizeof(__attribute__((vector_size(16))) int[2]) == 32, "");
