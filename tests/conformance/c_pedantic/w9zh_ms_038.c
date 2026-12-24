enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(1)
struct __attribute__((ms_struct, aligned(8))) r { long double m0[3]; _Bool : 0; int m2; unsigned : 0; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 56, ""); _Static_assert(_Alignof(struct r) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 48, "");
