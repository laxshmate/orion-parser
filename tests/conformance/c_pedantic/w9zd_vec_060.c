typedef int I4 __attribute__((ext_vector_type(4))); struct s { I4 v; }; int a = ((struct s){{1}}).v.x;
