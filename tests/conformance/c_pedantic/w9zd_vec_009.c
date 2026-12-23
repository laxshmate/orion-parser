typedef int I4 __attribute__((ext_vector_type(4))); struct s { I4 v; } s; int a = s.v.x;
