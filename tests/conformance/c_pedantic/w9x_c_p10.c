typedef long long V __attribute__((vector_size(16)));
_Static_assert(sizeof(*(__attribute__((vector_size(16))) long long *)0) == 16, "");
