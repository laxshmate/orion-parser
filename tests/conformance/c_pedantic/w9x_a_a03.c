typedef float F __attribute__((vector_size(16))); typedef long L __attribute__((vector_size(16)));
F a;
_Static_assert(__builtin_types_compatible_p(__typeof__(a < a), L), "");
