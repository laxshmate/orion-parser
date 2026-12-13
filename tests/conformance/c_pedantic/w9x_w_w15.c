typedef int v4si __attribute__((vector_size(16))); typedef short v8hi __attribute__((vector_size(16))); typedef unsigned v4su __attribute__((vector_size(16))); typedef float v4sf __attribute__((vector_size(16))); typedef long long v2di __attribute__((vector_size(16))); typedef int e4 __attribute__((ext_vector_type(4))); typedef unsigned eu4 __attribute__((ext_vector_type(4))); typedef int v2si __attribute__((vector_size(8)));
#pragma clang diagnostic error "-Wvector-conversion"
v4si f(v8hi x) { v4si y = {0}; y += x; return y; }
