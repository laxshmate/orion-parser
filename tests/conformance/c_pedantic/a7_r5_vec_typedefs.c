typedef int v4si __attribute__((vector_size(16)));
typedef float v8sf __attribute__((vector_size(32)));
typedef char v3c __attribute__((vector_size(3)));
typedef short v2s __attribute__((vector_size(4)));
typedef double v8d __attribute__((vector_size(64)));
typedef long long v1ll __attribute__((vector_size(8)));
typedef char v1c __attribute__((vector_size(1)));
typedef int v6i __attribute__((vector_size(24)));
typedef __attribute__((vector_size(8))) unsigned char v8uc;
enum {
  SV = sizeof(v4si), AV = _Alignof(v4si), S8 = sizeof(v8sf), A8 = _Alignof(v8sf), S3 = sizeof(v3c), A3 = _Alignof(v3c),
  S2 = sizeof(v2s), A2 = _Alignof(v2s), SD = sizeof(v8d), AD = _Alignof(v8d), S1 = sizeof(v1ll), A1 = _Alignof(v1ll),
  SC = sizeof(v1c), S6 = sizeof(v6i), A6 = _Alignof(v6i), SU = sizeof(v8uc), AU = _Alignof(v8uc)
};
