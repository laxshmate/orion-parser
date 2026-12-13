typedef long V __attribute__((vector_size(32))); typedef long long W __attribute__((vector_size(32)));
V a;
_Static_assert(__builtin_types_compatible_p(__typeof__(a == a), W), "");
