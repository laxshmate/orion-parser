typedef int E __attribute__((ext_vector_type(4)));enum { X = ((E){1,2,3,4}).xyzw.y };
