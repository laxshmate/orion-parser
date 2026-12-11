typedef int v4si __attribute__((vector_size(16)));
typedef double v4df __attribute__((vector_size(32)));
enum { S = sizeof(__builtin_convertvector((v4si){0}, v4df)) };
