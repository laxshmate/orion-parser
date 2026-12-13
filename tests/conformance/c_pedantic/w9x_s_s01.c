typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((vector_size(16))); typedef int e4 __attribute__((ext_vector_type(4))); typedef short v8hi __attribute__((vector_size(16))); typedef long long v2di __attribute__((vector_size(16)));
v4si a = __builtin_shufflevector((v4si){1,2,3,4}, (v4si){5,6,7,8}, 0, 4, 1, 5);
