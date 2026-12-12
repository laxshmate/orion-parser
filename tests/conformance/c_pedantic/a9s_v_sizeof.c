typedef int v4 __attribute__((vector_size(16)));
_Static_assert(sizeof(v4) == 16, "");
_Static_assert(_Alignof(v4) == 16, "");
