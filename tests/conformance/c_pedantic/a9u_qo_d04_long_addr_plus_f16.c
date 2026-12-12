typedef int v4si __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
int g;
long l = (long)&g + 1.0f16;
