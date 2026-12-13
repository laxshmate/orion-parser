typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
int x = sizeof(__attribute__((vector_size(16))) int), y = 2; _Static_assert(sizeof(y) == 4, "");
