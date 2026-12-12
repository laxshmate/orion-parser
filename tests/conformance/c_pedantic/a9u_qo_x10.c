typedef int v4si __attribute__((vector_size(16)));
int g;
struct S { v4si v; } s = { { 1, g } };
