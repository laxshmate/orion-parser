typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
struct S22 { int a, b __attribute__((vector_size(16))); }; _Static_assert(sizeof(struct S22) == 32, "");
