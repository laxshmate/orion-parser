typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
__attribute__((aligned(32))) int *p6, p7; _Static_assert(_Alignof(p6) == 32 && _Alignof(p7) == 32 && sizeof(p7) == 4, "");
