typedef int v4si __attribute__((vector_size(16)));
enum { A = ((struct { int k; v4si v; }){ 9 }).k };
