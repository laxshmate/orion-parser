typedef int v4si __attribute__((vector_size(16)));
enum { S = sizeof(__builtin_shufflevector((v4si){0}, (v4si){0}, 0, 1)) };
