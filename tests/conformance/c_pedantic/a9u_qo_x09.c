typedef int v4si __attribute__((vector_size(16)));
int g;
v4si v = { 1, 2, 3, g };
