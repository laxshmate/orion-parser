typedef int I4 __attribute__((ext_vector_type(4))); int a = ((struct { I4 v; }){{1}}).v.x;
