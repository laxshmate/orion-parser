typedef int v4si __attribute__((vector_size(16)));
typedef float v8sf __attribute__((vector_size(32)));
typedef char v3c __attribute__((vector_size(3)));
typedef int v6i __attribute__((vector_size(24)));
typedef __attribute__((vector_size(8))) unsigned char v8uc;
typedef int di_int __attribute__((mode(DI)));
typedef unsigned qi_u __attribute__((mode(QI)));
typedef int ti_i __attribute__((mode(TI)));
typedef float xf_f __attribute__((mode(XF)));
typedef int word_i __attribute__((mode(word)));
typedef int v4 __attribute__((mode(V4SI)));
struct S { char c; v4si v; };
struct T { qi_u a; di_int b; qi_u c; };
int gv __attribute__((vector_size(16)));
v4si arr[3];
enum {
  SV = sizeof(v4si), AV = _Alignof(v4si), S8 = sizeof(v8sf), A8 = _Alignof(v8sf), S3 = sizeof(v3c),
  A3 = _Alignof(v3c), S6 = sizeof(v6i), A6 = _Alignof(v6i), SU = sizeof(v8uc), SDI = sizeof(di_int),
  SQI = sizeof(qi_u), STI = sizeof(ti_i), SXF = sizeof(xf_f), SW = sizeof(word_i), SV4 = sizeof(v4),
  SS = sizeof(struct S), OV = __builtin_offsetof(struct S, v), ST = sizeof(struct T),
  OB = __builtin_offsetof(struct T, b), SG = sizeof gv, SA = sizeof arr, NEG = (di_int)-1 < 0,
  BIG = (di_int)1 << 40 != 0
};
