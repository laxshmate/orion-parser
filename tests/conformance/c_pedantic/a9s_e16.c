typedef int v4 __attribute__((vector_size(16)));
typedef float f8 __attribute__((vector_size(32)));
typedef int e3 __attribute__((ext_vector_type(3)));
_Static_assert(sizeof(__builtin_vectorelements(v4)) == 8, "");
