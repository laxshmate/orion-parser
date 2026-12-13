typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
struct S23 { int a[sizeof(__attribute__((vector_size(16))) int)]; int b; }; _Static_assert(sizeof(struct S23) == 68, "");
