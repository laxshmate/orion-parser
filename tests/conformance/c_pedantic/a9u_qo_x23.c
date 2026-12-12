typedef int v4si __attribute__((vector_size(16)));
enum { A = ((struct { v4si v[2]; int k; }){ { { 1 } }, 7 }).k };
