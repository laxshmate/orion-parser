typedef int E __attribute__((ext_vector_type(4)));struct s { int b : 1 + ((E){1,2,3,4}).y; };
