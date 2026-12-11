typedef int v4si __attribute__((vector_size(16)));
enum { VS = sizeof(v4si) / sizeof(((v4si){0})[0]) };
