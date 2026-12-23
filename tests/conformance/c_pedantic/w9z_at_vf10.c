typedef int V __attribute__((vector_size(16)));
typedef int E __attribute__((ext_vector_type(4)));
V a, b; E e;
enum { X = ((E){1,2,3,4}).x };
