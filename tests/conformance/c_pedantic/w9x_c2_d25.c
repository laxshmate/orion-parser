typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));
int f17(void) { return sizeof(int __attribute__((vector_size(16))) *); }
