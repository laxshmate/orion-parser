typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
typedef __attribute__((vector_size(16))) int A2[2]; _Static_assert(sizeof(A2) == 32, ""); A2 *pa; VI (*pa)[2];
