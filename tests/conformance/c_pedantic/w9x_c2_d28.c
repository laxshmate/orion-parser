typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
_Static_assert(_Generic((__attribute__((vector_size(16))) int){0}, VI: 1), "");
