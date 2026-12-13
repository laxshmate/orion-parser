typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
void h(void) { int z = sizeof(__attribute__((vector_size(16))) int); z = 1; VI w = (__attribute__((vector_size(16))) int){1}; (void)w; (void)z; }
