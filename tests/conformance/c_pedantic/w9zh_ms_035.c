enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { long double m0; int m1 : 15 __attribute__((aligned(16))); struct in m2; double m3; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 32, ""); _Static_assert(_Alignof(struct r) == 4, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 20, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 24, "");
