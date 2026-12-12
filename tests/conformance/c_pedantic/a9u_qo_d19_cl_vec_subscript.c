typedef int v4si __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
int g;
enum { A = ((v4si){ 1, 2, 3, 4 })[2] };
