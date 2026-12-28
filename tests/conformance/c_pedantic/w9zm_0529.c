typedef int I4 __attribute__((ext_vector_type(4))); void h(void) { (void)sizeof(((struct { I4 v; }){{1,2,3,4}}).v.sF); }
