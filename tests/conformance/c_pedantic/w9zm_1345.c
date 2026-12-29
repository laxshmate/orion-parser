struct k { int m, n[4]; }; int y, *ip; __builtin_va_list ap; typedef float V __attribute__((ext_vector_type(4))); V v; int x __attribute__((aligned(__builtin_offsetof(struct k, n[y.m]))));
