typedef int E __attribute__((ext_vector_type(4)));int g(void);enum { X = 1 + ((E){g(),2,3,4}).x };
