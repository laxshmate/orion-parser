typedef float F4 __attribute__((ext_vector_type(4))); struct z { F4 a, *b; F4 c[2]; } q; float g(struct z *p) { return p->a.x; }
