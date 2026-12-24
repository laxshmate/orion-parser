typedef int I4 __attribute__((ext_vector_type(4))); int a = ((struct { I4 v[2]; }){{1}}).v[0].x;
