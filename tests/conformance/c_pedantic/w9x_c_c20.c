typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
int n = sizeof(__attribute__((vector_size(16))) long long *), m = sizeof(VI); int n, m;
_Static_assert(sizeof(__attribute__((vector_size(16))) long long *) == sizeof(void*), "");
