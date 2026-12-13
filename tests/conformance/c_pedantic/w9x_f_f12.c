typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;
v4si arr[2] = { 1, 2, 3, 4, 5, 6, 7, 8, g };
