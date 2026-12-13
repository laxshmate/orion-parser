typedef int v4si __attribute__((vector_size(16)));
int x = _Generic((v4si){0}==(v4si){0}, v4si:1);
