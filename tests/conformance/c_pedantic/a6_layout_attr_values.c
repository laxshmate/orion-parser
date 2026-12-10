typedef int aligned_int __attribute__((aligned(16)));
struct M { char c; int b __attribute__((aligned(8))); };
struct N { char c; aligned_int x; };
union V { char c[3]; short s; } __attribute__((aligned(4)));
struct __attribute__((packed)) Q { char c; long l; short s; };
enum {
  K1 = _Alignof(aligned_int), K2 = sizeof(struct M), K3 = __builtin_offsetof(struct M, b),
  K4 = sizeof(struct N), K5 = _Alignof(union V), K6 = sizeof(union V), K7 = sizeof(struct Q),
  K8 = __builtin_offsetof(struct Q, s)
};
int v[] = { K1, K2, K3, K4, K5, K6, K7, K8 };
_Static_assert(K1 == 16, "K1");
_Static_assert(K2 == 16, "K2");
_Static_assert(K3 == 8, "K3");
_Static_assert(K4 == 32, "K4");
_Static_assert(K5 == 4, "K5");
_Static_assert(K6 == 4, "K6");
_Static_assert(K7 == 11, "K7");
_Static_assert(K8 == 9, "K8");
