struct __attribute__((packed)) S { char c; int a __attribute__((aligned(1))); int b __attribute__((aligned(2))); };
struct __attribute__((packed)) T { char c; int a __attribute__((aligned(8))); };
enum { A = sizeof(struct S), B = _Alignof(struct S), C = __builtin_offsetof(struct S, b), D = sizeof(struct T), E = _Alignof(struct T), F = __builtin_offsetof(struct T, a) };
