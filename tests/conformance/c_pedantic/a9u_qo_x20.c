typedef int v2si __attribute__((vector_size(8)));
int g;
v2si v = (v2si)(long)&g;
