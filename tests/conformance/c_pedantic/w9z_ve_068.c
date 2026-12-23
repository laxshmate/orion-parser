typedef int E __attribute__((ext_vector_type(4)));enum { X = __builtin_constant_p(((E){1,2,3,4}).x) };
