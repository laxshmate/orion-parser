typedef int v4si __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
int g;
typedef int v2si __attribute__((vector_size(8)));
v2si v = (v2si)(long long)&g;
