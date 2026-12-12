typedef int v4si __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
int g;
enum { A = ((struct { v4si v; int k; }){ { 1, 2 }, 9 }).v[1] };
