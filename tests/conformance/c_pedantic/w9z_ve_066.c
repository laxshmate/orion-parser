typedef int E __attribute__((ext_vector_type(4)));int g;enum { X = 1 + ((E){1,2,3,4}).x + g };
