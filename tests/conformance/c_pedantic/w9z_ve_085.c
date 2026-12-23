typedef int E __attribute__((ext_vector_type(4)));int x = __builtin_choose_expr(1 + ((E){1,2,3,4}).y, 1, 2);
