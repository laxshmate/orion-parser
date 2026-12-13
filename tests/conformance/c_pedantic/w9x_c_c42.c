typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
_Alignas(__attribute__((vector_size(16))) int) int al; _Static_assert(sizeof(al) == 4 && _Alignof(al) == 16, "");
