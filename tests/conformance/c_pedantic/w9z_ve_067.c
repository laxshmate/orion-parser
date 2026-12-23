typedef int E __attribute__((ext_vector_type(4)));enum { X = 0 ? ((E){1,2,3,4}).x : 1 };
