typedef float V4 __attribute__((ext_vector_type(4))); V4 v4; _Complex double cd; struct z { int *x __attribute__((vector_size(16), vector_size(1,2))); };
