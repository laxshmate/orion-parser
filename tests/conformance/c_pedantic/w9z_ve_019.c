typedef int E __attribute__((ext_vector_type(4)));void f(int i) { switch (i) { case ((E){1,2,3,4}).y:; } }
