typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;
static v4si v = { 1, 2, 3, 4, g, g };
