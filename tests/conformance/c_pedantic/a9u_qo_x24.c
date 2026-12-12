typedef int v4si __attribute__((vector_size(16)));
static const v4si cv = { 1, 2 };
int x = sizeof(cv);
