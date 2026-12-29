struct k { int m, n[4]; }; int y, *ip; __builtin_va_list ap; typedef float V __attribute__((ext_vector_type(4))); V v; enum { A = __builtin_choose_expr(__atomic_load_n(v, 0), (int[-1]){ 1 }, 2) };
