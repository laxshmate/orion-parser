typedef int v4si __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
int g;
enum { A = ((union { _Float16 h; short s; }){ .h = 1.0 }).s };
