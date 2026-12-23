typedef int E __attribute__((ext_vector_type(4)));enum { X = 1 + _Generic(1, int: ((E){1,2,3,4}).x) };
