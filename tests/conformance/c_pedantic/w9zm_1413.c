typedef float V4 __attribute__((ext_vector_type(4))); int d; int a __attribute__((aligned((V4){ d, 1 } ?: ({ 1; }))));
