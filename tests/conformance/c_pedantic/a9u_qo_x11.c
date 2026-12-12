typedef int v4si __attribute__((vector_size(16)));
int g;
v4si a[2] = { { 1 }, { g } };
