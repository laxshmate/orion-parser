typedef int v4si __attribute__((vector_size(16)));
enum { A = ((struct { v4si v; int k; }){ { 1, 2, 3, 4 }, 9 }).k };
